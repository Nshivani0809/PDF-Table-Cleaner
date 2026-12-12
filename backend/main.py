from __future__ import annotations

import io
import re
from typing import Any

import pandas as pd
import pdfplumber
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape, portrait
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

app = FastAPI(title="PDF Table Cleaner", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "https://pdf-table-omega.vercel.app",
    ],
    allow_origin_regex=r"https://.*\\.vercel\\.app",
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

MAX_FILE_BYTES = 20 * 1024 * 1024


def clean_cell(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\\s+", " ", str(value)).strip()


def extract_tables(pdf_bytes: bytes) -> list[dict[str, Any]]:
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
                    })
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not read this PDF: {exc}") from exc
    return found


def make_excel(tables: list[dict[str, Any]]) -> bytes:
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        for item in tables:
            df = pd.DataFrame(item["rows"])
            sheet = f"Table_{item['global_index']}"[:31]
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

    detected = extract_tables(pdf_bytes)
    if len(detected) < 2:
        raise HTTPException(
            status_code=422,
            detail=f"Only {len(detected)} table(s) detected. At least two are required to remove the second table.",
        )

    removed = detected[1]
    kept = [item for i, item in enumerate(detected) if i != 1]
    excel_bytes = make_excel(kept)
    pdf_out = make_a4_pdf(kept, landscape_mode=(orientation == "landscape"))

    return {
        "message": "Processed successfully. The second detected table was removed.",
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
        "excel_base64": __import__("base64").b64encode(excel_bytes).decode("ascii"),
        "pdf_base64": __import__("base64").b64encode(pdf_out).decode("ascii"),
    }
}