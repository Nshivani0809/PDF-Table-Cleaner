from __future__ import annotations

import base64
import io
import re
from typing import Any

import pandas as pd
import pdfplumber
import fitz
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape, portrait
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

app = FastAPI(title="PDF Table Cleaner", version="1.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "https://pdf-table-omega.vercel.app",
    ],
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

MAX_FILE_BYTES = 20 * 1024 * 1024

# These phrases identify the separate footer sheet produced by the
# converter used for the supplied delivery-challan sample.
FOOTER_MARKERS = (
    "simple invoicing",
    "billing and payments",
    "computer generated document",
    "visit getswipe.in",
    "powered by",
)


def clean_cell(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def find_footer_lines(pdf_bytes: bytes) -> list[dict[str, Any]]:
    """Find converter-style footer text near the bottom of each page."""
    footer_lines: list[dict[str, Any]] = []
    try:
        document = fitz.open(stream=pdf_bytes, filetype="pdf")
        for page_number, page in enumerate(document, start=1):
            page_height = page.rect.height
            data = page.get_text("dict")
            for block in data.get("blocks", []):
                for line in block.get("lines", []):
                    spans = line.get("spans", [])
                    text = clean_cell(" ".join(span.get("text", "") for span in spans))
                    if not text:
                        continue
                    y0 = min((span["bbox"][1] for span in spans), default=0)
                    lower_text = text.lower()
                    is_footer_marker = any(marker in lower_text for marker in FOOTER_MARKERS)
                    is_page_disclaimer = bool(
                        re.search(r"page\s+\d+\s*/\s*\d+", lower_text)
                        and ("computer generated" in lower_text or "no signature" in lower_text)
                    )
                    if y0 >= page_height * 0.88 and (is_footer_marker or is_page_disclaimer):
                        rects = [fitz.Rect(span["bbox"]) for span in spans if span.get("text", "").strip()]
                        if rects:
                            footer_lines.append({
                                "page": page_number,
                                "text": text,
                                "rect": (
                                    min(r.x0 for r in rects),
                                    min(r.y0 for r in rects),
                                    max(r.x1 for r in rects),
                                    max(r.y1 for r in rects),
                                ),
                            })
        document.close()
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not inspect PDF footer: {exc}") from exc
    return footer_lines


def extract_tables(pdf_bytes: bytes) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    found: list[dict[str, Any]] = []
    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            for page_number, page in enumerate(pdf.pages, start=1):
                for table_number, raw_table in enumerate(page.extract_tables() or [], start=1):
                    rows = [[clean_cell(cell) for cell in row] for row in raw_table if row]
                    rows = [row for row in rows if any(cell for cell in row)]
                    if not rows:
                        continue
                    width = max(len(row) for row in rows)
                    rows = [row + [""] * (width - len(row)) for row in rows]
                    found.append({
                        "global_index": len(found) + 1,
                        "page": page_number,
                        "page_table_index": table_number,
                        "rows": rows,
                        "kind": "table",
                    })

        footer_lines = find_footer_lines(pdf_bytes)
        # A footer exported as its own Excel tab is a separate detected section.
        if footer_lines:
            footer_rows = [[line["text"]] for line in footer_lines]
            found.append({
                "global_index": len(found) + 1,
                "page": footer_lines[0]["page"],
                "page_table_index": 2,
                "rows": footer_rows,
                "kind": "footer",
            })
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not read this PDF: {exc}") from exc
    return found, footer_lines


def make_excel(tables: list[dict[str, Any]]) -> bytes:
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        for position, item in enumerate(tables, start=1):
            df = pd.DataFrame(item["rows"])
            sheet = f"Table {position}"[:31]
            df.to_excel(writer, sheet_name=sheet, index=False, header=False)
            ws = writer.sheets[sheet]
            ws.freeze_panes = "A1"
            for column_cells in ws.columns:
                letter = column_cells[0].column_letter
                max_len = max((len(str(c.value or "")) for c in column_cells), default=10)
                ws.column_dimensions[letter].width = min(max(max_len + 2, 12), 42)
    output.seek(0)
    return output.read()


def make_a4_pdf(tables: list[dict[str, Any]], landscape_mode: bool = False) -> bytes:
    output = io.BytesIO()
    page_size = landscape(A4) if landscape_mode else portrait(A4)
    doc = SimpleDocTemplate(
        output, pagesize=page_size,
        rightMargin=28, leftMargin=28, topMargin=32, bottomMargin=32,
        title="Cleaned PDF",
    )
    styles = getSampleStyleSheet()
    story = []
    usable_width = page_size[0] - 56

    for position, item in enumerate(tables):
        if position:
            story.append(Spacer(1, 14))
        story.append(Paragraph(f"Table {item['global_index']} (original page {item['page']})", styles["Heading3"]))
        data = item["rows"]
        col_count = max(len(row) for row in data)
        col_widths = [usable_width / col_count] * col_count
        pdf_table = Table(data, colWidths=col_widths, repeatRows=1, hAlign="LEFT")
        pdf_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EEF7")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#17365D")),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("LEADING", (0, 0), (-1, -1), 9),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#AAB4C2")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(pdf_table)

    if not story:
        story.append(Paragraph("No tables remained after processing.", styles["BodyText"]))
    doc.build(story)
    output.seek(0)
    return output.read()


