"""生成 assets/icon.ico（用于 exe 图标）。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.icons import save_ico  # noqa: E402


def main() -> int:
    path = save_ico(ROOT / "assets" / "icon.ico")
    print(f"已生成图标：{path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
