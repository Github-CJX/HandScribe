"""
handwriting_generator.py
手写体生成模块。

核心职责：
1. 将普通文本渲染成"手写效果"图像：逐字渲染 → 随机旋转/位移/间距波动/墨水深浅，
   模拟真实书写的潦草与不规整。
2. 渲染多种样式的红笔对勾（✓）/叉（✗），同样带手写抖动。
3. 支持中文字体文件（优先 static/fonts/ 下用户提供的手写字体，其次系统楷体）。

核心 API：
- find_handwriting_font(font_dir)
- render_handwritten_line(text, font_path, font_size, style) -> RGBA Image
- render_mark(kind, style_name, size, color) -> RGBA Image
"""
from __future__ import annotations

import math
import os
import random
from dataclasses import dataclass, field
from PIL import Image, ImageDraw, ImageFont

# 字体查找候选（相对此文件所在目录）
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_FONT_DIR = os.path.join(_BASE_DIR, "static", "fonts")

# 系统字体候选（Windows），作为后备手写字体
_SYSTEM_FALLBACKS = [
    "STKAITI.TTF",   # 华文楷体
    "simkai.ttf",    # 楷体
    "STFANGSO.TTF",  # 华文仿宋
    "simfang.ttf",   # 仿宋
]


@dataclass
class HandwritingStyle:
    """手写随机效果参数。每个参数为 (min, max) 区间，实际值在区间内均匀随机。"""

    max_rotation: float = 3.0        # 单字最大旋转角度（度），正负各取一半
    max_offset_y: float = 2.5        # 单字垂直偏移（px），模拟基线波动
    char_spacing_min: float = 0.02   # 字间距缩放（相对字号）——真实手写字距约 5%~12% 字宽
    char_spacing_max: float = 0.13   # 字间距缩放
    ink_min: float = 0.82            # 墨水深浅下限（1=全黑，越低越淡）
    ink_max: float = 1.0             # 墨水深浅上限
    line_slope: float = 0.6          # 整行轻微倾斜的度（模拟书写角度）
    shear_deg: float = 5.0           # 单字轻微错切角度（模拟笔势）
    scale_y: float = 0.06            # 单字纵向缩放抖动（模拟用力不均）
    scale_x: float = 0.06            # 单字横向缩放抖动（模拟用力不均）
    arc_ratio: float = 0.05          # 基线弧线幅度（相对字号，模拟自然弧线）

    def _r(self, rng):
        return rng if rng is not None else random

    def random_rotation(self, rng=None) -> float:
        return self._r(rng).uniform(-self.max_rotation, self.max_rotation)

    def random_offset_y(self, rng=None) -> float:
        return self._r(rng).uniform(-self.max_offset_y, self.max_offset_y)

    def random_char_spacing(self, rng=None) -> float:
        return self._r(rng).uniform(self.char_spacing_min, self.char_spacing_max)

    def random_ink(self, rng=None) -> float:
        return self._r(rng).uniform(self.ink_min, self.ink_max)

    def random_shear(self, rng=None) -> float:
        return self._r(rng).uniform(-self.shear_deg, self.shear_deg) * math.pi / 180.0

    def random_scale_y(self, rng=None) -> float:
        return self._r(rng).uniform(-self.scale_y, self.scale_y)

    def random_scale_x(self, rng=None) -> float:
        return self._r(rng).uniform(-self.scale_x, self.scale_x)


DEFAULT_STYLE = HandwritingStyle()


def find_handwriting_font(font_dir: str | None = None) -> str | None:
    """在 static/fonts 和系统字体中查找可用手写字体，返回路径或 None。"""
    font_dir = font_dir or _FONT_DIR
    candidates = []
    if os.path.isdir(font_dir):
        for name in sorted(os.listdir(font_dir)):
            if name.lower().endswith((".ttf", ".ttc", ".otf")):
                candidates.append(os.path.join(font_dir, name))
    # 用户字体优先
    for path in candidates:
        if os.path.isfile(path):
            return path
    # 系统后备
    windows_fonts = r"C:\Windows\Fonts"
    for name in _SYSTEM_FALLBACKS:
        p = os.path.join(windows_fonts, name)
        if os.path.isfile(p):
            return p
    return None