def remove_footer_from_original_pdf(pdf_bytes: bytes, footer_lines: list[dict[str, Any]]) -> bytes:
    """
    Remove the converter's separate watermark/footer image objects and footer text.
    The original PDF page is edited in place: the challan table, vector rules,
    supplier logo, and all other page content are not reconstructed or redrawn.
    """
    document = fitz.open(stream=pdf_bytes, filetype="pdf")
    footer_pages = {line["page"] - 1 for line in footer_lines}

    for page_index, page in enumerate(document):
        page_width = page.rect.width
        page_height = page.rect.height

        # Find only standalone, page-sized square image overlays (the diagonal
        # watermark in the supplied converter PDF) and the small bottom-right
        # branding image. Do not remove the supplier logo or ordinary content.
        image_xrefs = {item[0] for item in page.get_images(full=True)}
        for xref in image_xrefs:
            for rect in page.get_image_rects(xref):
                is_large_square_overlay = (
                    rect.width >= page_width * 0.85
                    and rect.height >= page_height * 0.65
                    and 0.85 <= (rect.width / max(rect.height, 1)) <= 1.15
                )
                is_bottom_right_footer_art = (
                    rect.y0 >= page_height * 0.90
                    and rect.x0 >= page_width * 0.50
                )
                if is_large_square_overlay or is_bottom_right_footer_art:
                    page.delete_image(xref)
                    break

        # Redact only the exact footer text spans detected earlier. Never paint
        # a broad footer band over the challan's bank/signatory section.
        if page_index in footer_pages:
            for line in footer_lines:
                if line["page"] - 1 == page_index:
                    page.add_redact_annot(fitz.Rect(line["rect"]), fill=(1, 1, 1))

    for page in document:
        page.apply_redactions(images=0, graphics=0, text=0)

    result = document.tobytes(garbage=4, deflate=True)
    document.close()
    return result

@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/process")
async def process_pdf(file: UploadFile = File(...), orientation: str = "portrait"):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Please upload a PDF file.")
    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(pdf_bytes) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="File is too large. Maximum size is 20 MB.")

    detected, footer_lines = extract_tables(pdf_bytes)
    if len(detected) < 2:
        raise HTTPException(
            status_code=422,
            detail=f"Only {len(detected)} section(s) detected. At least two are required to remove the second section.",
        )

    removed = detected[1]
    kept = [item for i, item in enumerate(detected) if i != 1]
    excel_bytes = make_excel(kept)

    # Preserve the source PDF's exact layout, logo, borders and images when
    # the second detected section is its converter-style footer.
    if removed["kind"] == "footer":
        pdf_out = remove_footer_from_original_pdf(pdf_bytes, footer_lines)
    else:
        pdf_out = make_a4_pdf(kept, landscape_mode=(orientation == "landscape"))

    return {
        "message": "Processed successfully. The second detected section was removed.",
        "detected_table_count": len(detected),
        "removed_table": {
            "table_number": 2,
            "original_page": removed["page"],
            "table_on_page": removed["page_table_index"],
        },
        "remaining_tables": [
            {"table_number": item["global_index"], "original_page": item["page"]}
            for item in kept
        ],
        "excel_base64": base64.b64encode(excel_bytes).decode("ascii"),
        "pdf_base64": base64.b64encode(pdf_out).decode("ascii"),
    }
