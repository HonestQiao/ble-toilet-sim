"""合成圆屏语音设备界面与体积对比示意图。

界面为虚构品牌「净界之巅」，不使用任何真机 UI 截图。

用法：
    python3 tools/render_ui.py
    python3 tools/render_ui.py --out-dir docs/images
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Sequence

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# --- 色板（全部图共用） --------------------------------------------------
BG_TOP = (15, 20, 25)
BG_BOTTOM = (18, 24, 31)
BG_DIM_TOP = (12, 15, 19)
BG_DIM_BOTTOM = (16, 19, 23)
CARD = (22, 29, 37)
CARD_ACCENT = (16, 38, 56)
TRACK = (38, 48, 60)
ACCENT = (59, 169, 244)
MINT = (49, 208, 170)
WARN = (245, 166, 35)
ALERT = (229, 84, 75)
TEXT = (232, 238, 244)
TEXT_DIM = (138, 152, 168)

SCREEN = 466
COMPARE_SIZE = (1600, 900)

FONT_CANDIDATES: tuple[tuple[str, int], ...] = (
    ("/System/Library/Fonts/PingFang.ttc", 0),
    ("/System/Library/Fonts/STHeiti Medium.ttc", 0),
    ("/Library/Fonts/Arial Unicode.ttf", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", 0),
    ("C:/Windows/Fonts/msyh.ttc", 0),
)

_font_cache: dict[int, ImageFont.ImageFont] = {}
_cjk_font: tuple[str, int] | None = None
_cjk_resolved = False


# --- 字体 ----------------------------------------------------------------


def _forced_no_font() -> bool:
    return os.environ.get("TOILET_SIM_FORCE_NO_FONT", "").strip().lower() not in ("", "0", "false")


def _find_cjk_font() -> tuple[str, int] | None:
    global _cjk_font, _cjk_resolved
    if _cjk_resolved:
        return _cjk_font
    _cjk_resolved = True
    if _forced_no_font():
        return None
    for path, index in FONT_CANDIDATES:
        if not os.path.exists(path):
            continue
        try:
            ImageFont.truetype(path, 20, index=index)
        except OSError:
            continue
        _cjk_font = (path, index)
        return _cjk_font
    return None


def has_cjk() -> bool:
    return _find_cjk_font() is not None


def load_font(size: int) -> ImageFont.ImageFont:
    cached = _font_cache.get(size)
    if cached is not None:
        return cached
    font: ImageFont.ImageFont | None = None
    found = _find_cjk_font()
    if found is not None:
        path, index = found
        try:
            font = ImageFont.truetype(path, size, index=index)
        except OSError:
            font = None
    if font is None:
        try:
            font = ImageFont.load_default(size=size)
        except TypeError:
            font = ImageFont.load_default()
    _font_cache[size] = font
    return font


def L(zh: str, en: str) -> str:
    return zh if has_cjk() else en


def T(zh: Sequence[str], en: Sequence[str]) -> tuple[str, ...]:
    return tuple(zh) if has_cjk() else tuple(en)


# --- 绘制辅助 ------------------------------------------------------------


def text_center(draw: ImageDraw.ImageDraw, cx: float, cy: float, text: str, font, fill) -> None:
    x0, y0, x1, y1 = draw.textbbox((0, 0), text, font=font)
    draw.text((cx - (x1 - x0) / 2 - x0, cy - (y1 - y0) / 2 - y0), text, font=font, fill=fill)


def text_left(draw: ImageDraw.ImageDraw, x: float, cy: float, text: str, font, fill) -> None:
    x0, y0, x1, y1 = draw.textbbox((0, 0), text, font=font)
    draw.text((x - x0, cy - (y1 - y0) / 2 - y0), text, font=font, fill=fill)


def text_block(draw: ImageDraw.ImageDraw, cx: float, top: float, lines: Sequence[str], font, fill, gap: int = 8) -> float:
    y = top
    for line in lines:
        x0, y0, x1, y1 = draw.textbbox((0, 0), line, font=font)
        draw.text((cx - (x1 - x0) / 2 - x0, y - y0), line, font=font, fill=fill)
        y += (y1 - y0) + gap
    return y


def draw_round_rect(draw: ImageDraw.ImageDraw, box, radius: int, fill=None, outline=None, width: int = 1) -> None:
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def gradient_background(size: tuple[int, int], top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    width, height = size
    strip = Image.new("RGB", (1, height))
    pixels = strip.load()
    for y in range(height):
        t = y / max(height - 1, 1)
        pixels[0, y] = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    return strip.resize((width, height), Image.BICUBIC)


def add_glow(img: Image.Image, cx: float, cy: float, radius: float, color, max_alpha: int = 70) -> Image.Image:
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=max_alpha)
    mask = mask.filter(ImageFilter.GaussianBlur(radius=max(radius * 0.5, 1)))
    return Image.composite(Image.new("RGB", img.size, color), img, mask)


def mask_circle(size: int) -> Image.Image:
    scale = 4
    big = Image.new("L", (size * scale, size * scale), 0)
    ImageDraw.Draw(big).ellipse((0, 0, size * scale - 1, size * scale - 1), fill=255)
    return big.resize((size, size), Image.LANCZOS)


def apply_round_screen(img: Image.Image) -> Image.Image:
    # 圆屏裁切放在最后一步：先在 RGB 画布上把半透明元素混好，再整张盖圆形 alpha
    out = img.convert("RGBA")
    out.putalpha(mask_circle(out.width))
    return out


def draw_arrow_down(draw: ImageDraw.ImageDraw, cx: float, top: float, bottom: float, color, width: int = 3) -> None:
    draw.line([(cx, top), (cx, bottom - 10)], fill=color, width=width)
    draw.polygon([(cx - 8, bottom - 12), (cx + 8, bottom - 12), (cx, bottom)], fill=color)


def draw_arrow_right(draw: ImageDraw.ImageDraw, x: float, cy: float, length: float, color, width: int = 3) -> None:
    draw.line([(x, cy), (x + length, cy)], fill=color, width=width)
    draw.polygon([(x + length - 1, cy - 7), (x + length - 1, cy + 7), (x + length + 10, cy)], fill=color)


def draw_check(draw: ImageDraw.ImageDraw, cx: float, cy: float, size: float, color, width: int = 3) -> None:
    draw.line([(cx - size, cy), (cx - size * 0.25, cy + size * 0.6)], fill=color, width=width)
    draw.line([(cx - size * 0.25, cy + size * 0.6), (cx + size, cy - size * 0.7)], fill=color, width=width)


def draw_brand(draw: ImageDraw.ImageDraw, cx: int, top: int) -> None:
    radius = 7
    draw.ellipse((cx - radius, top, cx + radius, top + 2 * radius), outline=ACCENT, width=2)
    draw.ellipse((cx - 2.5, top + radius - 2.5, cx + 2.5, top + radius + 2.5), fill=MINT)
    text_center(draw, cx, top + 2 * radius + 20, L("净界之巅", "JINGJIE"), load_font(20), TEXT)


# --- 圆屏界面 ------------------------------------------------------------


def draw_idle() -> Image.Image:
    img = gradient_background((SCREEN, SCREEN), BG_TOP, BG_BOTTOM)
    img = add_glow(img, 233, 212, 118, ACCENT, 58)
    draw = ImageDraw.Draw(img, "RGBA")
    draw_brand(draw, 233, 36)

    cx, cy = 233, 212
    for index, radius in enumerate((34, 58, 82, 106, 130)):
        alpha = int(190 * (0.62 ** index))
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=ACCENT + (alpha,), width=2)
    draw.ellipse((cx - 30, cy - 30, cx + 30, cy + 30), fill=ACCENT + (26,))
    draw.ellipse((cx - 9, cy - 9, cx + 9, cy + 9), fill=MINT + (235,))

    text_center(draw, 233, 386, L("说点什么吧", "Say something"), load_font(26), TEXT_DIM)
    for index in range(3):
        x = 233 + (index - 1) * 22
        draw.ellipse((x - 3, 408, x + 3, 414), fill=TEXT_DIM + (110,))
    return apply_round_screen(img)


def draw_listening() -> Image.Image:
    img = gradient_background((SCREEN, SCREEN), BG_TOP, BG_BOTTOM)
    img = add_glow(img, 233, 196, 108, ACCENT, 64)
    draw = ImageDraw.Draw(img, "RGBA")
    draw_brand(draw, 233, 34)

    cx, cy = 233, 196
    draw.ellipse((cx - 10, cy - 10, cx + 10, cy + 10), fill=ACCENT + (235,))
    for index, radius in enumerate((28, 48, 68, 88, 108)):
        alpha = int(215 * (0.72 ** index))
        box = (cx - radius, cy - radius, cx + radius, cy + radius)
        draw.arc(box, -58, 58, fill=ACCENT + (alpha,), width=5)
        draw.arc(box, 122, 238, fill=ACCENT + (alpha,), width=5)

    text_center(draw, 233, 344, L("我在听…", "Listening..."), load_font(40), TEXT)
    text_center(draw, 233, 396, L("说出你的需求即可", "Just say what you need"), load_font(18), TEXT_DIM)
    return apply_round_screen(img)


def draw_recognized() -> Image.Image:
    img = gradient_background((SCREEN, SCREEN), BG_TOP, BG_BOTTOM)
    img = add_glow(img, 233, 300, 128, ACCENT, 44)
    draw = ImageDraw.Draw(img, "RGBA")
    draw_brand(draw, 233, 24)

    draw_round_rect(draw, (44, 92, 422, 198), 22, fill=CARD, outline=TRACK, width=2)
    draw.polygon([(213, 196), (253, 196), (233, 216)], fill=CARD)
    quote = T(("我有点冷，", "把水温调高一点"), ("I'm a bit cold,", "raise the water temp"))
    text_block(draw, 233, 114, quote, load_font(26), TEXT, gap=10)

    draw_arrow_down(draw, 233, 224, 268, ACCENT + (225,))

    draw_round_rect(draw, (60, 278, 406, 358), 18, fill=CARD_ACCENT, outline=ACCENT, width=2)
    font = load_font(28)
    left = L("水温 3", "Temp 3")
    right = L("4 档", "4 level")
    left_width = int(draw.textbbox((0, 0), left, font=font)[2])
    right_width = int(draw.textbbox((0, 0), right, font=font)[2])
    gap = 14
    arrow_len = 34
    total = left_width + gap + arrow_len + gap + right_width
    x = 233 - total / 2
    text_left(draw, x, 318, left, font, TEXT)
    draw_arrow_right(draw, x + left_width + gap, 318, arrow_len, ACCENT)
    text_left(draw, x + left_width + gap + arrow_len + gap, 318, right, font, TEXT)

    draw_check(draw, 96, 392, 9, MINT)
    text_center(draw, 240, 392, L("已下发到马桶", "Sent to the toilet"), load_font(17), MINT)
    return apply_round_screen(img)


def draw_washing() -> Image.Image:
    img = gradient_background((SCREEN, SCREEN), BG_TOP, BG_BOTTOM)
    img = add_glow(img, 233, 234, 140, MINT, 56)
    draw = ImageDraw.Draw(img, "RGBA")
    draw_brand(draw, 233, 22)

    cx, cy, radius = 233, 234, 138
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=TRACK + (220,), width=8)
    draw.arc((cx - radius, cy - radius, cx + radius, cy + radius), -90, 160, fill=MINT + (240,), width=8)

    text_center(draw, cx, cy - 30, L("奶狗洗中", "Puppy wash"), load_font(40), MINT)
    for index in range(5):
        x = cx + (index - 2) * 38
        if index < 4:
            draw.ellipse((x - 9, cy + 14, x + 9, cy + 32), fill=MINT + (235,))
        else:
            draw.ellipse((x - 9, cy + 14, x + 9, cy + 32), outline=TEXT_DIM + (170,), width=2)
    text_center(draw, cx, cy + 56, L("水温档位", "Water level"), load_font(16), TEXT_DIM)
    text_center(draw, 233, 408, L("执行中 · 剩余约 2 分钟", "Running · about 2 min left"), load_font(17), TEXT_DIM)
    return apply_round_screen(img)


def draw_blocked() -> Image.Image:
    img = gradient_background((SCREEN, SCREEN), BG_DIM_TOP, BG_DIM_BOTTOM)
    img = add_glow(img, 233, 220, 118, WARN, 40)
    draw = ImageDraw.Draw(img, "RGBA")
    draw_brand(draw, 233, 24)

    cx, cy, radius = 233, 226, 116
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=WARN + (120,), width=3)

    top = 148
    apex = (cx, top - 26)
    left = (cx - 27, top + 21)
    right = (cx + 27, top + 21)
    draw.polygon([apex, left, right], fill=WARN + (26,))
    draw.line([apex, left, right, apex], fill=WARN + (235,), width=3)
    draw.line([(cx, top - 8), (cx, top + 5)], fill=WARN + (245,), width=4)
    draw.ellipse((cx - 2.5, top + 10, cx + 2.5, top + 15), fill=WARN + (245,))

    text_center(draw, cx, cy + 26, L("请先坐下", "Please sit down"), load_font(42), WARN)
    text_center(draw, cx, cy + 76, L("着座状态：离座", "Seat status: not seated"), load_font(21), TEXT_DIM)
    text_center(draw, 233, 400, L("落座后再说一次即可", "Sit down and repeat"), load_font(17), TEXT_DIM)
    return apply_round_screen(img)


# --- 体积对比图 ----------------------------------------------------------


def draw_toilet(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    body = (60, 74, 90, 255)
    edge = (98, 118, 140, 255)
    draw_round_rect(draw, (cx - 56, cy - 165, cx + 56, cy - 60), 10, fill=body, outline=edge, width=3)
    draw_round_rect(draw, (cx + 22, cy - 155, cx + 46, cy - 143), 4, fill=edge)
    draw_round_rect(draw, (cx - 58, cy + 20, cx + 58, cy + 152), 22, fill=body, outline=edge, width=3)
    draw_round_rect(draw, (cx - 104, cy - 90, cx + 104, cy + 50), 44, fill=body, outline=edge, width=3)
    draw.ellipse((cx - 86, cy - 90, cx + 86, cy - 30), fill=(19, 26, 33, 255), outline=edge, width=3)


def draw_board(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    body = (22, 48, 45, 255)
    edge = MINT + (215,)
    draw_round_rect(draw, (cx + 44, cy - 96, cx + 64, cy - 60), 5, fill=body, outline=edge, width=2)
    draw_round_rect(draw, (cx - 74, cy - 60, cx + 74, cy + 60), 9, fill=body, outline=edge, width=3)
    draw.rectangle((cx - 26, cy - 26, cx + 26, cy + 26), fill=(13, 30, 28, 255), outline=MINT + (175,), width=2)
    draw_round_rect(draw, (cx - 20, cy + 48, cx + 20, cy + 62), 6, fill=(8, 12, 16, 255), outline=MINT + (185,), width=2)
    for index in range(9):
        x = cx - 60 + index * 15
        draw.rectangle((x, cy - 60, x + 5, cy - 50), fill=MINT + (175,))


def draw_size_compare() -> Image.Image:
    width, height = COMPARE_SIZE
    img = gradient_background(COMPARE_SIZE, BG_TOP, (10, 14, 19))
    draw = ImageDraw.Draw(img, "RGBA")

    text_center(
        draw,
        width / 2,
        62,
        L("实物智能马桶 vs 巴掌大开发板", "Real smart toilet vs palm-sized dev board"),
        load_font(38),
        TEXT,
    )
    text_center(
        draw,
        width / 2,
        114,
        L("同一个语音指令，两种截然不同的落地成本", "One voice command, two very different costs of adoption"),
        load_font(20),
        TEXT_DIM,
    )

    left_box = (70, 176, 720, 700)
    right_box = (880, 176, 1530, 700)
    draw_round_rect(draw, left_box, 28, fill=CARD, outline=TRACK, width=2)
    draw_round_rect(draw, right_box, 28, fill=CARD, outline=TRACK, width=2)

    draw_toilet(draw, 395, 368)
    draw_board(draw, 1205, 365)

    text_center(draw, 395, 566, L("实物智能马桶", "Real smart toilet"), load_font(30), TEXT)
    text_center(
        draw,
        395,
        614,
        L("≈ 100 斤 · 要接水接电 · 占半个卫生间", "~50 kg · needs water & power · half a bathroom"),
        load_font(21),
        TEXT_DIM,
    )

    text_center(draw, 1205, 566, "ED-CLAWBOX", load_font(30), TEXT)
    text_center(
        draw,
        1205,
        614,
        L("247g · 巴掌大 · USB-C 供电", "247 g · palm-sized · USB-C powered"),
        load_font(21),
        TEXT_DIM,
    )

    badge_x, badge_y = 800, 400
    img = add_glow(img, badge_x, badge_y, 78, ACCENT, 42)
    draw = ImageDraw.Draw(img, "RGBA")
    draw.ellipse(
        (badge_x - 66, badge_y - 66, badge_x + 66, badge_y + 66),
        fill=(14, 22, 30, 255),
        outline=ACCENT + (225,),
        width=3,
    )
    text_center(draw, badge_x, badge_y, "VS", load_font(44), ACCENT)

    text_center(
        draw,
        width / 2,
        790,
        L("示意图，非等比例绘制；数值取自公开规格", "Illustration, not to scale; figures from published specs"),
        load_font(16),
        TEXT_DIM,
    )
    return img


# --- CLI -----------------------------------------------------------------


def default_out_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "docs" / "images"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="合成圆屏语音设备界面与体积对比图")
    parser.add_argument("--out-dir", type=Path, default=None, help="输出目录（默认 <仓库>/docs/images）")
    parser.add_argument("--all", action="store_true", help="生成全部图片（默认即生成全部）")
    args = parser.parse_args(argv)

    out_dir = args.out_dir or default_out_dir()
    out_dir.mkdir(parents=True, exist_ok=True)

    if not has_cjk():
        print(
            "[warn] 未找到中文字体，已退化为英文文案；"
            "设置 TOILET_SIM_FORCE_NO_FONT=1 可复现该状态",
            file=sys.stderr,
        )

    renderers = (
        ("ui-idle.png", draw_idle),
        ("ui-listening.png", draw_listening),
        ("ui-recognized.png", draw_recognized),
        ("ui-washing.png", draw_washing),
        ("ui-blocked.png", draw_blocked),
        ("size-compare.png", draw_size_compare),
    )
    for name, renderer in renderers:
        path = out_dir / name
        renderer().save(path)
        print(f"[ok] {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
