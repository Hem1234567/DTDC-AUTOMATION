"""Human-readable run report and summary.xlsx export."""
from __future__ import annotations

import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import RunState
from .utils import format_duration, sanitize_filename

SUMMARY_COLUMNS = [
    ("Company", 28),
    ("Status", 22),
    ("Dockets", 10),
    ("Found", 9),
    ("Missing", 9),
    ("Inspection", 13),
    ("Rows", 9),
    ("Duration", 12),
    ("Output file", 36),
    ("Warnings", 44),
    ("Error", 44),
]


def generate_report(
    run: RunState,
    stats: Dict[str, Any],
    run_dir: str | Path,
    screenshots: Optional[List[str]] = None,
) -> Path:
    run_dir = Path(run_dir)
    output = run_dir / "run_report.md"
    kpis = stats.get("kpis", {})
    lines: List[str] = []
    lines.append(f"# DTDC Office run report — {run.run_id}")
    lines.append("")
    lines.append(f"- **Status:** {run.status}")
    lines.append(f"- **Started:** {run.started_at or '—'}")
    lines.append(f"- **Finished:** {run.ended_at or '—'}")
    lines.append(f"- **Elapsed:** {stats.get('elapsed', '—')}")
    lines.append(f"- **Companies:** {kpis.get('companies', {}).get('done', 0)} done / {stats.get('company_count', 0)} total")
    lines.append(f"- **Unique dockets:** {kpis.get('dockets', {}).get('total', 0)}")
    lines.append(f"- **Found in DTDC:** {kpis.get('found', {}).get('count', 0)} ({kpis.get('found', {}).get('percent', 0)}%)")
    lines.append(f"- **Missing:** {kpis.get('found', {}).get('missing', 0)}")
    lines.append(f"- **Delivered:** {kpis.get('delivered', {}).get('count', 0)}")
    lines.append(f"- **Duplicates removed:** {kpis.get('dockets', {}).get('duplicates_removed', 0)}")
    lines.append(f"- **Rejected tokens:** {kpis.get('dockets', {}).get('rejected', 0)}")
    lines.append("")
    lines.append("## Per-company timeline")
    lines.append("")
    timeline = {row.get("company"): row for row in (stats.get("charts", {}) or {}).get("timeline", [])}
    for index, job in enumerate(run.companies, start=1):
        lines.append(f"### {index}. {job.name}")
        lines.append("")
        status = job.status
        inspection = (job.inspection or {}).get("passed")
        lines.append(f"- Status: **{status}**")
        lines.append(f"- Dockets: {len(job.dockets)} · Found: {job.found_count} · Missing: {len(job.missing_dockets)}")
        lines.append(f"- Inspection: {'passed' if inspection else 'not passed'}")
        if job.output_name:
            lines.append(f"- Output: `{job.output_path or job.output_name}`")
        if job.error:
            lines.append(f"- Error: {job.error}")
        if job.rejected_tokens:
            lines.append("- Rejected tokens:")
            for token in job.rejected_tokens:
                lines.append(f"  - `{token.token}` (line {token.line}): {token.reason}")
        if job.missing_dockets:
            lines.append("- Missing dockets: " + ", ".join(f"`{d}`" for d in job.missing_dockets))
        segments = timeline.get(job.name, {}).get("segments", [])
        if segments:
            lines.append("")
            lines.append("| Step | Duration | Status |")
            lines.append("|---|---:|---|")
            for seg in segments:
                lines.append(
                    f"| {seg.get('step')}. {seg.get('step_name')} | {format_duration(seg.get('seconds', 0))} | "
                    f"{'running' if seg.get('active') else 'done'} |"
                )
        lines.append("")

    if stats.get("issues"):
        lines.append("## Issues and warnings")
        lines.append("")
        for issue in stats["issues"]:
            lines.append(f"- **{issue.get('company', 'Run')}:** {issue.get('title')} — {issue.get('plain')}")
        lines.append("")

    if run.warnings or run.errors:
        lines.append("## Run messages")
        lines.append("")
        for message in run.warnings:
            lines.append(f"- Warning: {message}")
        for message in run.errors:
            lines.append(f"- Error: {message}")
        lines.append("")

    screenshots = screenshots or []
    if screenshots:
        lines.append("## Screenshots")
        lines.append("")
        for shot in screenshots:
            lines.append(f"- `{shot}`")
        lines.append("")

    lines.append("## Files")
    lines.append("")
    lines.append(f"- Run folder: `{run_dir}`")
    if run.output_dir:
        lines.append(f"- Final files: `{run.output_dir}`")
    if run.outputs_zip:
        lines.append(f"- ZIP: `{run.outputs_zip}`")
    lines.append("")
    output.write_text("\n".join(lines), encoding="utf-8")
    return output


def generate_summary_xlsx(
    run: RunState,
    stats: Dict[str, Any],
    path: str | Path,
) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Run summary"
    header_fill = PatternFill("solid", fgColor="EDE9DE")
    for col, (name, width) in enumerate(SUMMARY_COLUMNS, start=1):
        cell = ws.cell(row=1, column=col, value=name)
        cell.font = Font(bold=True)
        cell.fill = header_fill
        cell.alignment = Alignment(vertical="center")
        ws.column_dimensions[get_column_letter(col)].width = width
    rows = stats.get("companies") or []
    for r_index, row in enumerate(rows, start=2):
        inspection = row.get("inspection") or {}
        if inspection.get("passed"):
            inspection_text = "passed"
        elif inspection:
            inspection_text = "issues"
        else:
            inspection_text = "—"
        values = [
            row.get("name"),
            row.get("status"),
            row.get("dockets"),
            row.get("found"),
            row.get("missing"),
            inspection_text,
            row.get("rows"),
            row.get("duration"),
            row.get("file_name") or "",
            " · ".join(row.get("warnings") or []),
            row.get("error") or "",
        ]
        for c_index, value in enumerate(values, start=1):
            ws.cell(row=r_index, column=c_index, value=value)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(SUMMARY_COLUMNS))}{len(rows) + 1}"
    wb.save(target)
    wb.close()
    return target


def make_outputs_zip(run: RunState, run_dir: str | Path) -> Optional[Path]:
    output_dir = Path(run.output_dir or (Path(run_dir) / "output"))
    if not output_dir.exists():
        return None
    files = [p for p in output_dir.rglob("*") if p.is_file()]
    if not files:
        return None
    target = Path(run_dir) / f"DTDC_Office_{sanitize_filename(run.run_id, suffix='')}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in files:
            archive.write(file, arcname=file.relative_to(output_dir))
    return target
