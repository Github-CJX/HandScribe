"""
pdf_scanner.py
PDF 扫描与填空位置（下划线）检测模块。

核心职责：
1. 用 PyMuPDF (fitz) 将 PDF 每页渲染为高分辨率图像。
2. 用 OpenCV 检测下划线（水平细长黑色线条）。
3. 提取下划线所在行的上下文文字（用于展示）。
4. 输出每个填空的结构化信息：页码、坐标、宽高、上下文。

依赖：PyMuPDF、Pillow、opencv-python、numpy
"""
from __future__ import annotations

import io
import os
import re
from dataclasses import dataclass, field

import pymupdf as fitz  # PyMuPDF
import cv2
import numpy as np
from PIL import Image

# 渲染 PDF 时使用的 DPI，越高下划线检测越准确，但越慢。
RENDER_DPI = 200


@dataclass
class FillBlank:
    """一个填空（下划线）位置。"""

    page: int  # 页码，从 1 开始
    # 坐标基于 PDF 页面坐标系（左上角原点，pt 单位）
    x: float
    y: float
    width: float
    height: float
    context_before: str = ""  # 该行前文（可用于提示）
    context_after: str = ""   # 该行后文
    hint: str = ""            # 自动生成的提示（如问题文字）
    id: str = ""              # 唯一标识

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "page": self.page,
            "x": round(self.x, 2),
            "y": round(self.y, 2),
            "width": round(self.width, 2),
            "height": round(self.height, 2),
            "context_before": self.context_before,
            "context_after": self.context_after,
            "hint": self.hint,
        }


def _page_to_image(doc: fitz.Document, page_index: int) -> tuple[np.ndarray, float]:
    """将指定页渲染为灰度 numpy 图像，返回 (image, scale)。

    scale 为像素/pt 的比例，用于坐标换算。
    """
    page = doc[page_index]
    zoom = RENDER_DPI / 72.0
    mat = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if img.ndim == 3:
        gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    else:
        gray = img
    return gray, zoom


def _extract_line_context(doc: fitz.Document, page_index: int, y_px: float, zoom: float) -> tuple[str, str]:
    """提取指定 y 像素坐标所在行的文字（作为提示）。"""
    page = doc[page_index]
    y_pt = y_px / zoom
    # 取该行高度范围（上下放宽）内的文字
    clip = fitz.Rect(0, y_pt - 14, page.rect.width, y_pt + 6)
    raw = page.get_text("text", clip=clip)
    raw = raw.replace("\n", " ").strip()
    # 清洗：去掉误识别的下划线字符（连续的 I / _ / -）
    import re
    raw = re.sub(r"[I＿_\\-]{2,}", "", raw)
    raw = raw.strip()
    if not raw:
        return "", ""
    return raw[:60], ""