def _load_font(font_path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(font_path, size)


def _render_char(ch: str, font: ImageFont.FreeTypeFont, size: int) -> Image.Image:
    """渲染单个字符为 RGBA 图（透明背景），并裁掉透明边使其紧贴字形。

    关键：只有紧贴字形，拼接时才不会因为画布空白导致字距被拉大。
    """
    canvas = size * 2
    img = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bbox = font.getbbox(ch)
    w = bbox[2] - bbox[0]
    h = bbox[3] - bbox[1]
    origin_x = (canvas - w) // 2 - bbox[0]
    origin_y = (canvas - h) // 2 - bbox[1]
    draw.text((origin_x, origin_y), ch, font=font, fill=(0, 0, 0, 255))
    # 裁掉透明边
    box = img.getbbox()
    if box:
        img = img.crop(box)
    return img


def _warp_char(img: Image.Image, style: HandwritingStyle, rng=None) -> Image.Image:
    """对单个字符做轻微变形（横向/纵向缩放 + 错切），模拟真实手写的笔势与大小不均。"""
    w, h = img.size
    r = rng if rng is not None else random
    # 纵向微缩放（字高抖动）
    sy = 1.0 + style.random_scale_y(rng)
    nh = max(2, int(round(h * sy)))
    # 横向微缩放（字宽差异，同一行每个字大小随机，更真实）
    sx = 1.0 + style.random_scale_x(rng)
    nw = max(2, int(round(w * sx)))
    img = img.resize((nw, nh), Image.LANCZOS)
    # 轻微错切（水平方向），模拟手写斜势
    shear = style.random_shear(rng)
    dx = math.tan(shear) * nh
    shift = -dx if dx < 0 else 0
    nw = w + int(abs(dx)) + 2
    # PIL AFFINE：output(dx,dy) -> input(a*dx+b*dy+c, d*dx+e*dy+f)
    # src_x = dx - tan(shear)*dy + shift
    transform = (1.0, -math.tan(shear), shift, 0.0, 1.0, 0.0)
    img = img.transform((nw, nh), Image.AFFINE, transform, resample=Image.BICUBIC)
    return img


def render_handwritten_line(
    text: str,
    font_path: str | None = None,
    font_size: int = 20,
    style: HandwritingStyle | None = None,
    ink_color: tuple[int, int, int] = (0, 0, 0),
    seed: int | None = None,
) -> Image.Image:
    """把文本渲染成手写效果，返回 RGBA 图。

    逐字渲染 → 随机旋转 + 位移 → 随机间距 → 拼接 → 整行轻微倾斜。

    seed: 提供固定种子后，相同输入产生相同手写结果（随机扰动稳定），
          避免调整无关参数（如提亮/对比）时手写被重新随机。
    """
    if not text:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0))
    style = style or DEFAULT_STYLE
    rng = random.Random(seed) if seed is not None else None
    font_path = font_path or find_handwriting_font()
    font = _load_font(font_path, font_size)

    # 先渲染所有字符：紧贴字形 → 随机旋转 → 轻微变形（错切/字高）
    char_imgs: list[Image.Image | None] = []
    for ch in text:
        if ch.strip() == "":
            char_imgs.append(None)  # 空格占位
            continue
        base = _render_char(ch, font, font_size)
        base = base.rotate(style.random_rotation(rng), resample=Image.BICUBIC, expand=True)
        base = _warp_char(base, style, rng)
        char_imgs.append(base)

    n = len(char_imgs)
    # 布局：累加宽度，记录每字弧线偏移（整行微弧，模拟自然手写）
    total_w = 0
    y_offsets = []
    for img in char_imgs:
        if img is None:
            total_w += int(font_size * 0.3)
            y_offsets.append(0)
            continue
        gap = font_size * style.random_char_spacing(rng)
        total_w += img.width + gap
        y_offsets.append(style.random_offset_y(rng))

    max_h = max((img.height for img in char_imgs if img is not None), default=font_size)
    pad = font_size  # 上下边距，容纳旋转/错切溢出
    canvas_h = int(max_h + pad * 2)
    canvas_w = int(total_w + pad * 2)

    # 基线弧线：每字按横向位置给出弧线高度（中间略低，两端略高，像真实一行字微弯）
    arc_amp = font_size * style.arc_ratio
    mid = (n - 1) / 2.0
    # 记录每个字符的左边缘位置，用于弧线计算
    positions = []  # (left_px, gap)
    cursor_x = int(pad)
    for img in char_imgs:
        if img is None:
            positions.append((cursor_x, int(font_size * 0.3)))
            cursor_x += int(font_size * 0.3)
            continue
        gap = font_size * style.random_char_spacing(rng)
        positions.append((cursor_x, gap))
        cursor_x += img.width + gap

    result = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    for idx, img in enumerate(char_imgs):
        if img is None:
            continue
        left_px, _ = positions[idx]
        # 弧线偏移（二次曲线，两端高中间低）
        t = (idx - mid) / max(mid, 1)
        arc = arc_amp * (t * t - 1.0)
        # 每字垂直居中于行（中心对齐），避免矮字（如"工"）显得偏低
        top = canvas_h // 2 - img.height // 2 + y_offsets[idx] + arc
        ink = style.random_ink(rng)
        ink_img = _apply_ink(img, ink, ink_color)
        result.alpha_composite(ink_img, (int(left_px), int(top)))

    result = result.crop(result.getbbox() or (0, 0, 1, 1))

    if style.line_slope and result.size[0] > 2:
        slope = (rng.uniform if rng else random.uniform)(-style.line_slope, style.line_slope)
        result = result.rotate(slope, resample=Image.BICUBIC, expand=True)
        result = result.crop(result.getbbox() or (0, 0, 1, 1))

    return result


