"""渲染「判据谱系」图（mermaid.ink，需带浏览器 UA）。

用法：& "D:\\dev\\eval-lab\\.venv\\Scripts\\python.exe" scripts\\render_judge_taxonomy.py
产物：docs\\eval-judge-taxonomy.png
"""
from __future__ import annotations

import base64
import time
import urllib.request
from pathlib import Path

CODE = """flowchart TB
  J["判据：怎样算对"] --> A["A 规则断言"]
  J --> B["B 参考答案对比"]
  J --> C["C LLM 裁判"]
  J --> D["D 人工"]

  A --> A1["精确匹配 / 包含 / 正则 / JSON Schema"]
  A1 --> A2["适用 封闭题 成本≈0<br/>风险 子串陷阱 格式干扰 抓不到敷衍"]

  B --> B1["精确 / 编辑距离 / 相似度 / 要点覆盖"]
  B1 --> B2["适用 有标准答案<br/>风险 换种说法就误判"]

  C --> C1["rubric 打分 / 两两对比 / 二分类"]
  C1 --> C2["适用 开放题<br/>风险 位置偏 长度偏 自我偏好 需校准"]

  D --> D1["标注手册 / 双标一致性 / 仲裁"]
  D1 --> D2["适用 边界与兜底<br/>风险 贵 慢 标准不一"]

  A2 --> E["组合：分层漏斗<br/>规则粗筛 → 裁判细判 → 人工兜底"]
  B2 --> E
  C2 --> E
  D2 --> E

  classDef root fill:#e3f2fd,stroke:#1565c0,color:#0d47a1
  classDef kind fill:#fff3e0,stroke:#ef6c00,color:#e65100
  classDef leaf fill:#f5f5f5,stroke:#9e9e9e,color:#212121
  classDef mix fill:#e8f5e9,stroke:#2e7d32,color:#1b5e20
  class J root
  class A,B,C,D kind
  class A1,A2,B1,B2,C1,C2,D1,D2 leaf
  class E mix
"""

OUT = Path(__file__).resolve().parents[1] / "docs" / "eval-judge-taxonomy.png"


def main() -> int:
    b64 = base64.urlsafe_b64encode(CODE.encode("utf-8")).decode()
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
            OUT.write_bytes(data)
            print(f"[OK] {OUT.name} {len(data)} 字节（第 {attempt} 次尝试）")
            return 0
        except Exception as e:
            last = e
            wait = 5 * attempt
            print(f"[--] 第 {attempt} 次失败：{type(e).__name__}，等 {wait}s")
            time.sleep(wait)
    raise SystemExit(f"渲染失败：{last}")


if __name__ == "__main__":
    raise SystemExit(main())
