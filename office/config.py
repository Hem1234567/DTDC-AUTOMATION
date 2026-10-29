"""Configuration and learned-selector persistence."""
from __future__ import annotations

import copy
import json
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from .utils import PROJECT_ROOT, atomic_write_json, read_json

CONFIG_PATH = PROJECT_ROOT / "config.yaml"
SELECTORS_PATH = PROJECT_ROOT / "selectors.json"
UI_STATE_PATH = PROJECT_ROOT / "ui_state.json"

_CONFIG_LOCK = threading.RLock()

DEFAULT_CONFIG: Dict[str, Any] = {
    "server_host": "127.0.0.1",
    "server_port": "auto",
    "open_browser": True,
    "headless": False,
    "browser_profile_dir": "browser_profile",
    "portal_url": "https://workspace.dtdc.com",
    "use_mock_site": False,
    "timeouts_seconds": {
        "action": 20,
        "navigation": 60,
        "download": 300,
        "manual_login": 600,
    },
    "retries": {"per_step": 2, "per_company": 1, "backoff_seconds": [2, 5]},
    "chunk_size": 100,
    "missing_row_policy": "append_row",
    "order_like_input": False,
    "output_folder": "",
    "zip_outputs": True,
    "date_format": "",
    "source_mapping": {},
    "mapping_confirmed": False,
    "ui": {
        "theme": "system",
        "reduced_motion": "system",
        "sound": False,
        "office_speed": 1.0,
        "default_view": "office",
        "remember_last_view": True,
        "show_onboarding_tour": True,
        "explain_mode": False,
        "spotlight_active_room": True,
        "live_browser_preview": True,
        "browser_preview_interval_ms": 2000,
        "demo_mode": False,
        "demo_state_min_ms": 600,
        "follow_action": True,
    },
    "column_aliases": {},
    "milestone_groups": {},
    "mock_auto_login": False,
    "mock_adfs_email": "demo@example.test",
    "mock_step_delay_ms": 250,
}


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_config(path: Path = CONFIG_PATH) -> Dict[str, Any]:
    with _CONFIG_LOCK:
        raw: Dict[str, Any] = {}
        try:
            with open(path, "r", encoding="utf-8") as handle:
                raw = yaml.safe_load(handle) or {}
        except OSError:
            raw = {}
        return deep_merge(DEFAULT_CONFIG, raw if isinstance(raw, dict) else {})


def save_config(config: Dict[str, Any], path: Path = CONFIG_PATH) -> Dict[str, Any]:
    with _CONFIG_LOCK:
        merged = deep_merge(DEFAULT_CONFIG, config or {})
        tmp = path.with_suffix(path.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8") as handle:
            yaml.safe_dump(merged, handle, allow_unicode=True, sort_keys=False)
        tmp.replace(path)
        return merged


def load_selectors(path: Path = SELECTORS_PATH) -> Dict[str, Any]:
    data = read_json(path, None)
    if not isinstance(data, dict):
        return {"version": 1, "learned": {}, "steps": {}}
    data.setdefault("version", 1)
    data.setdefault("learned", {})
    data.setdefault("steps", {})
    return data


def save_selectors(data: Dict[str, Any], path: Path = SELECTORS_PATH) -> None:
    atomic_write_json(path, data)


def learn_selector(step: str, selector: str, kind: str = "css", role: str | None = None) -> None:
    data = load_selectors()
    entry = {
        "selector": selector,
        "kind": kind,
        "learned_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    if role:
        entry["role"] = role
    data.setdefault("learned", {})[step] = entry
    save_selectors(data)


def load_ui_state() -> Dict[str, Any]:
    data = read_json(UI_STATE_PATH, {})
    return data if isinstance(data, dict) else {}


def save_ui_state(state: Dict[str, Any]) -> Dict[str, Any]:
    existing = load_ui_state()
    merged = deep_merge(existing, state or {})
    atomic_write_json(UI_STATE_PATH, merged)
    return merged


def validate_settings(payload: Dict[str, Any]) -> List[str]:
    """Validate only the fields exposed by the settings screen."""
    errors: List[str] = []
    if not isinstance(payload, dict):
        return ["Settings must be an object"]
    port = payload.get("server_port", "auto")
    if port != "auto":
        try:
            port_int = int(port)
            if not (1024 <= port_int <= 65535):
                errors.append("Server port must be 'auto' or between 1024 and 65535.")
        except (TypeError, ValueError):
            errors.append("Server port must be 'auto' or a number.")
    for key in ("headless", "open_browser", "use_mock_site", "order_like_input", "zip_outputs"):
        if key in payload and not isinstance(payload[key], bool):
            errors.append(f"{key} must be true or false.")
    if payload.get("missing_row_policy") not in (None, "append_row", "skip"):
        errors.append("missing_row_policy must be append_row or skip.")
    timeouts = payload.get("timeouts_seconds")
    if isinstance(timeouts, dict):
        for key, value in timeouts.items():
            try:
                if float(value) <= 0:
                    errors.append(f"Timeout {key} must be greater than zero.")
            except (TypeError, ValueError):
                errors.append(f"Timeout {key} must be a number.")
    retries = payload.get("retries")
    if isinstance(retries, dict):
        for key in ("per_step", "per_company"):
            if key in retries:
                try:
                    if int(retries[key]) < 0:
                        errors.append(f"Retries {key} cannot be negative.")
                except (TypeError, ValueError):
                    errors.append(f"Retries {key} must be a number.")
    ui = payload.get("ui")
    if isinstance(ui, dict):
        if "office_speed" in ui:
            try:
                if float(ui["office_speed"]) not in (0.5, 1.0, 2.0):
                    errors.append("Office speed must be 0.5, 1 or 2.")
            except (TypeError, ValueError):
                errors.append("Office speed must be a number.")
        if ui.get("default_view") not in (None, "office", "dashboard", "split"):
            errors.append("Default view must be office, dashboard or split.")
        if ui.get("theme") not in (None, "system", "light", "dark"):
            errors.append("Theme must be system, light or dark.")
        if ui.get("reduced_motion") not in (None, "system", "reduce", "no-preference"):
            errors.append("Reduced motion must be system, reduce or no-preference.")
    return errors
