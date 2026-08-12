"""
pdf_output.py
最终 PDF 输出合成模块（基于手动框选注解）。

流程：
1. 读取原始 PDF，将每页渲染为高分辨率图像。
2. 对每个"注解框"叠加手写文字 或 红笔对勾/叉。
3. 对整页施加扫描件效果。
4. 将处理后的图像页合成为新的 PDF。

注解格式（annotation dict）：
{
    "id": str,
    "page": int,          # 1-based
    "x": float, "y": float,   # 框左上角，PDF pt 坐标
    "width": float, "height": float,
    "type": "text" | "check" | "cross",
    "text": str,          # type=text 时
    "style": str,         # type=check/cross 时的 MARK_STYLES key
}
"""
from __future__ import annotations

import io
import os
import random
from dataclasses import dataclass, field

import pymupdf as fitz  # PyMuPDF
from PIL import Image

from pdf_scanner import render_page_to_pil
from handwriting_generator import (
    HandwritingStyle,
    find_handwriting_font,
    render_handwritten_line,
    render_mark,
    MARK_STYLES,
)
from scan_effect import ScanParams, apply_scan_effect

OUTPUT_DPI = 220          # 合成时页面的渲染 DPI（越高最终 PDF 越清晰）
_SCALE = OUTPUT_DPI / 72.0  # pt -> px


@dataclass
class OutputParams:
    """输出参数：手写风格 + 扫描效果。"""

    handwriting: HandwritingStyle = field(default_factory=HandwritingStyle)
    scan: ScanParams = field(default_factory=ScanParams)
    font_path: str | None = None
    # 文字颜色
    text_color: tuple[int, int, int] = (20, 30, 70)  # 偏深蓝黑，更像钢笔/签字笔
    # 对勾叉颜色
    mark_color: tuple[int, int, int] = (210, 30, 30)  # 红笔
    # 文字相对框宽的最大占比（超过则缩小字号）
    max_text_ratio: float = 1.0
    # 字号整体缩放（预览页可调，默认 1.0）
    font_scale: float = 1.0
    # 自然基准字号（pt）：每处手写以此为基础做随机浮动（预览页可调）
    base_font_size: float = 20
    # 手写随机种子：固定时手写效果稳定（调扫描参数不再重排手写）；换种则整篇重排
    hand_seed: int | None = None


def _pick_font_size(box_w_pt: float, box_h_pt: float, text: str, max_ratio: float, rng=None, base_font_size: float = 20.0) -> int:
    """计算某处手写字号（pt）。

    关键：真实手写的字大小由"自然基准字号 + 随机浮动"决定，
    而不是"按框宽精确填满"（否则同为 3 字的"流工程师/工程部"会一模一样大）。

    因此这里以自然基准字号为主，框宽/框高只作**上限**限制（防止溢出），
    不作为放大依据。不同填写之间字号有随机差异，避免机械感。
    """
    if not text:
        return int(base_font_size)
    r = rng if rng is not None else random
    # 字号由"基准字号"主导（±12% 随机浮动），不受框高限制（字可超出下划线）
    base = base_font_size * r.uniform(0.88, 1.12)
    # 宽度仅极端防溢出：字宽总和不超框宽 3 倍，平时不影响放大
    size = min(base, box_w_pt * 3.0 / max(len(text) * 1.0, 1))
    return max(10, min(110, int(size)))


