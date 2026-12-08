"""W2 D1：100 行以内手写 ReAct 循环（不许用 langgraph）。

三个动作，就是 ReAct 的全部：
1. Thought  —— 模型在 content 里说它想干什么
2. Action   —— 模型返回 tool_calls（结构化，不是文本）
3. Observation —— 我们执行工具，把结果作为 role=tool 的消息塞回去

循环终止条件只有一条：最后一条 assistant 消息里没有 tool_calls。

跑法：
    uv run python agent\\raw_react.py "帮我查订单 A1001，按 8 折算总价"
    uv run python agent\\raw_react.py "..." --provider mock   # 不花钱，验证循环骨架
"""
from __future__ import annotations

import argparse
import ast
import json
import operator
import uuid
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from eval_lab.llm import call_chat

# ---------------- ① 两个工具：故意一个查数据、一个算数 ----------------
ORDER_DB = {
    "A1001": {"order_id": "A1001", "amount": 299.0, "status": "已支付", "discount": 0.8},
    "A1002": {"order_id": "A1002", "amount": 88.0, "status": "待支付", "discount": 1.0},
}


def search_order(order_id: str) -> dict:
    """查订单。查不到要明确说查不到 —— 这是 D5 破坏性测试要打的点。"""
    print(f"  [tool] search_order({order_id!r})")
    if order_id not in ORDER_DB:
        return {"ok": False, "error": f"订单 {order_id} 不存在"}
    return {"ok": True, **ORDER_DB[order_id]}


_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub,
    ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow,
}


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval_node(node.left), _eval_node(node.right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval_node(node.operand)
    raise ValueError("只允许数字和 + - * / **")


def calc(expr: str) -> dict:
    """算数。用 ast 而不是 eval —— eval 会把模型输出当代码执行。"""
    print(f"  [tool] calc({expr!r})")
    try:
        return {"ok": True, "value": round(_eval_node(ast.parse(expr, mode="eval").body), 2)}
    except Exception as e:
        return {"ok": False, "error": f"表达式非法：{e}"}


# ---------------- ② 工具说明书：模型靠这段决定调谁 ----------------
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_order",
            "description": "按订单号查询订单金额、状态和折扣，返回 JSON",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string", "description": "订单号，如 A1001"}},
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calc",
            "description": "计算数学表达式，如 299*0.8。只支持数字和 + - * / **",
            "parameters": {
                "type": "object",
                "properties": {"expr": {"type": "string", "description": "数学表达式"}},
                "required": ["expr"],
            },
        },
    },
]

DISPATCH = {"search_order": search_order, "calc": calc}
ALLOWED = {"search_order", "calc"}   # 白名单：模型只能调这两个，别的名字一律拒
TOOL_TIMEOUT_S = 5.0
MAX_OBS_CHARS = 2000                 # 单条工具结果最多塞 2000 字进上下文

_EXECUTOR = ThreadPoolExecutor(max_workers=4)


def run_tool(name: str, args: dict, timeout_s: float = TOOL_TIMEOUT_S) -> dict:
    """执行一次工具，三件事都必须在同一个出口处理：白名单、异常、超时。

    注意：Python 线程杀不掉。future.result(timeout) 只是"我不再等了"，
    后台线程还在跑。所以真正的超时要靠工具内部（HTTP client 的 timeout）；
    这里这层是兜底，防止循环被一个卡死的工具拖住。
    """
    if name not in ALLOWED:
        return {"ok": False, "error": f"工具 {name} 不在白名单（{sorted(ALLOWED)}）"}
    fn = DISPATCH[name]
    fut = _EXECUTOR.submit(fn, **args)
    try:
        return fut.result(timeout=timeout_s)
    except FutureTimeout:
        return {"ok": False, "error": f"工具 {name} 超时 {timeout_s}s", "timeout": True}
    except TypeError as e:
        return {"ok": False, "error": f"参数不匹配：{e}"}
    except Exception as e:
        return {"ok": False, "error": f"工具异常 {type(e).__name__}: {e}"}

SYSTEM = (
    "你是一个订单助手。需要数据时必须调用工具，不要凭空编造金额。"
    "算钱必须用 calc，不要心算。拿到足够信息后直接给结论，不要再调工具。"
)


# ---------------- ③ 主循环 ----------------
def run(question: str, provider: str = "zhipu", max_steps: int = 6,
        tool_timeout_s: float = TOOL_TIMEOUT_S,
        max_obs_chars: int = MAX_OBS_CHARS) -> str:
    run_id = uuid.uuid4().hex[:6]
    messages: list[dict] = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": question},
    ]

    for step in range(1, max_steps + 1):
        rec, msg = call_chat(
            provider, messages, tools=TOOLS,
            case_id=f"react-{run_id}-{step}", prompt_version="w2d1",
        )
        calls = getattr(msg, "tool_calls", None) or []
        print(f"[step {step}] 工具调用 {len(calls)} 个 | {rec.latency_ms}ms | {rec.model}")

        # 终止条件：没有工具调用 = 它认为可以收工了
        if not calls:
            return msg.content or "(空回答)"

        # 把 assistant 这一轮原样存回去，否则下一轮会报“tool 消息没有对应调用”
        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {"id": c.id, "type": "function",
                 "function": {"name": c.function.name, "arguments": c.function.arguments}}
                for c in calls
            ],
        })

        for c in calls:
            name = c.function.name
            try:
                args = json.loads(c.function.arguments or "{}")
            except json.JSONDecodeError:
                result = {"ok": False, "error": "参数不是合法 JSON"}
            else:
                result = run_tool(name, args, tool_timeout_s)
            obs = json.dumps(result, ensure_ascii=False)
            if len(obs) > max_obs_chars:
                # 截断必须让模型看见，否则它会以为这就是全部内容
                obs = obs[:max_obs_chars] + f"...（已截断，原长度 {len(obs)} 字）"
            messages.append({
                "role": "tool",
                "tool_call_id": c.id,          # 必须用它给的 id，自己编会 400
                "content": obs,
            })

    return f"达到步数上限 {max_steps}，任务未完成（已停止，不猜测结果）"


def main() -> int:
    p = argparse.ArgumentParser(description="W2 D1 手写 ReAct")
    p.add_argument("question")
    p.add_argument("--provider", default="zhipu")
    p.add_argument("--max-steps", type=int, default=6)
    a = p.parse_args()
    print(f"问题：{a.question}\n")
    print("最终答案：" + run(a.question, a.provider, a.max_steps))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
