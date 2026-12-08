"""W2 D1 护栏验收：步数上限、终止条件、未知工具、calc 安全。

关键点：这里不调真实模型，而是把 call_chat 换成一个"永远想调工具"的假货，
这样"会不会停"是被测试保证的，不取决于模型这次心情好不好。
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("raw_react", ROOT / "agent" / "raw_react.py")
rr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rr)


class FakeToolCall:
    """模拟 OpenAI SDK 的 tool_call 对象形状：.id / .function.name / .function.arguments"""

    def __init__(self, name: str, args: dict, call_id: str = "call_1"):
        self.id = call_id
        self.function = SimpleNamespace(name=name, arguments=json.dumps(args))


def _rec() -> SimpleNamespace:
    return SimpleNamespace(latency_ms=1, model="fake")


def _msg(content: str = "", calls: list | None = None) -> SimpleNamespace:
    return SimpleNamespace(content=content, tool_calls=calls)


def test_stops_at_max_steps(monkeypatch):
    """模型永远想调工具 → 必须在 max_steps 停下，且明说没做完。"""
    seen = {"n": 0}

    def fake_call_chat(provider, messages, **kw):
        seen["n"] += 1
        return _rec(), _msg("", [FakeToolCall("calc", {"expr": "1+1"})])

    monkeypatch.setattr(rr, "call_chat", fake_call_chat)
    out = rr.run("随便问点什么", provider="mock", max_steps=3)

    assert seen["n"] == 3, f"应该正好请求 3 次，实际 {seen['n']}"
    assert "上限" in out and "未完成" in out, f"停下时要说清楚没做完，实际输出：{out}"


def test_terminates_when_no_tool_calls(monkeypatch):
    """没有 tool_calls 就立刻收工，只请求一次。"""
    seen = {"n": 0}

    def fake_call_chat(provider, messages, **kw):
        seen["n"] += 1
        return _rec(), _msg("直接回答", [])

    monkeypatch.setattr(rr, "call_chat", fake_call_chat)
    assert rr.run("随便", provider="mock", max_steps=6) == "直接回答"
    assert seen["n"] == 1


def test_unknown_tool_does_not_crash(monkeypatch):
    """模型编了一个不存在的工具 → 回一条错误观察，继续跑，不能崩。"""
    seen = {"n": 0}

    def fake_call_chat(provider, messages, **kw):
        seen["n"] += 1
        return _rec(), _msg("", [FakeToolCall("delete_database", {})])

    monkeypatch.setattr(rr, "call_chat", fake_call_chat)
    out = rr.run("随便", provider="mock", max_steps=2)
    assert seen["n"] == 2
    assert "上限" in out


def test_calc_is_safe():
    """calc 必须只算数，不能执行代码。"""
    assert rr.calc("299*0.8")["value"] == 239.2
    bad = rr.calc("__import__('os').system('echo hacked')")
    assert bad["ok"] is False


def test_search_order_missing_returns_error():
    """查不到订单要明确报错，不能返回空字典装成功。"""
    r = rr.search_order("NOPE-999")
    assert r["ok"] is False and "不存在" in r["error"]


# ---------------- D2 护栏 1：单步超时 ----------------
def test_tool_timeout_returns_error_observation(monkeypatch):
    """工具卡死 → 不能拖住循环：必须超时返回，且回填给模型的是一条错误观察。"""
    import time

    monkeypatch.setitem(rr.DISPATCH, "search_order",
                        lambda order_id: time.sleep(2) or {"ok": True})

    captured: list[list] = []

    def fake_call_chat(provider, messages, **kw):
        captured.append([dict(m) for m in messages])
        used = sum(1 for m in messages if m["role"] == "tool")
        if used == 0:
            return _rec(), _msg("", [FakeToolCall("search_order", {"order_id": "A1001"})])
        return _rec(), _msg("工具超时了，我查不到这笔订单")

    monkeypatch.setattr(rr, "call_chat", fake_call_chat)

    t0 = time.time()
    out = rr.run("查订单 A1001", provider="mock", max_steps=3, tool_timeout_s=0.2)
    elapsed = time.time() - t0

    assert elapsed < 1.5, f"超时没生效，卡了 {elapsed:.2f}s"
    tool_msgs = [m for m in captured[-1] if m["role"] == "tool"]
    assert "超时" in tool_msgs[-1]["content"]
    assert out == "工具超时了，我查不到这笔订单"


def test_tool_not_in_whitelist():
    """白名单外的工具名一律拒，并且错误信息要能看出是白名单问题。"""
    r = rr.run_tool("delete_database", {})
    assert r["ok"] is False and "白名单" in r["error"]


def test_bad_args_do_not_crash():
    """模型给的参数对不上（少参数 / 名字错）→ 返回错误观察，不抛异常。"""
    r = rr.run_tool("search_order", {"wrong_key": "x"})
    assert r["ok"] is False and "参数" in r["error"]


# ---------------- D2 护栏 2：结果截断 ----------------
def test_huge_observation_is_truncated(monkeypatch):
    """工具返回 10 万字 → 进上下文前必须截断，且要明确告诉模型被截了。"""
    monkeypatch.setitem(rr.DISPATCH, "search_order",
                        lambda order_id: {"ok": True, "blob": "x" * 100_000})

    captured: list[list] = []

    def fake_call_chat(provider, messages, **kw):
        captured.append([dict(m) for m in messages])
        used = sum(1 for m in messages if m["role"] == "tool")
        if used == 0:
            return _rec(), _msg("", [FakeToolCall("search_order", {"order_id": "A1001"})])
        return _rec(), _msg("收到")

    monkeypatch.setattr(rr, "call_chat", fake_call_chat)
    rr.run("查订单", provider="mock", max_steps=2, max_obs_chars=500)

    tool_msg = [m for m in captured[-1] if m["role"] == "tool"][-1]
    content = tool_msg["content"]
    assert len(content) < 600, f"没截断，长度 {len(content)}"
    assert "已截断" in content