def _compose_page(
    page_img: Image.Image,
    annotations: list[dict],
    params: OutputParams,
    scale: float = _SCALE,
) -> Image.Image:
    """把一页的注解叠加到页面图上（像素坐标），返回叠加后的图。

    scale: pt -> px 的比例（随渲染 dpi 变化，默认用最终输出 dpi）。
    """
    page_img = page_img.convert("RGB")
    font_path = params.font_path or find_handwriting_font()

    for ann in annotations:
        # 稳定种子：由整体种子 + 空位 id 决定，空位不变则手写不变
        if params.hand_seed is not None:
            import zlib
            ann_seed = zlib.crc32(f"{params.hand_seed}:{ann.get('id','')}".encode())
        else:
            ann_seed = None

        # pt -> px
        bx = ann["x"] * scale
        by = ann["y"] * scale
        bw = ann["width"] * scale
        bh = ann["height"] * scale

        ann_type = ann.get("type", "text")

        if ann_type == "text":
            text = (ann.get("text") or "").strip()
            if not text:
                continue
            ann_rng = random.Random(ann_seed) if ann_seed is not None else None
            # 每框独立字号倍率（默认 1.0）× 全局字号倍率
            box_scale = float(ann.get("font_scale", 1.0) or 1.0)
            font_size = int(_pick_font_size(ann["width"], ann["height"], text, params.max_text_ratio, ann_rng, params.base_font_size) * params.font_scale * box_scale)
            line = render_handwritten_line(
                text, font_path, font_size, params.handwriting, params.text_color, seed=ann_seed
            )
            # 仅当文字远超出框宽（>1.8 倍）才缩小，允许略超框，避免放大被压回框宽
            if line.width > bw * 1.8 and line.width > 0:
                ratio = (bw * 1.25) / line.width
                line = line.resize(
                    (max(1, int(line.width * ratio)), max(1, int(line.height * ratio))),
                    Image.LANCZOS,
                )
            # 文字垂直居中于框（略偏下），与批改页居中观感一致，避免矮字（如"工"）显得偏下
            top = int(by + (bh - line.height) * 0.55)
            left = int(bx + (bw - line.width) / 2)
            page_img.paste(line, (left, top), line)

        elif ann_type in ("check", "cross"):
            kind = ann_type
            style = ann.get("style") or ("check_bold" if kind == "check" else "cross")
            if style not in MARK_STYLES:
                style = "check_bold" if kind == "check" else "cross"
            # 标记大小约占框高（及宽）的 0.8，放在框中央
            size = int(min(bw, bh) * 0.8)
            mark = render_mark(kind, style, size, params.mark_color, seed=ann_seed)
            if mark.width > bw or mark.height > bh:
                ratio = min(bw / mark.width, bh / mark.height) if mark.width and mark.height else 1.0
                ratio = min(ratio, 1.0)
                mark = mark.resize(
                    (max(1, int(mark.width * ratio)), max(1, int(mark.height * ratio))),
                    Image.LANCZOS,
                )
            left = int(bx + (bw - mark.width) / 2)
            top = int(by + (bh - mark.height) / 2)
            # 用 alpha 通道作为 mask，确保背景完全透明、不遮挡纸张
            page_img.paste(mark.convert("RGB"), (left, top), mark.getchannel("A"))

    return page_img


def preview_single_page(
    pdf_path: str,
    page_index: int,
    annotations: list[dict],
    params: OutputParams,
    dpi: int = 150,
) -> Image.Image:
    """按给定参数渲染某一页的预览图（用于实时调参），返回 PIL RGB 图。"""
    scale = dpi / 72.0
    page_img = render_page_to_pil(pdf_path, page_index, dpi=dpi)
    page_ann = [a for a in annotations if int(a.get("page", 1)) == page_index + 1]
    if page_ann:
        page_img = _compose_page(page_img, page_ann, params, scale)
    page_img = apply_scan_effect(page_img, params.scan)
    return page_img


def generate_filled_pdf(
    pdf_path: str,
    annotations: list[dict],
    output_path: str,
    params: OutputParams | None = None,
) -> str:
    """生成填写并带扫描效果的新 PDF，返回输出路径。

    annotations: 见模块 docstring 的注解格式。
    """
    params = params or OutputParams()
    # 导出时把字号整体放大 1.6 倍（补偿导出 PDF 中字相对预览显得偏小）
    params.font_scale *= 1.6

    # 按页分组注解
    pages_ann: dict[int, list[dict]] = {}
    for a in annotations:
        pages_ann.setdefault(int(a.get("page", 1)), []).append(a)

    doc = fitz.open(pdf_path)
    out_doc = fitz.open()
    try:
        for p_idx in range(len(doc)):
            page_ann = pages_ann.get(p_idx + 1, [])
            page_img = render_page_to_pil(pdf_path, p_idx, dpi=OUTPUT_DPI)
            if page_ann:
                page_img = _compose_page(page_img, page_ann, params)
            page_img = apply_scan_effect(page_img, params.scan)
            buf = io.BytesIO()
            page_img.save(buf, format="PNG")
            buf.seek(0)
            rect = doc[p_idx].rect
            new_page = out_doc.new_page(width=rect.width, height=rect.height)
            new_page.insert_image(new_page.rect, stream=buf.getvalue(), keep_proportion=False)
    finally:
        doc.close()

    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
    out_doc.save(output_path, deflate=True)
    out_doc.close()
    return output_path
