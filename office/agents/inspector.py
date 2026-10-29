"""Inspector: strict quality control for the final workbook."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from openpyxl import load_workbook

from ..models import BLANK_COLUMNS, REQUIRED_COLUMNS, CompanyJob, InspectionReport
from ..utils import clean_text, excel_value_to_text


class Inspector:
    def __init__(self, missing_row_policy: str = "append_row"):
        self.missing_row_policy = missing_row_policy

    def inspect(self, output_path: str | Path, job: CompanyJob) -> InspectionReport:
        issues: List[Dict[str, Any]] = []
        checks: List[Dict[str, Any]] = []

        def add_check(check_id: str, label: str, passed: bool, detail: str = "") -> None:
            checks.append(
                {"id": check_id, "label": label, "passed": bool(passed), "detail": detail}
            )
            if not passed:
                issues.append(
                    {
                        "id": check_id,
                        "severity": "error",
                        "title": label,
                        "detail": detail,
                        "plain": self._plain_issue(check_id, detail),
                    }
                )

        path = Path(output_path)
        if not path.exists():
            add_check("file_exists", "Output file exists", False, f"Missing file: {path}")
            return InspectionReport(passed=False, issues=issues, checks=checks)
        add_check("file_exists", "Output file exists", True)

        try:
            wb = load_workbook(path, data_only=True)
        except Exception as exc:
            add_check("file_readable", "Output workbook is readable", False, str(exc))
            return InspectionReport(passed=False, issues=issues, checks=checks)
        add_check("file_readable", "Output workbook is readable", True)

        if len(wb.worksheets) != 1:
            add_check(
                "single_sheet",
                "Workbook has exactly one sheet",
                False,
                f"Found {len(wb.worksheets)} sheets: {', '.join(ws.title for ws in wb.worksheets)}",
            )
        else:
            add_check("single_sheet", "Workbook has exactly one sheet", True)

        ws = wb.worksheets[0]
        if ws.title != "Tracking":
            add_check(
                "sheet_name",
                "Sheet is named Tracking",
                False,
                f"Found sheet name '{ws.title}'.",
            )
        else:
            add_check("sheet_name", "Sheet is named Tracking", True)

        headers = [excel_value_to_text(ws.cell(row=1, column=i).value).strip() for i in range(1, ws.max_column + 1)]
        # Drop trailing empty header columns to distinguish a real extra column
        # from a styling artifact.
        while headers and not headers[-1]:
            headers.pop()
        header_ok = headers == REQUIRED_COLUMNS
        add_check(
            "headers",
            "Headers exactly match the 11 required columns",
            header_ok,
            "Found: " + " | ".join(headers) if not header_ok else "",
        )
        if ws.max_column > len(REQUIRED_COLUMNS):
            add_check(
                "no_extra_columns",
                "No extra columns",
                False,
                f"Sheet has {ws.max_column} columns; expected {len(REQUIRED_COLUMNS)}.",
            )
        else:
            add_check("no_extra_columns", "No extra columns", True)

        expected_rows = len({str(d).casefold() for d in job.dockets})
        cn_values: List[str] = []
        s_no_ok = True
        blank_ok = True
        text_ok = True
        empty_rows: List[int] = []
        text_details: List[str] = []
        header_index = {name: i + 1 for i, name in enumerate(REQUIRED_COLUMNS)}

        for row in range(2, ws.max_row + 1):
            values = [ws.cell(row=row, column=col).value for col in range(1, len(REQUIRED_COLUMNS) + 1)]
            if not any(clean_text(str(v)).strip() for v in values if v is not None):
                empty_rows.append(row)
                continue
            cn = excel_value_to_text(values[header_index["CnNo"] - 1]).strip()
            if cn:
                cn_values.append(cn)
            s_no = values[header_index["S.No"] - 1]
            expected_s = row - 1
            try:
                if int(float(str(s_no))) != expected_s:
                    s_no_ok = False
            except (TypeError, ValueError):
                s_no_ok = False
            for name in BLANK_COLUMNS:
                value = values[header_index[name] - 1]
                if value is not None and clean_text(str(value)).strip() != "":
                    blank_ok = False
            for name in ("CnNo", "Destination Pincode"):
                cell = ws.cell(row=row, column=header_index[name])
                if cell.value is not None and clean_text(str(cell.value)).strip():
                    is_text = cell.data_type == "s" or isinstance(cell.value, str)
                    format_ok = cell.number_format == "@"
                    if not (is_text and format_ok):
                        text_ok = False
                        text_details.append(
                            f"Row {row} {name}: data_type={cell.data_type}, format={cell.number_format!r}"
                        )

        add_check(
            "row_count",
            "Row count matches unique input dockets",
            len(cn_values) == expected_rows,
            f"Expected {expected_rows} docket rows, found {len(cn_values)}.",
        )
        add_check("s_no", "S.No is continuous 1..n", s_no_ok, "" if s_no_ok else "S.No values are not 1..n.")
        add_check(
            "blank_columns",
            "NEW WEIGHT and AMOUNT are completely blank",
            blank_ok,
            "" if blank_ok else "One or more manual-entry cells contain data.",
        )
        add_check(
            "text_identifiers",
            "CnNo and Destination Pincode are stored as text",
            text_ok,
            "; ".join(text_details[:6]),
        )
        add_check(
            "no_empty_rows",
            "No fully empty rows",
            not empty_rows,
            f"Empty rows: {empty_rows[:10]}" if empty_rows else "",
        )

        input_keys = {str(d).casefold(): str(d) for d in job.dockets}
        seen: Dict[str, int] = {}
        unexpected: List[str] = []
        for cn in cn_values:
            key = cn.casefold()
            seen[key] = seen.get(key, 0) + 1
            if key not in input_keys:
                unexpected.append(cn)
        duplicates = [cn for cn, count in seen.items() if count > 1]
        missing = [original for key, original in input_keys.items() if key not in seen]
        add_check(
            "every_docket_once",
            "Every input docket appears exactly once",
            not missing and not duplicates and not unexpected,
            self._docket_detail(missing, duplicates, unexpected),
        )

        # The marker rows must say why they are blank.
        marker_failures: List[str] = []
        for row in range(2, ws.max_row + 1):
            cn = excel_value_to_text(ws.cell(row=row, column=header_index["CnNo"]).value).strip()
            if cn.casefold() not in input_keys:
                continue
            milestone = excel_value_to_text(
                ws.cell(row=row, column=header_index["Last Milestone"]).value
            ).strip()
            weight = ws.cell(row=row, column=header_index["Weight"]).value
            city = ws.cell(row=row, column=header_index["Destination City"]).value
            if milestone == "NOT FOUND IN DTDC OUTPUT" and (weight not in (None, "") or city not in (None, "")):
                marker_failures.append(cn)
        add_check(
            "not_found_rows",
            "Missing-docket rows are labelled and otherwise blank",
            not marker_failures,
            f"Marker rows with extra data: {marker_failures}" if marker_failures else "",
        )

        wb.close()
        passed = all(check["passed"] for check in checks)
        return InspectionReport(passed=passed, issues=issues, checks=checks)

    @staticmethod
    def _docket_detail(missing: List[str], duplicates: List[str], unexpected: List[str]) -> str:
        parts: List[str] = []
        if missing:
            parts.append(f"Missing: {', '.join(missing[:20])}")
        if duplicates:
            parts.append(f"Duplicated: {', '.join(duplicates[:20])}")
        if unexpected:
            parts.append(f"Unexpected: {', '.join(unexpected[:20])}")
        return "; ".join(parts)

    @staticmethod
    def _plain_issue(check_id: str, detail: str) -> str:
        mapping = {
            # The full map is intentionally kept here so UI messages stay human.
            "file_exists": "The final file was not created. The run report has the exact path.",
            "file_readable": "The final file could not be opened. It may be corrupt or locked.",
            "single_sheet": "The workbook has more sheets than expected. Keep only the Tracking sheet.",
            "sheet_name": "The sheet must be named Tracking.",
            "headers": "The header row does not match the 11 required columns exactly.",
            "no_extra_columns": "There are columns outside the 11-column specification.",
            "row_count": "The number of rows does not match the unique dockets you pasted.",
            "s_no": "The S.No column is not continuous from 1 to the last row.",
            "blank_columns": "NEW WEIGHT and AMOUNT are reserved for manual entry and must be blank.",
            "text_identifiers": "Consignment numbers and pincodes must stay text so leading zeros are not lost.",
            "no_empty_rows": "The workbook contains fully blank rows.",
            "every_docket_once": "Some input dockets are missing or appear more than once.",
            "not_found_rows": "Rows marked as not found should contain only the docket and the marker.",
        }
        return mapping.get(check_id, detail or "This check did not pass.")


class InspectorAgent:
    """Agent wrapper around the strict Inspector checks."""

    id = "inspector"

    def __init__(self, manager):
        self.manager = manager
        from ..models import AGENT_BY_ID

        self.definition = AGENT_BY_ID[self.id]

    @property
    def session(self):
        return getattr(self.manager, "session", None)

    async def inspect(self, job: CompanyJob) -> InspectionReport:
        if not job.output_path:
            raise RuntimeError(f"No final workbook is available for {job.name}.")
        await self.manager.set_step(
            12,
            "Quality control",
            agent=self.id,
            company=job.name,
            plain_english=f"Checking every rule on {job.name}_tracked.xlsx.",
        )
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="working",
            company=job.name,
            task=f"Inspecting {job.output_name or job.name}",
            detail="Headers, dockets, text identifiers, blank columns and row structure.",
            step=12,
            plain_english="The Inspector is checking the headers, docket list and text formats.",
        )
        report = Inspector(
            missing_row_policy=str(self.manager.config.get("missing_row_policy", "append_row"))
        ).inspect(job.output_path, job)
        job.inspection = report.to_dict()
        if report.passed:
            await self.manager.emit(
                type="agent_state",
                agent=self.id,
                state="success",
                company=job.name,
                task="Inspection passed",
                detail=f"{len(report.checks)} checks passed with zero issues.",
                payload={"inspection": report.to_dict()},
                step=12,
                plain_english=f"The QA stamp is green. {job.name}_tracked.xlsx passed every check.",
            )
        else:
            await self.manager.emit(
                type="warning",
                agent=self.id,
                company=job.name,
                state="warning",
                task="Inspection found issues",
                detail=" · ".join(i.get("title", "") for i in report.issues[:5]),
                payload={"inspection": report.to_dict()},
                step=12,
                plain_english="The QA stamp is amber. The file is kept, but the issues are listed in the dashboard.",
            )
        if self.session:
            await self.session.screenshot(
                "step12_inspection_" + ("passed" if report.passed else "warning"),
                step=12,
                company=job.name,
                tag="qa",
            )
        await self.manager.emit(
            type="handoff",
            from_agent=self.id,
            to_agent="dispatcher",
            company=job.name,
            state="walking",
            task=f"Stamped {job.name} file moving to the Outbox",
            payload={"passed": report.passed},
            step=12,
            plain_english="The inspected workbook is sliding into the Outbox.",
        )
        return report
