"""
scan_effect.py
扫描件效果生成模块。

将一张干净的页面图处理成"扫描件"观感：
- 高斯噪点 + 椒盐噪点（模拟扫描灰尘/传感器噪声）
- 轻微整体旋转 + 透视（模拟扫描时纸张摆放不正）
- 亮度/对比度波动（模拟扫描仪参数）
- 轻微模糊（对焦不完美）
- 纸张底色做旧（浅灰黄、局部明暗）
- 边缘轻微阴影（扫描仪盖板/书本边缘）

核心 API：
- apply_scan_effect(pil_img, params) -> PIL RGB 图像
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

Image.MAX_IMAGE_PIXELS = None


@dataclass
class ScanParams:
    """扫描/拍摄效果强度参数。style 决定整体风格。"""

    style: str = "phone"               # "phone" 手机文档拍摄 | "scan" 扫描仪
    noise_intensity: float = 10.0      # 高斯噪点强度 (0=无)
    salt_pepper: float = 0.0           # 椒盐噪点概率（默认 0，不自动加）
    blur_radius: float = 0.5           # 高斯模糊半径
    brightness_delta: float = 0.0      # 亮度波动范围 (±，默认 0 表示不自动改变亮度)
    rotate_deg: float = 0.9            # 整体旋转角度范围 (±)
    edge_shadow: float = 0.6           # 边缘暗角强度
    # 手机拍摄特有的"泛白 + 对比增强"参数
    phone_washout: float = 0.10        # 泛白程度（提亮中间调）
    phone_contrast: float = 0.55       # 对比增强（S 曲线斜率）
    seed: int | None = None            # 固定随机种子：整张图（含歪斜/噪点）稳定

    def rand_brightness(self, rng=None) -> float:
        r = rng if rng is not None else random
        return r.uniform(-self.brightness_delta, self.brightness_delta)

    def rand_rotate(self, rng=None) -> float:
        r = rng if rng is not None else random
        return r.uniform(-self.rotate_deg, self.rotate_deg)


DEFAULT_PARAMS = ScanParams()


def apply_scan_effect(img: Image.Image, params: ScanParams | None = None) -> Image.Image:
    """对输入 RGB 图应用扫描件效果，返回处理后的 RGB 图。"""
    params = params or DEFAULT_PARAMS
    if img.mode != "RGB":
        img = img.convert("RGB")

    # 随机源：固定 seed 则整张图稳定（歪斜/噪点/手写一起不变）
    rng = random.Random(params.seed) if params.seed is not None else None
    np_rng = np.random.default_rng(params.seed) if params.seed is not None else None

    # 1. 色调处理（手机：均匀提亮+温和对比，无中心渐晕；扫描仪：线性+做旧）
    if params.style == "phone":
        img = _phone_tone(img, params.phone_contrast, params.phone_washout)
        b = 1.0 + params.rand_brightness(rng)
        img = img.point(lambda p: max(0, min(255, int(p * b))))
        shadow_strength = 0.0  # 手机风格不加深暗角，保持均匀（只提亮+噪点+歪斜+对比）
    else:
        img = _age_paper(img, 0.07, np_rng)
        brightness = 1.0 + params.rand_brightness(rng)
        contrast = (rng or random).uniform(1 - 0.06, 1 + 0.06)
        img = img.point(lambda p: max(0, min(255, int(((p - 128) * contrast + 128) * brightness))))
        shadow_strength = params.edge_shadow

    # 2. 高斯噪声
    if params.noise_intensity > 0:
        img = _add_gaussian_noise(img, params.noise_intensity, np_rng)

    # 3. 椒盐噪声
    if params.salt_pepper > 0:
        img = _add_salt_pepper(img, params.salt_pepper, np_rng)

    # 4. 轻微模糊
    if params.blur_radius > 0:
        img = img.filter(ImageFilter.GaussianBlur(params.blur_radius))

    # 5. 整体旋转（模拟扫描/拍摄歪斜），黑边填充为纸张色
    if params.rotate_deg > 0:
        img = _rotate_with_fill(img, params.rand_rotate(rng))

    # 6. 边缘暗角
    if shadow_strength > 0:
        img = _add_edge_shadow(img, shadow_strength)

    return img


def _phone_tone(img: Image.Image, contrast: float, washout: float) -> Image.Image:
    """手机文档拍摄色调：均匀整体提亮 + 温和对比增强。

    不做中心渐晕、不推向过曝。washout 控制整体提亮幅度，contrast 控制 S 曲线斜率。
    白纸约从 255 降到 240 上下（轻微泛白），深色略微压暗（对比增强）。
    """
    # 全 0 时不作任何修改（保持原图），默认不修图
    if washout <= 0 and contrast <= 0:
        return img
    x = np.arange(256, dtype=np.float32)
    # 对比度：S 曲线斜率（contrast=0 时跳过；>0 才产生对比增强）
    k = contrast * 0.020
    base = 255.0 / (1.0 + np.exp(-k * (x - 128.0)))
    # 提亮：加法偏亮（washout 0~0.6 范围内从~250 到纯白，中间调更明显）
    lift = washout * 90.0
    lut = np.clip(base + lift, 0, 255).astype(np.uint8)
    # 每个通道用同一 LUT（flat 768 长度）
    return img.point(list(lut) * 3)


def _age_paper(img: Image.Image, strength: float, np_rng=None) -> Image.Image:
    """给纸张叠加淡黄底色和轻微明暗斑块（均匀，无中心渐晕）。"""
    if strength <= 0:
        return img
    w, h = img.size
    tint = Image.new("RGB", (w, h), (244, 242, 232))
    rng = np_rng if np_rng is not None else np.random.default_rng()
    # 均匀噪声斑块（无径向渐晕，避免中心发亮）
    noise = rng.normal(0, strength * 40, (h, w, 1))
    factor = np.clip(1.0 + noise * 0.015, 0.96, 1.04)
    layer = np.clip(np.array(tint, dtype=np.float32) * factor, 0, 255).astype(np.uint8)
    aged = Image.fromarray(layer)
    return Image.blend(img, aged, min(strength, 0.4))


def _add_gaussian_noise(img: Image.Image, intensity: float, np_rng=None) -> Image.Image:
    arr = np.asarray(img).astype(np.float32)
    rng = np_rng if np_rng is not None else np.random.default_rng()
    noise = rng.normal(0, intensity, arr.shape)
    arr = np.clip(arr + noise, 0, 255).astype(np.uint8)
    return Image.fromarray(arr)


def _add_salt_pepper(img: Image.Image, prob: float, np_rng=None) -> Image.Image:
    arr = np.asarray(img).astype(np.uint8)
    rng = np_rng if np_rng is not None else np.random.default_rng()
    salt = rng.random(arr.shape[:2]) < prob / 2
    pepper = rng.random(arr.shape[:2]) < prob / 2
    arr[salt] = 255
    arr[pepper] = 0
    return Image.fromarray(arr)


def _rotate_with_fill(img: Image.Image, angle: float) -> Image.Image:
    if abs(angle) < 0.01:
        return img
    # 旋转并用接近纸张的颜色填充空白
    return img.rotate(
        angle,
        resample=Image.BICUBIC,
        expand=True,
        fillcolor=(244, 242, 232),
    )


def _add_edge_shadow(img: Image.Image, strength: float) -> Image.Image:
    """在四角/边缘叠加轻微阴影，模拟扫描书本边缘。"""
    w, h = img.size
    shadow = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(shadow)
    m = max(w, h)
    for i in range(m):
        a = int(255 * strength * (1 - i / (m * 0.25)))
        if a <= 0:
            break
        # 四边向内收缩画矩形边
        draw.rectangle([i, i, w - i - 1, h - i - 1], outline=a)
    shadow = shadow.filter(ImageFilter.GaussianBlur(8))
    black = Image.new("RGB", (w, h), (30, 30, 30))
    shadow_rgb = black.point(lambda p: p)
    # 用 shadow 作为遮罩把边缘压暗
    return Image.composite(shadow_rgb, img, shadow)


if __name__ == "__main__":
    # 自测：生成一张灰底测试页并施加扫描效果
    im = Image.new("RGB", (1200, 800), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    for i in range(0, 800, 60):
        draw.line([(100, i), (1100, i)], fill=(0, 0, 0), width=2)
    im = apply_scan_effect(im, DEFAULT_PARAMS)
    im.save("_test_scan.png")
    print("扫描效果测试图已生成", im.size)
