"""Typed data models shared by the server, agents and the UI."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().isoformat(timespec="milliseconds")


REQUIRED_COLUMNS: List[str] = [
    "S.No",
    "CnNo",
    "Last Milestone",
    "Destination City",
    "Destination Pincode",
    "Booking Date",
    "Weight",
    "NEW WEIGHT",
    "AMOUNT",
    "No. of Pieces",
    "EDD Date",
]

BLANK_COLUMNS = {"NEW WEIGHT", "AMOUNT"}

WORKFLOW_STEPS: Dict[int, str] = {
    1: "Parse",
    2: "Create run",
    3: "Build sheets",
    4: "Open workspace",
    5: "Login",
    6: "Navigate",
    7: "Select format",
    8: "Upload",
    9: "Track",
    10: "Download",
    11: "Format",
    12: "Inspect",
    13: "Deliver",
    14: "Next company",
    15: "Summary",
    16: "Results",
}

STEP_RAIL: List[Dict[str, Any]] = [
    {"key": "parse", "label": "Parse", "steps": [1], "owner": "intake_clerk"},
    {"key": "sheets", "label": "Build sheets", "steps": [2, 3], "owner": "sheet_builder"},
    {"key": "login", "label": "Login", "steps": [4, 5], "owner": "gatekeeper"},
    {"key": "navigate", "label": "Navigate", "steps": [6], "owner": "desk_assistant"},
    {"key": "upload", "label": "Upload", "steps": [7, 8], "owner": "tracker"},
    {"key": "track", "label": "Track", "steps": [9], "owner": "tracker"},
    {"key": "download", "label": "Download", "steps": [10], "owner": "courier"},
    {"key": "format", "label": "Format", "steps": [11], "owner": "formatter"},
    {"key": "inspect", "label": "Inspect", "steps": [12], "owner": "inspector"},
    {"key": "deliver", "label": "Deliver", "steps": [13, 14, 15, 16], "owner": "dispatcher"},
]

AGENT_DEFS: List[Dict[str, str]] = [
    {
        "id": "manager",
        "name": "Office Manager",
        "role": "Orchestrator",
        "room": "manager_cabin",
        "room_label": "Manager's Cabin",
    },
    {
        "id": "intake_clerk",
        "name": "Intake Clerk",
        "role": "Parses consignments",
        "room": "reception",
        "room_label": "Reception",
    },
    {
        "id": "sheet_builder",
        "name": "Sheet Builder",
        "role": "Builds input sheets",
        "room": "records_desk",
        "room_label": "Records Desk",
    },
    {
        "id": "gatekeeper",
        "name": "Gatekeeper",
        "role": "Login and access",
        "room": "portal_gate",
        "room_label": "Portal Gate",
    },
    {
        "id": "desk_assistant",
        "name": "Desk Assistant",
        "role": "Finds Bulk Tracking",
        "room": "front_office",
        "room_label": "Front Office",
    },
    {
        "id": "tracker",
        "name": "Tracker",
        "role": "Uploads and tracks",
        "room": "tracking_room",
        "room_label": "Tracking Room",
    },
    {
        "id": "courier",
        "name": "Courier",
        "role": "Captures downloads",
        "room": "download_bay",
        "room_label": "Download Bay",
    },
    {
        "id": "formatter",
        "name": "Formatter",
        "role": "Builds the final workbook",
        "room": "finishing_studio",
        "room_label": "Finishing Studio",
    },
    {
        "id": "inspector",
        "name": "Inspector",
        "role": "Quality control",
        "room": "qa_desk",
        "room_label": "QA Desk",
    },
    {
        "id": "dispatcher",
        "name": "Dispatcher",
        "role": "Delivers results",
        "room": "outbox",
        "room_label": "Outbox",
    },
    {
        "id": "watchdog",
        "name": "Watchdog",
        "role": "Watches for problems",
        "room": "security_room",
        "room_label": "Security Room",
    },
]

AGENT_BY_ID: Dict[str, Dict[str, str]] = {a["id"]: a for a in AGENT_DEFS}


@dataclass
class RejectedToken:
    token: str
    reason: str
    company: str
    line: int

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class CompanyJob:
    id: str
    name: str
    original_name: str
    dockets: List[str]
    duplicates_removed: int = 0
    rejected_tokens: List[RejectedToken] = field(default_factory=list)
    source_lines: List[int] = field(default_factory=list)
    ambiguous: bool = False
    warnings: List[str] = field(default_factory=list)
    status: str = "queued"
    progress: float = 0.0
    current_step: Optional[int] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    input_path: Optional[str] = None
    raw_path: Optional[str] = None
    output_path: Optional[str] = None
    output_name: Optional[str] = None
    found_count: int = 0
    missing_dockets: List[str] = field(default_factory=list)
    row_count: int = 0
    inspection: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    error_details: Optional[str] = None
    timings: Dict[str, float] = field(default_factory=dict)
    screenshots: List[str] = field(default_factory=list)
    milestones: Dict[str, int] = field(default_factory=dict)
    cities: Dict[str, int] = field(default_factory=dict)
    edd_dates: List[str] = field(default_factory=list)
    order_index: int = 0

    @property
    def docket_count(self) -> int:
        return len(self.dockets)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["docket_count"] = self.docket_count
        d["rejected_tokens"] = [r.to_dict() for r in self.rejected_tokens]
        return d


@dataclass
class AgentState:
    id: str
    name: str
    role: str
    room: str
    room_label: str
    state: str = "idle"
    task: str = "Waiting for a run"
    detail: str = ""
    progress: Optional[float] = None
    last_event_at: Optional[str] = None
    tasks_completed: int = 0
    total_task_seconds: float = 0.0
    active_since: Optional[str] = None
    last_message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_def(cls, definition: Dict[str, str]) -> "AgentState":
        return cls(
            id=definition["id"],
            name=definition["name"],
            role=definition["role"],
            room=definition["room"],
            room_label=definition["room_label"],
        )


@dataclass
class Event:
    type: str
    run_id: str = ""
    agent: Optional[str] = None
    company: Optional[str] = None
    state: Optional[str] = None
    task: Optional[str] = None
    detail: Optional[str] = None
    progress: Optional[float] = None
    from_agent: Optional[str] = None
    to_agent: Optional[str] = None
    payload: Dict[str, Any] = field(default_factory=dict)
    step: Optional[int] = None
    step_name: Optional[str] = None
    company_index: Optional[int] = None
    company_total: Optional[int] = None
    plain_english: Optional[str] = None
    ts: str = field(default_factory=iso_now)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RunState:
    run_id: str
    status: str = "idle"
    created_at: str = field(default_factory=iso_now)
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    step: int = 0
    step_name: str = "Idle"
    current_company: Optional[str] = None
    current_company_index: int = 0
    companies: List[CompanyJob] = field(default_factory=list)
    agents: Dict[str, AgentState] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    summary: Dict[str, Any] = field(default_factory=dict)
    source_text: str = ""
    paused: bool = False
    awaiting_human: Optional[Dict[str, Any]] = None
    mapping_request: Optional[Dict[str, Any]] = None
    outputs_zip: Optional[str] = None
    output_dir: Optional[str] = None
    input_dir: Optional[str] = None
    raw_dir: Optional[str] = None
    screenshot_dir: Optional[str] = None
    events_file: Optional[str] = None
    preview: Dict[str, Any] = field(default_factory=dict)
    last_retry: Dict[str, Any] = field(default_factory=dict)
    timeline: List[Dict[str, Any]] = field(default_factory=list)
    demo_min_state_ms: int = 0

    def __post_init__(self) -> None:
        if not self.agents:
            self.agents = {a["id"]: AgentState.from_def(a) for a in AGENT_DEFS}

    @property
    def company_count(self) -> int:
        return len(self.companies)

    @property
    def docket_count(self) -> int:
        return sum(len(c.dockets) for c in self.companies)

    def elapsed_seconds(self) -> float:
        if not self.started_at:
            return 0.0
        start = datetime.fromisoformat(self.started_at)
        end = datetime.fromisoformat(self.ended_at) if self.ended_at else utc_now()
        return max(0.0, (end - start).total_seconds())

    def public(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "step": self.step,
            "step_name": self.step_name,
            "step_total": 16,
            "current_company": self.current_company,
            "current_company_index": self.current_company_index,
            "company_count": self.company_count,
            "docket_count": self.docket_count,
            "companies": [c.to_dict() for c in self.companies],
            "agents": {k: v.to_dict() for k, v in self.agents.items()},
            "warnings": self.warnings,
            "errors": self.errors,
            "summary": self.summary,
            "paused": self.paused,
            "awaiting_human": self.awaiting_human,
            "mapping_request": self.mapping_request,
            "elapsed_seconds": round(self.elapsed_seconds(), 1),
            "outputs_zip": self.outputs_zip,
            "output_dir": self.output_dir,
            "preview": self.preview,
            "timeline": self.timeline,
            "has_unfinished": self.status
            not in {"completed", "completed_with_warnings", "failed", "cancelled", "idle"},
        }


@dataclass
class InspectionReport:
    passed: bool
    issues: List[Dict[str, Any]] = field(default_factory=list)
    checks: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class FormatterResult:
    output_path: str
    output_name: str
    row_count: int
    found_count: int
    missing_dockets: List[str]
    milestones: Dict[str, int]
    cities: Dict[str, int]
    edd_dates: List[str]
    warnings: List[str] = field(default_factory=list)
    mapping: Dict[str, str] = field(default_factory=dict)
    source_headers: List[str] = field(default_factory=list)