def _apply_ink(img: Image.Image, ink: float, color: tuple[int, int, int]) -> Image.Image:
    """按墨水深浅调整笔画颜色与透明度。ink=1 全黑，越小越淡。"""
    if ink >= 1.0 and color == (0, 0, 0):
        return img
    # 用 alpha 通道作为笔画遮罩（笔画处 alpha=255，背景=0）
    alpha = img.getchannel("A").point(lambda v: int(v * ink))
    # 生成目标颜色 + 透明度
    color_layer = Image.new("RGBA", img.size, (color[0], color[1], color[2], 0))
    color_layer.putalpha(alpha)
    return color_layer


# ---------------------------------------------------------------------------
# 对勾 / 叉 绘制
# ---------------------------------------------------------------------------
MARK_STYLES = {
    "check": "普通对勾 ✓",
    "check_bold": "加粗对勾 ✓",
    "check_circle": "带圈对勾 ⊙✓",
    "cross": "普通叉 ✗",
    "cross_bold": "加粗叉 ✗",
    "cross_circle": "带圈叉 ⊘✗",
}


def render_mark(
    kind: str,
    style_name: str = "check",
    size: int = 24,
    color: tuple[int, int, int] = (220, 30, 30),
    seed: int | None = None,
) -> Image.Image:
    """渲染手写的红笔对勾/叉，返回 RGBA 图。

    kind: "check" | "cross"
    style_name: 来自 MARK_STYLES 的 key（决定粗细、是否带圈）。
    seed: 固定种子使标记手写抖动稳定。
    """
    rng = random.Random(seed) if seed is not None else None
    circle = "circle" in style_name
    bold = "bold" in style_name
    pad = int(size * 0.7)
    canvas = size + pad * 2
    img = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 给笔画坐标加轻微抖动，模拟手画
    def j(*pts):
        out = []
        for x, y in pts:
            out.append((x + rng.uniform(-1, 1) if rng else random.uniform(-1, 1),
                        y + rng.uniform(-1, 1) if rng else random.uniform(-1, 1)))
        return out

    cx = canvas / 2
    cy = canvas / 2
    half = size * 0.5
    lw = int(size * (0.16 if bold else 0.09)) + 1

    if circle:
        r = half + size * 0.22
        draw.ellipse(
            [cx - r, cy - r, cx + r, cy + r],
            outline=color + (255,), width=lw,
        )

    if kind == "check":
        pts = j((cx - half * 0.9, cy), (cx - half * 0.15, cy + half * 0.7), (cx + half * 0.9, cy - half * 0.7))
        # 两段折线：左段 + 右段
        draw.line([pts[0], pts[1]], fill=color + (255,), width=lw, joint="curve")
        draw.line([pts[1], pts[2]], fill=color + (255,), width=lw, joint="curve")
    else:  # cross
        pts_a = j((cx - half * 0.8, cy - half * 0.8), (cx + half * 0.8, cy + half * 0.8))
        pts_b = j((cx - half * 0.8, cy + half * 0.8), (cx + half * 0.8, cy - half * 0.8))
        draw.line(pts_a, fill=color + (255,), width=lw)
        draw.line(pts_b, fill=color + (255,), width=lw)

    # 整体轻微旋转
    rot = rng.uniform(-6, 6) if rng else random.uniform(-6, 6)
    img = img.rotate(rot, resample=Image.BICUBIC, expand=True)
    img = img.crop(img.getbbox() or (0, 0, 1, 1))
    return img


if __name__ == "__main__":
    # 简单自测：生成一张示例手写图
    import sys
    font = find_handwriting_font()
    print("使用字体:", font)
    line = render_handwritten_line("中国加油 123 abc，这是一段手写文字！", font, 28)
    line.save(os.path.join(_BASE_DIR, "_test_handwriting.png"))
    check = render_mark("check", "check_bold", 30)
    check.save(os.path.join(_BASE_DIR, "_test_check.png"))
    cross = render_mark("cross", "cross_circle", 30)
    cross.save(os.path.join(_BASE_DIR, "_test_cross.png"))
    print("测试图已生成")
