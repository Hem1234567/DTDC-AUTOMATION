"""Dashboard aggregation.

Final numbers are read from the delivered .xlsx files so the dashboard and the
files the user receives can never disagree. Partial companies fall back to the
in-memory job data until a file exists.
"""
from __future__ import annotations

import math
from collections import Counter, OrderedDict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from openpyxl import load_workbook

from .models import BLANK_COLUMNS, REQUIRED_COLUMNS, CompanyJob, RunState
from .utils import (
    PROJECT_ROOT,
    elapsed_between,
    format_duration,
    human_eta,
    parse_date_text,
    read_json,
)

_FILE_CACHE: Dict[Tuple[str, float], Dict[str, Any]] = {}
NOT_FOUND = "NOT FOUND IN DTDC OUTPUT"

GROUP_ORDER = [
    "Delivered",
    "Out for Delivery",
    "In Transit",
    "Booked / Picked Up",
    "Exception / Hold",
    "RTO / Returned",
    "Not Found",
    "Other",
]


def group_for_milestone(milestone: str, config: Dict[str, Any]) -> str:
    text = str(milestone or "").strip().casefold()
    if text == NOT_FOUND.casefold():
        return "Not Found"
    groups = config.get("milestone_groups") or {}
    for group, keywords in groups.items():
        for keyword in keywords or []:
            if str(keyword).casefold() in text:
                return str(group)
    return "Other"


def _read_headers(row: Iterable[Any]) -> Dict[str, int]:
    return {
        str(value or "").strip(): index
        for index, value in enumerate(row)
        if str(value or "").strip()
    }


