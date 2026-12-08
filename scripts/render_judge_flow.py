"""渲染「判据漏斗」和「裁判校准闭环」两张图（mermaid.ink，需带浏览器 UA）。

用法：& "D:\\dev\\eval-lab\\.venv\\Scripts\\python.exe" scripts\\render_judge_flow.py
产物：docs\\eval-judge.png、docs\\eval-calib.png
"""
from __future__ import annotations

import base64
import time
import urllib.request
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"

FUNNEL = """flowchart TB
  IN["一批用例的全部输出"] --> R1["① 规则断言<br/>精确匹配 / 包含 / 正则 / JSON Schema<br/>成本≈0 快但脆"]
  R1 -->|"明确 FAIL"| F1["判失败"]
  R1 -->|"明确 PASS"| P1["判通过"]
  R1 -->|"判不了：开放式问题"| J1["② LLM 裁判<br/>rubric 打分 / 两两对比"]
  J1 -->|"高分"| P2["判通过<br/>抽 5% 复核"]
  J1 -->|"低分"| F2["判失败<br/>抽 20% 复核"]
  J1 -->|"边界分"| H1["③ 人工裁决<br/>只判边界 最贵"]
  F1 --> Z["定案 + 写进归因表"]
  P1 --> Z
  F2 --> Z
  P2 --> Z
  H1 --> Z

  classDef rule fill:#e3f2fd,stroke:#1565c0,color:#0d47a1
  classDef judge fill:#fff8e1,stroke:#f9a825,color:#f57f17
  classDef human fill:#fce4ec,stroke:#ad1457,color:#880e4f
  classDef done fill:#e8f5e9,stroke:#2e7d32,color:#1b5e20
  class IN,R1 rule
  class J1 judge
  class H1 human
  class F1,P1,F2,P2,Z done
"""

CALIB = """flowchart LR
  C1["① 人工金标<br/>30-50 条 人工定对错"] --> C2["② 让裁判跑同一批<br/>算一致率"]
  C2 --> C3["③ 看混淆矩阵<br/>假通过 vs 假失败<br/>哪个更贵先修哪个"]
  C3 --> C4["④ 改 rubric / 加锚点示例<br/>换模型 / 降温度"]
  C4 -.->|"重跑验证"| C2

  classDef s fill:#e8f5e9,stroke:#2e7d32,color:#1b5e20
  classDef d fill:#fff8e1,stroke:#f9a825,color:#f57f17
  class C1,C2 s
  class C3,C4 d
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
        except Exception as e:
            last = e
            wait = 5 * attempt
            print(f"[--] {out.name} 第 {attempt} 次失败：{type(e).__name__}，等 {wait}s")
            time.sleep(wait)
    raise SystemExit(f"{out.name} 渲染失败：{last}")


def main() -> int:
    render(FUNNEL, DOCS / "eval-judge.png")
    time.sleep(3)
    render(CALIB, DOCS / "eval-calib.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