def _detect_underlines(gray: np.ndarray) -> list[tuple[int, int, int, int]]:
    """从灰度图中检测下划线（水平长直线）。

    思路：下划线是接近水平的长直线，用霍夫直线检测（HoughLinesP）可以
    稳定识别，天然不受文字笔画（短线段、方向各异）干扰，也避免形态学
    闭运算把文字行与下划线粘连的问题。

    返回 [(x0, y0, x1, y1)] 像素坐标框列表。
    """
    h, w = gray.shape
    # 1. 增强对比度并二值化
    clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    _, binary = cv2.threshold(enhanced, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    # 2. Canny 边缘
    edges = cv2.Canny(binary, 60, 160, apertureSize=3)

    # 3. 霍夫直线检测
    min_len = max(int(w * 0.06), 50)
    max_gap = max(int(w * 0.008), 12)
    lines = cv2.HoughLinesP(
        edges,
        rho=1,
        theta=np.pi / 180.0,
        threshold=60,
        minLineLength=min_len,
        maxLineGap=max_gap,
    )

    if lines is None:
        return []

    # 4. 收集近水平线段（y 变化很小）
    # OpenCV 5.x 返回 (N,4)，旧版本返回 (N,1,4)，统一兼容
    if lines.ndim == 3:
        lines = lines[:, 0]
    horiz = []
    for line in lines:
        x1, y1, x2, y2 = line
        if abs(y2 - y1) <= 3:  # 近水平
            xl = min(x1, x2)
            xr = max(x1, x2)
            yc = (y1 + y2) // 2
            horiz.append((xl, yc, xr))

    # 5. 合并线段为下划线框
    # 先按 y 分簇（同一行的线段 y 接近），簇内再按 x 连续性合并成"段"。
    # 这样文字笔画（与下划线 x 不连续）不会被并入下划线框。
    horiz.sort(key=lambda t: (t[1], t[0]))
    clusters: list[list] = []
    for xl, yc, xr in horiz:
        if clusters and abs(yc - clusters[-1][-1][1]) <= 10:
            clusters[-1].append((xl, yc, xr))
        else:
            clusters.append([(xl, yc, xr)])

    boxes = []
    for cluster in clusters:
        # 簇内按 x 排序，贪心合并 x 连续（间隙 < 30px）的线段
        cluster.sort(key=lambda t: t[0])
        segments = []
        cur = list(cluster[0])
        for xl, yc, xr in cluster[1:]:
            if xl - cur[2] <= 30:  # 与当前段连续
                cur[2] = max(cur[2], xr)
                cur[1] = (cur[1] + yc) // 2
            else:
                segments.append(cur)
                cur = [xl, yc, xr]
        segments.append(cur)
        # 保留跨度足够长、且下方为空白（行间距）的段作为下划线
        for x0, yc, x1 in segments:
            bw = x1 - x0
            if bw < w * 0.06:  # 太短，跳过
                continue
            xc = (x0 + x1) // 2
            if _is_underline(binary, xc, yc, h):
                bh = 5
                boxes.append((x0, yc - bh // 2, x1, yc + bh // 2))
    return boxes


def _is_underline(binary: np.ndarray, xc: int, yc: int, h: int) -> bool:
    """判断线段是否可能是下划线。

    关键特征：下划线位于文字行底部，其正下方应为空白（行间距）；
    而文字内部的横笔画下方紧邻其他笔画。故向下扫描空白带。
    """
    if xc < 0 or xc >= binary.shape[1]:
        return False
    # 向下扫描直到遇到笔画或超出范围
    # 从线底边下方开始（线厚 5px，中心 yc 的底边约 yc+2），避免把线自身算作笔画
    blank_down = 0
    max_scan = int(h * 0.06)  # 最多扫描 6% 行高
    for yy in range(yc + 3, min(yc + max_scan, h)):
        if binary[yy, xc] == 255:  # 白色=笔画（二值化是黑底白字）
            break
        blank_down += 1
    # 至少需要明显空白带（约 1.5% 行高）才认为是下划线
    return blank_down > h * 0.015


def scan_pdf(pdf_path: str) -> list[FillBlank]:
    """扫描 PDF，返回所有填空位置。"""
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"PDF 不存在: {pdf_path}")

    doc = fitz.open(pdf_path)
    results: list[FillBlank] = []
    counter = 1

    for page_index in range(len(doc)):
        gray, zoom = _page_to_image(doc, page_index)
        boxes = _detect_underlines(gray)
        for (x0, y0, x1, y1) in boxes:
            # 像素 -> PDF 页坐标系(pt)
            bx = x0 / zoom
            by = y0 / zoom
            bw = (x1 - x0) / zoom
            bh = (y1 - y0) / zoom
            ctx_before, ctx_after = _extract_line_context(doc, page_index, (y0 + y1) / 2.0, zoom)
            fb = FillBlank(
                page=page_index + 1,
                x=bx,
                y=by,
                width=bw,
                height=bh,
                context_before=ctx_before,
                context_after=ctx_after,
                hint=ctx_before.strip(),
                id=f"blank_{counter}",
            )
            results.append(fb)
            counter += 1

    doc.close()
    return results


def render_page_to_png_bytes(pdf_path: str, page_index: int, dpi: int = 120) -> bytes:
    """将指定页渲染为 PNG bytes（用于界面预览）。"""
    doc = fitz.open(pdf_path)
    page = doc[page_index]
    zoom = dpi / 72.0
    mat = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    doc.close()
    return buf.getvalue()


def render_page_to_pil(pdf_path: str, page_index: int, dpi: int = 150) -> Image.Image:
    """将指定页渲染为 PIL 图像（用于最终合成）。"""
    doc = fitz.open(pdf_path)
    page = doc[page_index]
    zoom = dpi / 72.0
    mat = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    doc.close()
    return img
