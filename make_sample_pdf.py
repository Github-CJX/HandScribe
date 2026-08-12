"""
make_sample_pdf.py
生成一份测试用的"填空题"PDF，用于验证扫描与填写流程。

用 reportlab 绘制一份含多个下划线填空的文档。
"""
import os
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads", "sample_form.pdf")


def _register_cjk_fonts():
    """注册 Windows 自带中文字体，使 PDF 能显示中文。"""
    for name, path in [
        ("MSYH", r"C:\Windows\Fonts\msyh.ttc"),
        ("KAI", r"C:\Windows\Fonts\simkai.ttf"),
    ]:
        try:
            pdfmetrics.registerFont(TTFont(name, path, subfontIndex=0))
        except Exception:
            try:
                pdfmetrics.registerFont(TTFont(name, path))
            except Exception:
                continue
    return "MSYH" if "MSYH" in pdfmetrics.getRegisteredFontNames() else "KAI"


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    font = _register_cjk_fonts()
    c = canvas.Canvas(OUT, pagesize=A4)
    W, H = A4
    c.setTitle("测试填空题")

    c.setFont(font, 20)
    c.drawCentredString(W / 2, H - 40 * mm, "《科技与生活》单元测试")

    c.setFont(font, 13)
    y = H - 70 * mm
    lines = [
        ("1. 中国最早的人工运河是：", 240),
        ("2. 世界上最大的海洋是：", 260),
        ("3. 光在真空中的速度约为：", 260),
        ("4. 水的化学式是：", 260),
        ("5. 中国古代四大发明包括：", 280),
        ("6. 地球的自转周期约为：", 260),
        ("7. 太阳系中最大的行星是：", 260),
        ("8. 人体最大的器官是：", 260),
    ]
    for q, ux in lines:
        c.setFont(font, 13)
        c.drawString(30 * mm, y, q)
        # 画下划线
        c.setLineWidth(1)
        c.line(ux, y - 2, ux + 80 * mm, y - 2)
        y -= 24 * mm

    c.showPage()
    c.save()
    print("样本 PDF 已生成:", OUT)


if __name__ == "__main__":
    main()
