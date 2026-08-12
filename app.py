"""
app.py
手写模拟器 Flask Web 应用（手动框选批改编辑器）。

流程：
1. 首页上传 PDF
2. 编辑页：用户用鼠标在预览图上框选位置，输入答案 / 插入对勾叉，
   框可选中、拖动、缩放
3. 生成：把注解合成到页面，模拟手写 + 扫描件效果，输出 PDF 下载
"""
from __future__ import annotations

import io
import os
import uuid
from threading import Lock

import pymupdf as fitz
from flask import (
    Flask,
    redirect,
    render_template,
    request,
    Response,
    session,
    send_file,
    send_from_directory,
    url_for,
    jsonify,
)

from pdf_output import generate_filled_pdf, OutputParams
from handwriting_generator import find_handwriting_font, HandwritingStyle, MARK_STYLES
from scan_effect import ScanParams

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
OUTPUT_DIR = os.path.join(BASE_DIR, "output")
FONT_DIR = os.path.join(BASE_DIR, "static", "fonts")

for d in (UPLOAD_DIR, OUTPUT_DIR):
    os.makedirs(d, exist_ok=True)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50MB
app.secret_key = os.urandom(24)  # session 加密（语言偏好）

# ---- 界面国际化（中文默认，英文可切换） ----
# 英文文案；中文直接用模板里的原文
I18N = {
    "app_name": {"en": "HandScribe"},
    "upload": {"en": "Upload"},
    "uploading": {"en": "Uploading…"},
    "generating": {"en": "Generating…"},
    "download_pdf": {"en": "Download PDF"},
    "back_edit": {"en": "Back to Edit"},
    "new_doc": {"en": "New Doc"},
    "save": {"en": "Save"},
    "language": {"en": "Language"},
    # 首页
    "home_tagline": {"en": "Upload a PDF, mark the spots to fill, simulate real handwriting, and export a phone-photo style PDF."},
    "home_feature_box": {"en": "Manual boxes"},
    "home_feature_box_desc": {"en": "Drag to mark fill positions; move and resize freely."},
    "home_feature_hand": {"en": "Real handwriting"},
    "home_feature_hand_desc": {"en": "Per-character offset, jitter and ink variation, like a real person wrote it."},
    "home_feature_grade": {"en": "Grading marks"},
    "home_feature_grade_desc": {"en": "Red check/cross marks, many styles, real-time tuning."},
    "home_upload_prompt": {"en": "Click or drag a PDF here"},
    "home_upload_hint": {"en": "Supports PDF worksheets"},
    "home_font_label": {"en": "Handwriting font"},
    "home_submit": {"en": "Upload →"},
    # 编辑页
    "edit_page_preview": {"en": "Page preview"},
    "edit_page_hint": {"en": "Drag to box-select · zoom to see small text"},
    "edit_drag_hint": {"en": "Drag boxes · move/resize · Delete removes"},
    "edit_generate": {"en": "Generate PDF"},
    "edit_global": {"en": "Global settings"},
    "edit_font": {"en": "Handwriting font"},
    "edit_color": {"en": "Pen color"},
    "edit_boxcount": {"en": "Boxes"},
    "edit_fontsize": {"en": "Font size"},
    "edit_sample": {"en": "Sample"},
    "edit_box_settings": {"en": "Selected box"},
    "edit_delete": {"en": "Delete"},
    "edit_deselect": {"en": "Deselect"},
    "edit_empty": {"en": "Drag a box on the preview to configure it."},
    "edit_type": {"en": "Type"},
    "edit_type_text": {"en": "Fill text"},
    "edit_type_check": {"en": "Checkmark ✓"},
    "edit_type_cross": {"en": "Cross ✗"},
    "edit_content": {"en": "Content"},
    "edit_mark_style": {"en": "Mark style"},
    "edit_box_font": {"en": "This box font"},
    "edit_confirm_delete": {"en": "Delete this box?"},
    "edit_need_content": {"en": "Box and fill at least one spot first."},
    # 预览页
    "preview_effects": {"en": "Effects (live)"},
    "preview_style": {"en": "Capture style"},
    "preview_style_phone": {"en": "Phone photo"},
    "preview_style_scan": {"en": "Scanner"},
    "preview_washout": {"en": "Lift"},
    "preview_contrast": {"en": "Contrast"},
    "preview_noise": {"en": "Noise"},
    "preview_blur": {"en": "Blur"},
    "preview_tilt": {"en": "Tilt"},
    "preview_spacing": {"en": "Spacing"},
    "preview_spacing_hint": {"en": "0=tight, 1=natural, bigger=looser"},
    "preview_jitter": {"en": "Jitter"},
    "preview_jitter_hint": {"en": "0=neat, 1=natural, bigger=messier"},
    "preview_arc": {"en": "Baseline arc"},
    "preview_arc_hint": {"en": "0=straight, bigger=more curved (default 0)"},
    "preview_slope": {"en": "Line slant"},
    "preview_slope_hint": {"en": "0=level, bigger=more slanted (default 0)"},
    "preview_base_size": {"en": "Base font size"},
    "preview_base_size_hint": {"en": "Natural size of handwriting (pt)"},
    "preview_size_var": {"en": "Size variance"},
    "preview_size_var_hint": {"en": "Min/max per-char size; 0=equal, bigger=more varied"},
    "preview_reshuffle": {"en": "Reroll handwriting"},
    "preview_pen": {"en": "Pen color"},
    "preview_font": {"en": "Font"},
    "preview_live_hint": {"en": "Adjust left, live preview · Ctrl+scroll to zoom"},
    "preview_generate_err": {"en": "Generation failed: "},
    "preview_net_err": {"en": "Network error"},
    # 笔色 / 字体
    "ink": {"en": "Ink blue-black"},
    "black": {"en": "Black"},
    "blue": {"en": "Blue"},
    "red": {"en": "Red pen"},
    "pencil": {"en": "Pencil"},
    # 补充
    "license_note": {"en": "Use licensed handwriting fonts."},
    "preview_title": {"en": "Live Preview"},
    "edit_title": {"en": "Box & Grade"},
    "edit_sample_text": {"en": "handwriting sample"},
    "edit_pos": {"en": "Page"},
    "edit_pos_page": {"en": ""},
    "edit_pos_pos": {"en": "pos"},
    "edit_pos_size": {"en": "size"},
}


