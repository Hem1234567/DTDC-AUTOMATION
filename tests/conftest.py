from __future__ import annotations

import sys
from pathlib import Path

import pytest
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from office.config import load_config
from office.models import CompanyJob


@pytest.fixture()
def config():
    cfg = load_config()
    cfg["mapping_confirmed"] = True
    cfg["source_mapping"] = {}
    return cfg


@pytest.fixture()
def company():
    return CompanyJob(
        id="acme-1",
        name="Acme Traders",
        original_name="Acme Traders",
        dockets=["D1234567890", "7000012345", "D9999999999"],
    )


@pytest.fixture()
def raw_workbook(tmp_path):
    path = tmp_path / "raw_download.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["DTDC Bulk Tracking — Detailed Format"])
    ws.append([f"Report generated for one batch"])
    ws.append([])
    ws.append([
        "S.No", "CnNo", "Last Milestone", "Destination City", "Destination Pincode",
        "Booking Date", "Weight", "No. of Pieces", "EDD Date", "Origin City", "Service Type",
    ])
    ws.append([1, "D1234567890", "Delivered", "Mumbai", "400001", "01-10-2026", 1.5, 2, "05-10-2026", "Bengaluru", "Express"])
    ws.append([2, "7000012345", "In Transit — Reached Hub", "Pune", "411001", "02-10-2026", 2, 1, "07-10-2026", "Bengaluru", "Surface"])
    wb.save(path)
    return path


@pytest.fixture()
def raw_workbook_all_found(tmp_path):
    path = tmp_path / "raw_all.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["CnNo", "Last Milestone", "Destination City", "Destination Pincode", "Booking Date", "Weight", "No. of Pieces", "EDD Date"])
    for idx, docket in enumerate(["D1234567890", "7000012345", "D9999999999"]):
        ws.append([docket, "Delivered", "Mumbai", "400001", "01-10-2026", 1.5, 2, "05-10-2026"])
    wb.save(path)
    return path


@pytest.fixture()
def make_company():
    def factory(name="Acme Traders", dockets=None):
        return CompanyJob(
            id=name.lower().replace(" ", "-"),
            name=name,
            original_name=name,
            dockets=list(dockets or ["D1234567890"]),
        )
    return factory
