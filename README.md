English | [简体中文](README_zh.md)

# ✍️ HandScribe — Handwriting Simulator

**HandScribe** lets you fill in and grade PDF worksheets as if they were written by hand. Upload a PDF, manually mark the spots to fill, type your answers, and export a realistic handwritten document complete with phone-photo / scanner effects.

## Features

- **Manual box selection** — drag on the page preview to mark where to fill or grade. No fragile auto-detection.
- **Free adjustment** — every box can be moved, resized, and zoomed (Ctrl+scroll) with the mouse as the focal point.
- **Realistic handwriting** — per-character random offset, rotation, shear, height/width variance, baseline arc, and ink variation, driven by a stable seed so tweaking one effect doesn't reshuffle your handwriting.
- **Teacher-style grading** — insert red checkmarks (✓) / crosses (✗) in multiple styles (normal / bold / circled).
- **Real-time effect panel** — adjust washout, contrast, noise, blur, tilt, letter spacing, jitter, baseline curve, line slant, size variance, base font size, pen color, and font with live preview.
- **Phone-photo / scanner effects** — uniform lift + noise + slight tilt + contrast boost (phone), or aging + vignette (scanner). Everything defaults to zero so you add effects deliberately.
- **Per-box font size** — each selected region can have its own size.
- **Custom handwriting fonts** — drop `.ttf/.ttc` files into `static/fonts/` and pick them in the UI.
- **High-res export** — PDF rendered at 220 DPI, with handwriting enlarged to match the on-page feel.

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Start the app (use your project venv if you have one)
.venv/Scripts/python.exe app.py

# 3. Open in browser
http://127.0.0.1:5000
```

> In PyCharm, just run `app.py` and open http://127.0.0.1:5000.

## How to Use

1. **Home page** — pick a handwriting font, then upload a PDF (or drag & drop; uploads auto-submit with feedback).
2. **Edit page** — drag boxes on the page to mark answer positions.
   - Click a box to select it; drag to move, drag a corner handle to resize.
   - Right panel: set type (text / check / cross), content, mark style, and **per-box font size**.
   - **Ctrl + scroll** to zoom around the mouse.
   - Each new box auto-focuses the text input so you can type immediately.
   - **Delete** removes the selected box; **Esc** deselects.
3. **Preview page** — real-time effect panel on the left, live preview on the right.
   - All effects start at **0**; add washout / contrast / noise / blur / tilt / jitter / arc / slant / size variance as you like.
   - **Ctrl + scroll** to inspect details.
   - **Download PDF** to export the final result.

## Project Structure

```
HandScribe/
├── app.py                   # Flask web app
├── pdf_scanner.py           # PDF page rendering helpers
├── handwriting_generator.py # handwriting + check/cross rendering
├── scan_effect.py           # phone / scanner effects
├── pdf_output.py            # final PDF composition (per box)
├── make_sample_pdf.py       # generates a sample fill-in-blank PDF
├── templates/               # HTML templates (box editor, preview)
├── static/fonts/            # drop your handwriting fonts here
├── uploads/                 # uploaded PDFs
└── output/                  # generated PDFs
```

## Handwriting Fonts

The app defaults to system KaiTi. For a more authentic look, place a **licensed** handwriting font (`.ttf`/`.ttc`) into `static/fonts/` and select it on the home page.

## Tuning (Optional)

All effects are heuristic and adjustable:

- `handwriting_generator.py` → `HandwritingStyle`: rotation, spacing, shear, scale, arc, ink.
- `scan_effect.py` → `ScanParams`: `style` (`phone` / `scan`), washout, contrast, noise, blur, tilt.
- `pdf_output.py` → `_pick_font_size` / `_compose_page`: font-size logic and text placement.

## Notes

- Use **licensed** handwriting fonts.
- The exported PDF is a rasterized (page-to-image) document — ideal for handwriting simulation.