def t(key, zh):
    """模板全局翻译函数：英文时返回英文，否则返回中文原文。"""
    if session.get("lang") == "en":
        d = I18N.get(key)
        if d:
            return d["en"]
    return zh


app.jinja_env.globals["t"] = t


@app.route("/set_lang/<lang>")
def set_lang(lang: str):
    """切换界面语言，跳回来源页。"""
    if lang in ("zh", "en"):
        session["lang"] = lang
    return redirect(request.referrer or url_for("index"))

# 任务会话存储：job_id -> 状态
JOBS = {}
_JOBS_LOCK = Lock()


def _pdf_page_count(pdf_path: str) -> int:
    doc = fitz.open(pdf_path)
    n = len(doc)
    doc.close()
    return n


def _list_fonts() -> list[dict]:
    """列出可用手写字体（static/fonts 优先，系统楷体兜底）。"""
    fonts = []
    if os.path.isdir(FONT_DIR):
        for name in sorted(os.listdir(FONT_DIR)):
            if name.lower().endswith((".ttf", ".ttc", ".otf")):
                fonts.append({"name": name, "path": os.path.join(FONT_DIR, name)})
    for name, path in [
        ("华文楷体 STKAITI", r"C:\Windows\Fonts\STKAITI.TTF"),
        ("楷体 simkai", r"C:\Windows\Fonts\simkai.ttf"),
    ]:
        if os.path.isfile(path):
            fonts.append({"name": name, "path": path})
    return fonts


def _mark_style_names() -> list[str]:
    return list(MARK_STYLES.keys())


