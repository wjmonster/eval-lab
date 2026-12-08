"""渲染「AI 评测岗知识地图」两张图（mermaid.ink，必须带浏览器 UA）。

用法：& "D:\\dev\\eval-lab\\.venv\\Scripts\\python.exe" scripts\\render_eval_map.py
产物：docs\\eval-map.png、docs\\eval-triage.png
"""
from __future__ import annotations

import base64
import time
import urllib.request
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"

MAP = """flowchart LR
  R["AI 评测岗<br/>能力地图"]
  R --- D1 & D2 & D3 & D4 & D5 & D6

  D1["① 评什么<br/>被测对象"]
  D1 --> D1a["单次生成：事实性 / 格式 / 指令遵循 / 安全"]
  D1 --> D1b["多轮对话：上下文保持 / 指代 / 纠错"]
  D1 --> D1c["Agent 轨迹：选工具 / 参数 / 多步 / 终止"]
  D1 --> D1d["RAG：召回率 / 忠实度"]
  D1 --> D1e["系统层：延迟 / 成本 / 稳定性"]

  D2["② 怎么评<br/>四种判据"]
  D2 --> D2a["规则断言：正则 / JSON Schema / 精确匹配<br/>便宜但脆"]
  D2 --> D2b["参考答案：golden / 相似度<br/>需要标准答案"]
  D2 --> D2c["LLM 评审：rubric 打分 / pairwise<br/>有位置偏、长度偏，必须校准"]
  D2 --> D2d["人工 + 红队：标注一致性 / 对抗构造<br/>贵但兜底"]

  D3["③ 看什么数<br/>指标"]
  D3 --> D3a["通过率 / pass@k"]
  D3 --> D3b["稳定性：同 prompt 重跑 5 次的一致率"]
  D3 --> D3c["任务成功率 / 平均步数 / 工具正确率"]
  D3 --> D3d["p50 / p95 / p99 延迟、单次成本"]

  D4["④ 拿什么测<br/>评测集建设"]
  D4 --> D4a["分层：冒烟集 / 回归集 / 长尾集 / 对抗集"]
  D4 --> D4b["来源：真实流量采样 / 故障注入 / 生成后人工筛"]
  D4 --> D4c["质量：标注一致性、区分度、防污染"]
  D4 --> D4d["版本：dataset 版本 + prompt 版本 + run_id"]

  D5["⑤ 错了怎么判<br/>失败归因"]
  D5 --> D5a["先用例 → 再解析 → 再工具 → 最后模型"]
  D5 --> D5b["多家同向错：先怀疑用例"]

  D6["⑥ 拿什么支撑<br/>工具链"]
  D6 --> D6a["观测：trace / span / OpenTelemetry"]
  D6 --> D6b["框架：Promptfoo / DeepEval / Ragas / Inspect"]
  D6 --> D6c["门禁：CI 回归阈值 + 灰度对比"]
  D6 --> D6d["留痕：jsonl 落库 + 看板"]

  classDef root fill:#e3f2fd,stroke:#1565c0,color:#0d47a1
  classDef dom fill:#fff3e0,stroke:#ef6c00,color:#e65100
  classDef leaf fill:#f5f5f5,stroke:#9e9e9e,color:#212121
  class R root
  class D1,D2,D3,D4,D5,D6 dom
  class D1a,D1b,D1c,D1d,D1e,D2a,D2b,D2c,D2d,D3a,D3b,D3c,D3d,D4a,D4b,D4c,D4d,D5a,D5b,D6a,D6b,D6c,D6d leaf
"""

TRIAGE = """flowchart TD
  S["现象：某类用例挂了"] --> Q1{"多家模型<br/>同向同错?"}
  Q1 -->|是| A1["判用例问题<br/>缺语境 / 判据过严 / 题目歧义"]
  Q1 -->|否| Q2{"输出能<br/>解析出来?"}
  Q2 -->|否| B1["判解析层<br/>围栏 / 截断 / 非法 JSON"]
  Q2 -->|是| Q3{"工具调用<br/>报错或参数错?"}
  Q3 -->|是| C1["判执行层<br/>工具异常 / 参数幻觉 / 超时"]
  Q3 -->|否| D1{"同 prompt<br/>重跑 5 次一致?"}
  D1 -->|不一致| E1["判稳定性<br/>采样抖动 / 温度 / 服务端差异"]
  D1 -->|一致| F1{"给了正确上下文<br/>能答对吗?"}
  F1 -->|能| G1["判上下文缺失<br/>信息没进 prompt"]
  F1 -->|不能| H1["判模型能力<br/>换模型 / 拆任务 / 加工具"]

  A1 --> Z["结论：写进归因表<br/>并在用例里标注原因"]
  B1 --> Z
  C1 --> Z
  E1 --> Z
  G1 --> Z
  H1 --> Z

  classDef start fill:#e8eaf6,stroke:#3949ab,color:#1a237e
  classDef dec fill:#fff8e1,stroke:#f9a825,color:#f57f17
  classDef fix fill:#e8f5e9,stroke:#2e7d32,color:#1b5e20
  classDef done fill:#eceff1,stroke:#546e7a,color:#263238
  class S start
  class Q1,Q2,Q3,D1,F1 dec
  class A1,B1,C1,E1,G1,H1 fix
  class Z done
"""


def render(code: str, out: Path) -> None:
    b64 = base64.urlsafe_b64encode(code.encode("utf-8")).decode()
    url = "https://mermaid.ink/img/" + b64
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "image/png,image/jpeg,*/*",
        },
    )
    last: Exception | None = None
    for attempt in range(1, 7):
        try:
            data = urllib.request.urlopen(req, timeout=40).read()
            out.write_bytes(data)
            print(f"[OK] {out.name} {len(data)} 字节（第 {attempt} 次尝试）")
            return
        except Exception as e:  # 503 / 超时都退避重试
            last = e
            wait = 5 * attempt
            print(f"[--] {out.name} 第 {attempt} 次失败：{type(e).__name__}，等 {wait}s")
            time.sleep(wait)
    raise SystemExit(f"{out.name} 渲染失败：{last}")


def main() -> int:
    render(MAP, DOCS / "eval-map.png")
    time.sleep(3)
    render(TRIAGE, DOCS / "eval-triage.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