def read_output_file(path: str | Path, config: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Read dashboard facts from a delivered workbook, cached by mtime."""
    file_path = Path(path)
    try:
        mtime = file_path.stat().st_mtime
    except OSError:
        return None
    key = (str(file_path.resolve()), mtime)
    if key in _FILE_CACHE:
        return _FILE_CACHE[key]
    try:
        wb = load_workbook(file_path, read_only=True, data_only=True)
        ws = wb.worksheets[0]
        rows = ws.iter_rows(values_only=True)
        header_row = next(rows, None)
        if not header_row:
            wb.close()
            return None
        headers = _read_headers(header_row)
        idx = {name: headers.get(name) for name in REQUIRED_COLUMNS}
        facts = {
            "found": 0,
            "missing": 0,
            "rows": 0,
            "delivered": 0,
            "overdue": 0,
            "edd_parsed": 0,
            "edd_missing": 0,
            "milestones": Counter(),
            "cities": Counter(),
            "edd_dates": Counter(),
            "cn_nos": [],
            "invalid": 0,
        }
        today = date.today()
        for values in rows:
            if not values or not any(v is not None and str(v).strip() for v in values):
                continue
            cn = str(values[idx["CnNo"]] or "").strip() if idx.get("CnNo") is not None else ""
            if not cn:
                continue
            facts["rows"] += 1
            facts["cn_nos"].append(cn)
            milestone = (
                str(values[idx["Last Milestone"]] or "").strip()
                if idx.get("Last Milestone") is not None
                else ""
            )
            if milestone.casefold() == NOT_FOUND.casefold():
                facts["missing"] += 1
                facts["milestones"]["Not Found"] += 1
                continue
            facts["found"] += 1
            group = group_for_milestone(milestone, config)
            facts["milestones"][group] += 1
            if group == "Delivered":
                facts["delivered"] += 1
            city = (
                str(values[idx["Destination City"]] or "").strip()
                if idx.get("Destination City") is not None
                else ""
            )
            facts["cities"][city or "Unknown"] += 1
            edd = (
                str(values[idx["EDD Date"]] or "").strip()
                if idx.get("EDD Date") is not None
                else ""
            )
            parsed = parse_date_text(edd)
            if parsed:
                facts["edd_parsed"] += 1
                facts["edd_dates"][parsed.isoformat()] += 1
                if parsed < today and group != "Delivered":
                    facts["overdue"] += 1
            else:
                facts["edd_missing"] += 1
        wb.close()
        result = dict(facts)
        result["milestones"] = dict(facts["milestones"])
        result["cities"] = dict(facts["cities"])
        result["edd_dates"] = dict(facts["edd_dates"])
        _FILE_CACHE[key] = result
        if len(_FILE_CACHE) > 500:
            _FILE_CACHE.clear()
        return result
    except Exception:
        return None


def _job_duration(job: CompanyJob) -> float:
    if job.started_at and job.finished_at:
        return elapsed_between(job.started_at, job.finished_at)
    if job.started_at:
        return elapsed_between(job.started_at)
    return 0.0


def _job_file_facts(job: CompanyJob, config: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if job.output_path and Path(job.output_path).exists():
        return read_output_file(job.output_path, config)
    return None


def _company_row(job: CompanyJob, index: int, config: Dict[str, Any]) -> Dict[str, Any]:
    facts = _job_file_facts(job, config)
    found = facts["found"] if facts else job.found_count
    missing = facts["missing"] if facts else len(job.missing_dockets)
    rows = facts["rows"] if facts else job.row_count
    inspection = job.inspection or {}
    status = job.status
    file_size = 0
    if job.output_path and Path(job.output_path).exists():
        try:
            file_size = Path(job.output_path).stat().st_size
        except OSError:
            file_size = 0
    return {
        "index": index,
        "id": job.id,
        "name": job.name,
        "status": status,
        "dockets": len(job.dockets),
        "found": found,
        "missing": missing,
        "rows": rows,
        "rejected": len(job.rejected_tokens),
        "duplicates_removed": job.duplicates_removed,
        "inspection": inspection,
        "inspection_passed": inspection.get("passed"),
        "duration_seconds": round(_job_duration(job), 1),
        "duration": format_duration(_job_duration(job)),
        "file_name": job.output_name,
        "file_size": file_size,
        "error": job.error,
        "error_details": job.error_details,
        "warnings": job.warnings,
        "missing_dockets": job.missing_dockets,
        "rejected_tokens": [r.to_dict() for r in job.rejected_tokens],
        "started_at": job.started_at,
        "finished_at": job.finished_at,
        "progress": job.progress,
        "current_step": job.current_step,
    }


def _history(runs_root: Path, current_run_id: Optional[str] = None) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not runs_root.exists():
        return rows
    for state_path in runs_root.glob("*/state.json"):
        data = read_json(state_path, None)
        if not isinstance(data, dict):
            continue
        run_id = data.get("run_id") or state_path.parent.name
        companies = data.get("companies") or []
        dockets = sum(len(c.get("dockets") or []) for c in companies)
        done = sum(1 for c in companies if c.get("status") in ("done", "done_with_warnings"))
        found = sum(int(c.get("found_count") or 0) for c in companies)
        warnings = sum(1 for c in companies if c.get("status") == "done_with_warnings")
        failed = sum(1 for c in companies if c.get("status") == "failed")
        summary = data.get("summary") or {}
        rows.append(
            {
                "run_id": run_id,
                "started_at": data.get("started_at") or data.get("created_at"),
                "ended_at": data.get("ended_at"),
                "status": data.get("status", "unknown"),
                "companies": len(companies),
                "done": done,
                "warnings": warnings,
                "failed": failed,
                "dockets": dockets,
                "found": found,
                "found_percent": round((found / dockets * 100) if dockets else 0, 1),
                "duration_seconds": summary.get("duration_seconds")
                or _history_duration(data),
                "current": run_id == current_run_id,
            }
        )
    rows.sort(key=lambda row: row.get("started_at") or "", reverse=True)
    return rows


def _history_duration(data: Dict[str, Any]) -> float:
    started = data.get("started_at")
    ended = data.get("ended_at")
    if not started:
        return 0.0
    return round(elapsed_between(started, ended), 1)


def _timeline(run: RunState) -> List[Dict[str, Any]]:
    by_company: "OrderedDict[str, List[Dict[str, Any]]]" = OrderedDict()
    for job in run.companies:
        by_company.setdefault(job.name, [])
    for segment in run.timeline:
        company = segment.get("company") or "Setup"
        by_company.setdefault(company, [])
        started = segment.get("started_at")
        ended = segment.get("ended_at")
        seconds = segment.get("seconds")
        if seconds is None:
            seconds = elapsed_between(started, ended)
        by_company[company].append(
            {
                "step": segment.get("step"),
                "step_name": segment.get("step_name"),
                "category": _timeline_category(segment.get("step")),
                "started_at": started,
                "ended_at": ended,
                "seconds": round(float(seconds or 0), 1),
                "active": not bool(ended),
                "start_offset_seconds": round(elapsed_between(run.started_at, started), 1),
            }
        )
    rows: List[Dict[str, Any]] = []
    for company, segments in by_company.items():
        rows.append(
            {
                "company": company,
                "segments": segments,
                "total_seconds": round(sum(s["seconds"] for s in segments), 1),
            }
        )
    return rows


def _timeline_category(step: Any) -> str:
    try:
        step = int(step)
    except (TypeError, ValueError):
        return "Setup"
    if step in (1, 2):
        return "Setup"
    if step == 3:
        return "Sheet"
    if step in (4, 5, 6):
        return "Login/Navigate"
    if step in (7, 8):
        return "Upload"
    if step in (9, 10):
        return "Track/Download"
    if step == 11:
        return "Format"
    if step == 12:
        return "Inspect"
    return "Deliver"


def _edd_chart(companies: List[CompanyJob], config: Dict[str, Any]) -> Dict[str, Any]:
    today = date.today()
    days = [today + timedelta(days=i) for i in range(14)]
    labels = ["Overdue"] + [d.strftime("%d %b") for d in days] + ["Later", "No EDD"]
    values = [0] * len(labels)
    per_company: Dict[str, List[int]] = {}
    for job in companies:
        facts = _job_file_facts(job, config)
        bucket = [0] * len(labels)
        if facts:
            for iso, count in (facts.get("edd_dates") or {}).items():
                try:
                    parsed = date.fromisoformat(iso)
                except ValueError:
                    bucket[-1] += count
                    continue
                if parsed < today:
                    bucket[0] += count
                elif parsed in days:
                    bucket[1 + days.index(parsed)] += count
                else:
                    # Dates beyond the 14-day window are still real EDDs.
                    bucket[-2] += count
            bucket[-1] += int(facts.get("edd_missing") or 0)
        else:
            parsed_values = [parse_date_text(d) for d in job.edd_dates]
            for parsed in parsed_values:
                if parsed is None:
                    bucket[-1] += 1
                elif parsed < today:
                    bucket[0] += 1
                elif parsed in days:
                    bucket[1 + days.index(parsed)] += 1
                else:
                    bucket[-2] += 1
            if not parsed_values and job.dockets:
                bucket[-1] += len(job.dockets)
        for i, count in enumerate(bucket):
            values[i] += count
        per_company[job.name] = bucket
    return {"labels": labels, "values": values, "per_company": per_company}


def build_dashboard_stats(
    run: Optional[RunState],
    config: Dict[str, Any],
    runs_root: Optional[Path] = None,
) -> Dict[str, Any]:
    runs_root = runs_root or (PROJECT_ROOT / "runs")
    if run is None:
        return _empty_stats(runs_root)
    companies = run.companies
    rows = [_company_row(job, i + 1, config) for i, job in enumerate(companies)]
    total_dockets = sum(r["dockets"] for r in rows)
    duplicates = sum(r["duplicates_removed"] for r in rows)
    rejected = sum(r["rejected"] for r in rows)
    found = sum(r["found"] for r in rows)
    missing = sum(r["missing"] for r in rows)
    delivered = 0
    overdue = 0
    edd_parsed = 0
    milestone_counts: Counter = Counter()
    city_counts: Counter = Counter()
    for job in companies:
        facts = _job_file_facts(job, config)
        if facts:
            delivered += int(facts.get("delivered") or 0)
            overdue += int(facts.get("overdue") or 0)
            edd_parsed += int(facts.get("edd_parsed") or 0)
            milestone_counts.update(facts.get("milestones") or {})
            city_counts.update(facts.get("cities") or {})
        else:
            for milestone, count in (job.milestones or {}).items():
                group = group_for_milestone(milestone, config)
                milestone_counts[group] += count
                if group == "Delivered":
                    delivered += count
            city_counts.update(job.cities or {})

    done = sum(1 for job in companies if job.status in ("done", "done_with_warnings"))
    failed = sum(1 for job in companies if job.status == "failed")
    warnings_count = sum(1 for job in companies if job.status == "done_with_warnings")
    queued = sum(1 for job in companies if job.status in ("queued", "sheet_ready", "uploading", "tracking", "downloading", "formatting", "inspecting"))
    completed_rows = [r for r in rows if r["status"] in ("done", "done_with_warnings")]
    avg_company = (
        sum(r["duration_seconds"] for r in completed_rows) / len(completed_rows)
        if completed_rows else None
    )
    elapsed = run.elapsed_seconds()
    remaining = max(0, len(companies) - done - failed)
    eta_seconds: Optional[float] = None
    if avg_company and remaining:
        eta_seconds = avg_company * remaining
    elif remaining:
        historical = _history(runs_root, run.run_id)
        historical_avgs = [
            (row["duration_seconds"] / row["companies"])
            for row in historical
            if row.get("companies") and row.get("duration_seconds")
        ]
        if historical_avgs:
            eta_seconds = (sum(historical_avgs) / len(historical_avgs)) * remaining

    milestone_labels = [label for label in GROUP_ORDER if milestone_counts.get(label, 0)]
    for label in milestone_counts:
        if label not in milestone_labels:
            milestone_labels.append(label)
    city_top = city_counts.most_common(10)
    agent_rows = []
    for agent in run.agents.values():
        avg = (agent.total_task_seconds / agent.tasks_completed) if agent.tasks_completed else 0
        agent_rows.append(
            {
                **agent.to_dict(),
                "average_task_seconds": round(avg, 1),
                "average_task": format_duration(avg) if avg else "—",
            }
        )

    files = []
    for row in rows:
        if row["file_name"]:
            files.append(
                {
                    "company": row["name"],
                    "name": row["file_name"],
                    "size": row["file_size"],
                    "rows": row["rows"],
                    "found": row["found"],
                    "missing": row["missing"],
                    "inspection_passed": row["inspection_passed"],
                    "status": row["status"],
                    "created_at": row["finished_at"],
                }
            )

    issues: List[Dict[str, Any]] = []
    for job in companies:
        for rejected in job.rejected_tokens:
            issues.append(
                {
                    "kind": "rejected_token",
                    "severity": "warning",
                    "company": job.name,
                    "title": f"Rejected token {rejected.token}",
                    "plain": f"Line {rejected.line} in {job.name} was not a valid docket ({rejected.reason}). It was not sent to DTDC.",
                    "action": "Edit the input text and start a new run.",
                }
            )
        if job.duplicates_removed:
            issues.append(
                {
                    "kind": "duplicate_dockets",
                    "severity": "info",
                    "company": job.name,
                    "title": f"{job.duplicates_removed} duplicate docket(s) removed",
                    "plain": f"{job.name} contained the same docket more than once; only the first was kept.",
                }
            )
        for docket in job.missing_dockets:
            issues.append(
                {
                    "kind": "missing_docket",
                    "severity": "warning",
                    "company": job.name,
                    "title": f"Not found: {docket}",
                    "plain": f"DTDC did not return {docket}. The final file has a clearly labelled row for it.",
                    "action": "Open the raw file to inspect the DTDC response.",
                }
            )
        if job.error:
            issues.append(
                {
                    "kind": "company_failed",
                    "severity": "error",
                    "company": job.name,
                    "title": f"{job.name} failed",
                    "plain": job.error,
                    "action": "Retry this company from the dashboard.",
                }
            )
        for warning in job.warnings:
            issues.append(
                {
                    "kind": "warning",
                    "severity": "warning",
                    "company": job.name,
                    "title": "Warning",
                    "plain": warning,
                }
            )

    history = _history(runs_root, run.run_id)
    trends = []
    for row in reversed(history[:12]):
        trends.append(
            {
                "run_id": row["run_id"],
                "dockets": row["dockets"],
                "minutes_per_company": round(
                    (row["duration_seconds"] / 60 / row["companies"]) if row.get("companies") else 0,
                    2,
                ),
            }
        )

    return {
        "run_id": run.run_id,
        "status": run.status,
        "paused": run.paused,
        "step": run.step,
        "step_name": run.step_name,
        "current_company": run.current_company,
        "current_company_index": run.current_company_index,
        "company_count": len(companies),
        "started_at": run.started_at,
        "ended_at": run.ended_at,
        "elapsed_seconds": round(elapsed, 1),
        "elapsed": format_duration(elapsed),
        "eta_seconds": round(eta_seconds, 1) if eta_seconds is not None else None,
        "eta": human_eta(eta_seconds) if eta_seconds is not None else "calculating",
        "kpis": {
            "companies": {
                "total": len(companies),
                "done": done,
                "failed": failed,
                "warning": warnings_count,
                "queued": queued,
            },
            "dockets": {
                "total": total_dockets,
                "duplicates_removed": duplicates,
                "rejected": rejected,
            },
            "found": {
                "count": found,
                "percent": round((found / total_dockets * 100) if total_dockets else 0, 1),
                "missing": missing,
            },
            "delivered": {
                "count": delivered,
                "percent": round((delivered / found * 100) if found else 0, 1),
            },
            "overdue_edd": {
                "count": overdue,
                "available": edd_parsed > 0,
                "edd_parsed": edd_parsed,
            },
            "time": {
                "elapsed": format_duration(elapsed),
                "elapsed_seconds": round(elapsed, 1),
                "avg_company_seconds": round(avg_company, 1) if avg_company else None,
                "avg_company": format_duration(avg_company) if avg_company else "—",
                "eta": human_eta(eta_seconds) if eta_seconds is not None else "calculating",
                "eta_seconds": round(eta_seconds, 1) if eta_seconds is not None else None,
            },
        },
        "companies": rows,
        "pipeline": agent_rows,
        "charts": {
            "milestones": {
                "labels": milestone_labels,
                "values": [milestone_counts[label] for label in milestone_labels],
                "total": sum(milestone_counts.values()),
            },
            "edd": _edd_chart(companies, config),
            "cities": {
                "labels": [c[0] for c in city_top],
                "values": [c[1] for c in city_top],
            },
            "timeline": _timeline(run),
        },
        "files": files,
        "issues": issues,
        "history": history,
        "trends": trends,
        "warnings": run.warnings,
        "errors": run.errors,
        "awaiting_human": run.awaiting_human,
        "mapping_request": run.mapping_request,
    }


def _empty_stats(runs_root: Path) -> Dict[str, Any]:
    history = _history(runs_root)
    return {
        "run_id": None,
        "status": "idle",
        "paused": False,
        "step": 0,
        "step_name": "Idle",
        "company_count": 0,
        "elapsed_seconds": 0,
        "elapsed": "0s",
        "eta_seconds": None,
        "eta": "—",
        "kpis": {
            "companies": {"total": 0, "done": 0, "failed": 0, "warning": 0, "queued": 0},
            "dockets": {"total": 0, "duplicates_removed": 0, "rejected": 0},
            "found": {"count": 0, "percent": 0, "missing": 0},
            "delivered": {"count": 0, "percent": 0},
            "overdue_edd": {"count": 0, "available": False, "edd_parsed": 0},
            "time": {"elapsed": "0s", "elapsed_seconds": 0, "avg_company": "—", "avg_company_seconds": None, "eta": "—", "eta_seconds": None},
        },
        "companies": [],
        "pipeline": [],
        "charts": {
            "milestones": {"labels": [], "values": [], "total": 0},
            "edd": {"labels": [], "values": [], "per_company": {}},
            "cities": {"labels": [], "values": []},
            "timeline": [],
        },
        "files": [],
        "issues": [],
        "history": history,
        "trends": [],
        "warnings": [],
        "errors": [],
        "awaiting_human": None,
        "mapping_request": None,
    }