def _build_params(settings: dict | None) -> OutputParams:
    """根据前端设置构造输出参数。"""
    settings = settings or {}
    try:
        hand_seed = int(settings.get("seed", 0))
    except (TypeError, ValueError):
        hand_seed = 0
    scan = ScanParams(
        style=settings.get("style", "phone"),
        noise_intensity=float(settings.get("noise", 10)),
        salt_pepper=float(settings.get("salt", 0.0)),
        blur_radius=float(settings.get("blur", 0.5)),
        rotate_deg=float(settings.get("rotate", 0.9)),
        edge_shadow=float(settings.get("edge_shadow", 0.5)),
        phone_washout=float(settings.get("washout", 0.10)),
        phone_contrast=float(settings.get("contrast", 0.55)),
        # 扫描效果用独立固定种子：与手写解耦，调提亮/对比/换字都不改变拍摄歪斜角度
        seed=0,
    )
    colors = {
        "ink": (20, 30, 70),
        "black": (20, 20, 20),
        "blue": (30, 50, 150),
        "red": (180, 30, 30),
        "pencil": (70, 70, 70),
    }
    # 手写风格：间距 / 扰动强度可调（默认 1.0），字距默认更靠近（0~0.08 字宽）
    hw = HandwritingStyle()
    spacing = float(settings.get("spacing", 1.0))
    jitter = float(settings.get("jitter", 1.0))
    hw.char_spacing_min = 0.0 * spacing
    hw.char_spacing_max = 0.08 * spacing
    hw.max_rotation = 3.0 * jitter
    hw.max_offset_y = 2.5 * jitter
    hw.shear_deg = 5.0 * jitter
    # 每字大小差异（横向+纵向随机幅度，max-min 差值）单独可调
    size_var = float(settings.get("size_var", 1.0))
    hw.scale_x = 0.04 * size_var
    hw.scale_y = 0.04 * size_var
    # 基线弧线（字位置上下弯曲，默认 0 = 整齐不偏）
    arc = float(settings.get("arc", 0))
    hw.arc_ratio = 0.05 * arc
    # 整行倾斜（默认 0 = 横平竖直）
    slope = float(settings.get("slope", 0))
    hw.line_slope = 0.6 * slope
    # 自然基准字号
    base_size = float(settings.get("base_size", 20))

    params = OutputParams(
        handwriting=hw,
        scan=scan,
        text_color=colors.get(settings.get("text_color", "ink"), colors["ink"]),
        font_scale=float(settings.get("font_scale", 1.0)),
        base_font_size=base_size,
        hand_seed=hand_seed,
    )
    font = settings.get("font")
    if font and os.path.exists(font):
        params.font_path = font
    return params


@app.route("/")
def index():
    return render_template("index.html", fonts=_list_fonts())


@app.route("/upload", methods=["POST"])
def upload():
    file = request.files.get("pdf")
    if not file or not file.filename.lower().endswith(".pdf"):
        return render_template("index.html", error="请选择 PDF 文件", fonts=_list_fonts())

    job_id = uuid.uuid4().hex[:12]
    pdf_path = os.path.join(UPLOAD_DIR, f"{job_id}.pdf")
    file.save(pdf_path)

    try:
        page_count = _pdf_page_count(pdf_path)
    except Exception as e:
        return render_template("index.html", error=f"读取 PDF 失败: {e}", fonts=_list_fonts())

    with _JOBS_LOCK:
        JOBS[job_id] = {
            "pdf": pdf_path,
            "page_count": page_count,
            "annotations": [],   # 持久化的框选注解（供返回修改时恢复）
            "settings": {},      # 预览页调参后的效果参数
        }

    return redirect(url_for("edit", job_id=job_id))


