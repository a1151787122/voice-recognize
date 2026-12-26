"""程序托盘图标：用 Pillow 现场绘制，无需外部图片资源。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw

ICON_SIZE = 64
_RENDER_SIZE = 256

STATE_COLORS = {
    "idle": (37, 99, 235),          # 蓝色：就绪
    "recording": (220, 38, 38),     # 红色：录音中
    "transcribing": (217, 119, 6),  # 琥珀色：识别中
    "error": (185, 28, 28),         # 深红：出错
    "paused": (107, 114, 128),      # 灰色：暂停
    "unconfigured": (100, 116, 139),
}


def _render(state: str, size: int) -> Image.Image:
    canvas = _RENDER_SIZE
    image = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    color = STATE_COLORS.get(state, STATE_COLORS["idle"])
    draw.ellipse((8, 8, canvas - 8, canvas - 8), fill=color)

    white = (255, 255, 255, 255)
    # 麦克风胶囊
    draw.rounded_rectangle((96, 50, 160, 142), radius=34, fill=white)
    # 麦克风支架（下半圆）
    draw.arc((74, 82, 182, 190), start=0, end=180, fill=white, width=13)
    # 立杆与底座
    draw.rectangle((122, 178, 134, 208), fill=white)
    draw.rectangle((98, 204, 158, 216), fill=white)

    if state == "recording":
        # 右上角白点提示
        draw.ellipse((186, 26, 222, 62), fill=white)
    elif state == "paused":
        draw.rectangle((104, 168, 118, 196), fill=white)
        draw.rectangle((138, 168, 152, 196), fill=white)
    elif state == "error":
        draw.rectangle((122, 166, 134, 196), fill=white)
        draw.ellipse((122, 202, 134, 214), fill=white)

    return image.resize((size, size), Image.LANCZOS)


@lru_cache(maxsize=16)
def image_for(state: str) -> Image.Image:
    """返回指定状态的托盘图标（缓存）。"""
    return _render(state, ICON_SIZE)


def save_ico(path: str | Path) -> Path:
    """生成多尺寸 .ico 文件，用于 exe 图标。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    image = _render("idle", _RENDER_SIZE)
    image.save(
        path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    return path
