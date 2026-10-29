"""Local DTDC mock: pages are static; this router generates tracking workbooks."""
from __future__ import annotations

import io
from datetime import date, timedelta
from typing import List

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

router = APIRouter(prefix="/mock", tags=["mock"])

CITIES = [
    ("Mumbai", "400001"),
    ("Delhi", "110001"),
    ("Bengaluru", "560001"),
    ("Pune", "411001"),
    ("Chennai", "600001"),
    ("Hyderabad", "500001"),
    ("Kolkata", "700001"),
    ("Ahmedabad", "380001"),
]
MILESTONES = [
    "Delivered",
    "Out for Delivery",
    "In Transit — Reached Hub",
    "Booked / Picked Up",
    "Exception / Hold",
    "RTO / Returned",
]
EXTRAS = ["Origin City", "Service Type", "Booking Office", "Remarks"]


def _read_dockets(content: bytes) -> List[str]:
    wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    dockets: List[str] = []
    try:
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        header_idx = 0
        header_col = 0
        for i, row in enumerate(rows[:10]):
            for j, value in enumerate(row):
                if str(value or "").strip().lower() in (
                    "consignment no", "consignment number", "docket no", "docket number",
                    "consg_number", "consg number",
                ):
                    header_idx, header_col = i, j
                    break
            else:
                continue
            break
        for row in rows[header_idx + 1 :]:
            if header_col >= len(row):
                continue
            value = row[header_col]
            if value is None:
                continue
            text = str(value).strip()
            if text:
                dockets.append(text)
    finally:
        wb.close()
    return dockets


def _mock_row(docket: str, index: int) -> dict:
    city, pin = CITIES[index % len(CITIES)]
    milestone = MILESTONES[index % len(MILESTONES)]
    booking = date.today() - timedelta(days=8 - (index % 5))
    edd = date.today() + timedelta(days=(index % 7) - 1)
    weight = round(0.5 + (index % 9) * 0.75, 2)
    return {
        "S.No": index + 1,
        "CnNo": docket,
        "Last Milestone": milestone,
        "Destination City": city,
        "Destination Pincode": pin,
        "Booking Date": booking.strftime("%d-%m-%Y"),
        "Weight": weight,
        "No. of Pieces": 1 + (index % 4),
        "EDD Date": edd.strftime("%d-%m-%Y"),
        "Origin City": "Bengaluru",
        "Service Type": "Express" if index % 2 == 0 else "Surface",
        "Booking Office": "BLR-01",
        "Remarks": "Mock shipment",
    }


def _make_tracking_workbook(dockets: List[str]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Bulk Tracking Result"
    ws["A1"] = "DTDC Bulk Tracking — Detailed Format"
    ws["A1"].font = Font(bold=True, size=14, color="8F352B")
    ws["A2"] = f"Generated {date.today().isoformat()} · {len(dockets)} consignment(s) · mock data"
    ws["A2"].font = Font(italic=True, color="777168")
    columns = [
        "S.No", "CnNo", "Last Milestone", "Destination City", "Destination Pincode",
        "Booking Date", "Weight", "No. of Pieces", "EDD Date", *EXTRAS,
    ]
    header_row = 3
    fill = PatternFill("solid", fgColor="EDE9DE")
    for col, name in enumerate(columns, start=1):
        cell = ws.cell(row=header_row, column=col, value=name)
        cell.font = Font(bold=True)
        cell.fill = fill
        cell.alignment = Alignment(vertical="center")
    for index, docket in enumerate(dockets):
        record = _mock_row(docket, index)
        for col, name in enumerate(columns, start=1):
            value = record.get(name, "")
            cell = ws.cell(row=header_row + 1 + index, column=col, value=value)
            if name in ("CnNo", "Destination Pincode"):
                cell.number_format = "@"
                cell.value = str(value)
    widths = {
        "A": 8, "B": 22, "C": 30, "D": 22, "E": 20, "F": 15,
        "G": 11, "H": 14, "I": 15, "J": 18, "K": 16, "L": 18, "M": 30,
    }
    for letter, width in widths.items():
        ws.column_dimensions[letter].width = width
    ws.freeze_panes = "A4"
    output = io.BytesIO()
    wb.save(output)
    wb.close()
    return output.getvalue()


@router.post("/api/track")
async def track_consignments(file: UploadFile = File(...), format: str = Form("normal")):
    if format != "detailed":
        raise HTTPException(status_code=400, detail="Detailed Format must be selected.")
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    try:
        dockets = _read_dockets(content)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read the workbook: {exc}")
    if not dockets:
        raise HTTPException(status_code=400, detail="No consignment numbers were found in column A.")
    if any(docket.upper().startswith("FAIL") for docket in dockets):
        raise HTTPException(status_code=400, detail="Mock forced tracking failure for this test.")
    if len(dockets) > 5000:
        raise HTTPException(status_code=400, detail="The site limit is 5000 consignments per upload.")
    payload = _make_tracking_workbook(dockets)
    filename = "DTDC_Tracking_Detailed.xlsx"
    return StreamingResponse(
        io.BytesIO(payload),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Docket-Rows": str(len(dockets)),
            "Cache-Control": "no-store",
        },
    )


@router.get("/files/dtdc_bulk_template.xlsx")
async def template():
    wb = Workbook()
    ws = wb.active
    ws.title = "Template"
    ws["A1"] = "Consignment No"
    ws["A1"].font = Font(bold=True)
    ws.column_dimensions["A"].width = 24
    output = io.BytesIO()
    wb.save(output)
    wb.close()
    return Response(
        content=output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="dtdc_bulk_template.xlsx"',
            "Cache-Control": "no-store",
        },
    )