@app.route("/edit/<job_id>")
def edit(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        return "任务不存在或已过期", 404
    return render_template(
        "edit.html",
        job_id=job_id,
        page_count=job["page_count"],
        fonts=_list_fonts(),
        mark_styles=_mark_style_names(),
        annotations=job.get("annotations") or [],
    )


@app.route("/page_preview/<job_id>/<int:page>")
def page_preview(job_id: str, page: int):
    """返回干净的分页预览图（无标注，框选由前端叠加）。"""
    job = JOBS.get(job_id)
    if not job:
        return "not found", 404
    from pdf_scanner import render_page_to_png_bytes
    png = render_page_to_png_bytes(job["pdf"], page - 1, dpi=150)
    return Response(png, mimetype="image/png")


@app.route("/edit/<job_id>/save_annotations", methods=["POST"])
def save_annotations(job_id: str):
    """保存前端框选注解，供返回修改时恢复。"""
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"ok": False, "error": "任务不存在"}), 404
    data = request.get_json(silent=True) or {}
    anns = data.get("annotations") or []
    with _JOBS_LOCK:
        job["annotations"] = anns
    return jsonify({"ok": True})


@app.route("/preview_update/<job_id>", methods=["POST"])
def preview_update(job_id: str):
    """按给定参数实时渲染某一页预览图（供预览页调参）。"""
    job = JOBS.get(job_id)
    if not job:
        return "not found", 404
    data = request.get_json(silent=True) or {}
    page = int(data.get("page", 1))
    settings = data.get("settings") or {}
    with _JOBS_LOCK:
        job["settings"] = settings  # 持久化，供最终生成复用
    params = _build_params(settings)
    from pdf_output import preview_single_page
    img = preview_single_page(job["pdf"], page - 1, job.get("annotations") or [], params, dpi=150)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return Response(buf.getvalue(), mimetype="image/png")


@app.route("/generate/<job_id>", methods=["POST"])
def generate(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"ok": False, "error": "任务不存在"}), 404

    data = request.get_json(silent=True) or {}

    # 若前端随请求带了注解，则更新保存；否则用已保存的
    if "annotations" in data and data["annotations"] is not None:
        with _JOBS_LOCK:
            job["annotations"] = data["annotations"]
    annotations = job.get("annotations") or []

    if not annotations:
        return jsonify({"ok": False, "error": "尚未框选任何位置"}), 400

    # 设置：优先用预览页已保存的，前端若带了则覆盖
    settings = data.get("settings") or job.get("settings") or {}
    if data.get("settings"):
        with _JOBS_LOCK:
            job["settings"] = settings
    params = _build_params(settings)

    output_path = os.path.join(OUTPUT_DIR, f"{job_id}_filled.pdf")
    try:
        generate_filled_pdf(job["pdf"], annotations, output_path, params)
    except Exception as e:
        return jsonify({"ok": False, "error": f"生成失败: {e}"}), 500

    return jsonify({"ok": True, "result": url_for("result", job_id=job_id)})


@app.route("/result/<job_id>")
def result(job_id: str):
    output_path = os.path.join(OUTPUT_DIR, f"{job_id}_filled.pdf")
    if not os.path.exists(output_path):
        return "尚未生成", 404
    job = JOBS.get(job_id) or {}
    return render_template(
        "result.html",
        job_id=job_id,
        page_count=job.get("page_count", 1),
        fonts=_list_fonts(),
        settings=job.get("settings") or {},
    )


@app.route("/result_preview/<job_id>/<int:page>")
def result_preview(job_id: str, page: int):
    """返回已生成 PDF 某一页的预览图。"""
    output_path = os.path.join(OUTPUT_DIR, f"{job_id}_filled.pdf")
    if not os.path.exists(output_path):
        return "not found", 404
    from pdf_scanner import render_page_to_png_bytes
    png = render_page_to_png_bytes(output_path, page - 1, dpi=120)
    return Response(png, mimetype="image/png")


@app.route("/download/<job_id>")
def download(job_id: str):
    output_path = os.path.join(OUTPUT_DIR, f"{job_id}_filled.pdf")
    if not os.path.exists(output_path):
        return "文件不存在", 404
    return send_file(output_path, as_attachment=True, download_name="filled.pdf")


@app.route("/static/<path:filename>")
def static_files(filename: str):
    return send_from_directory(os.path.join(BASE_DIR, "static"), filename)


if __name__ == "__main__":
    _debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=_debug, host="127.0.0.1", port=5000)
