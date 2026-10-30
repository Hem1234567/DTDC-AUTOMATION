"""DTDC Office entry point.

Run:
    python app.py

The server binds to 127.0.0.1 only. All project state stays inside this folder.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

import uvicorn
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageDraw, ImageFont

from office import __version__
from office.config import (
    load_config,
    load_selectors,
    load_ui_state,
    save_config,
    save_selectors,
    save_ui_state,
    validate_settings,
)
from office.credentials import CredentialError, clear_credentials, credential_status, save_credentials
from office.errors import RunBusy, RunNotFound
from office.event_bus import EventBus
from office.manager import OfficeManager
from office.mock_site import router as mock_router
from office.models import AGENT_DEFS, REQUIRED_COLUMNS, STEP_RAIL, WORKFLOW_STEPS
from office.parser import parse_submission
from office.report import generate_report, generate_summary_xlsx, make_outputs_zip
from office.sheets import read_company_sheets
from office.stats import build_dashboard_stats
from office.utils import PROJECT_ROOT, TMP_ROOT, ensure_dir, read_json, safe_join

WEB_DIR = PROJECT_ROOT / "web"
MOCK_DIR = PROJECT_ROOT / "mock_site"
SESSIONS: Dict[str, str] = {}


def _placeholder_png(message: str = "Browser preview starts with a run") -> bytes:
    image = Image.new("RGB", (960, 540), (243, 241, 234))
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("segoeui.ttf", 28)
        small = ImageFont.truetype("segoeui.ttf", 17)
    except Exception:
        font = ImageFont.load_default()
        small = ImageFont.load_default()
    draw.rounded_rectangle((180, 210, 780, 330), radius=22, fill=(250, 249, 245), outline=(230, 227, 216), width=2)
    bbox = draw.textbbox((0, 0), message, font=font)
    draw.text(((960 - (bbox[2] - bbox[0])) / 2, 244), message, fill=(107, 106, 101), font=font)
    sub = "The live thumbnail appears when the browser opens."
    bbox2 = draw.textbbox((0, 0), sub, font=small)
    draw.text(((960 - (bbox2[2] - bbox2[0])) / 2, 292), sub, fill=(160, 155, 145), font=small)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def _token_from_request(request: Request) -> str:
    return (
        request.headers.get("X-Office-Token")
        or request.cookies.get("dtdc_office_token")
        or request.query_params.get("token")
        or ""
    )


def _check_token(request: Request, expected: str) -> None:
    supplied = _token_from_request(request)
    if not supplied or not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Missing or invalid office session token.")


class ApiAuth:
    def __init__(self, token: str):
        self.token = token

    async def __call__(self, request: Request) -> None:
        _check_token(request, self.token)


def create_app(
    config: Optional[Dict[str, Any]] = None,
    runs_root: Optional[Path] = None,
    runtime_base_url: Optional[str] = None,
) -> FastAPI:
    cfg = config or load_config()
    if runtime_base_url:
        cfg["runtime_base_url"] = runtime_base_url
    ensure_dir(TMP_ROOT)
    # Keep Python and child-process temporary files on the project drive.
    tempfile.tempdir = str(TMP_ROOT)
    os.environ.setdefault("TMP", str(TMP_ROOT))
    os.environ.setdefault("TEMP", str(TMP_ROOT))

    bus = EventBus()
    manager = OfficeManager(cfg, bus, runs_root or (PROJECT_ROOT / "runs"))
    token = secrets.token_urlsafe(32)
    auth = ApiAuth(token)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await manager.shutdown()

    app = FastAPI(title="DTDC Office", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.manager = manager
    app.state.bus = bus
    app.state.config = cfg
    app.state.token = token
    app.state.started_at = time.time()

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        is_mock = request.url.path.startswith("/mock")
        script_policy = "script-src 'self' 'unsafe-inline'" if is_mock else "script-src 'self'"
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
            f"{script_policy}; connect-src 'self' ws: wss:; font-src 'self'; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        return response

    @app.get("/", response_class=HTMLResponse)
    async def index():
        html_path = WEB_DIR / "index.html"
        html = html_path.read_text(encoding="utf-8")
        html = html.replace("__OFFICE_TOKEN__", token)
        response = HTMLResponse(html)
        response.set_cookie(
            "dtdc_office_token",
            token,
            httponly=True,
            samesite="strict",
            secure=False,
            path="/",
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/favicon.ico")
    async def favicon():
        return Response(status_code=204)

    @app.get("/api/health")
    async def health():
        return {
            "ok": True,
            "version": __version__,
            "status": manager.run.status if manager.run else "idle",
            "active": manager.active,
            "uptime_seconds": round(time.time() - app.state.started_at, 1),
        }

    @app.get("/api/current", dependencies=[Depends(auth)])
    async def current():
        return manager.public()

    @app.get("/api/bootstrap", dependencies=[Depends(auth)])
    async def bootstrap():
        return {
            "current": manager.public(),
            "settings": _public_settings(manager.config),
            "ui_state": load_ui_state(),
            "step_rail": STEP_RAIL,
            "workflow_steps": WORKFLOW_STEPS,
            "agents": AGENT_DEFS,
            "required_columns": REQUIRED_COLUMNS,
            "unfinished_runs": manager.unfinished_runs(),
        }

    @app.post("/api/parse", dependencies=[Depends(auth)])
    async def parse(request: Request):
        body = await request.json()
        text = str(body.get("text") or "")
        resolutions = body.get("resolutions") or {}
        preview = parse_submission(text, resolutions)
        return preview.to_dict()

    @app.post("/api/parse-xlsx", dependencies=[Depends(auth)])
    async def parse_xlsx(file: UploadFile = File(...)):
        filename = (file.filename or "").lower()
        if not filename.endswith((".xlsx", ".xlsm")):
            raise HTTPException(
                status_code=400,
                detail="Use an Excel workbook (.xlsx or .xlsm) with one sheet per company.",
            )
        data = await file.read()
        if not data:
            raise HTTPException(status_code=400, detail="That Excel file is empty.")
        if len(data) > 20 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="That Excel file is larger than 20 MB.")
        try:
            return read_company_sheets(data)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/run/start", dependencies=[Depends(auth)])
    async def start_run(request: Request):
        body = await request.json()
        try:
            result = await manager.start(
                text=str(body.get("text") or ""),
                companies=body.get("companies"),
                resolutions=body.get("resolutions") or {},
                resume_run_id=body.get("resume_run_id"),
            )
            return result
        except RunBusy as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except RunNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.post("/api/run/retry-company", dependencies=[Depends(auth)])
    async def retry_company(request: Request):
        body = await request.json()
        if manager.active:
            raise HTTPException(status_code=409, detail="Wait for the current run to finish before retrying a company.")
        run_id = str(body.get("run_id") or "")
        company_name = str(body.get("company") or "")
        data = manager._load_state(run_id) if run_id else None
        if not data:
            raise HTTPException(status_code=404, detail="Run not found.")
        company = next((c for c in data.get("companies") or [] if c.get("name") == company_name), None)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found in that run.")
        dockets = company.get("dockets") or []
        if not dockets:
            raise HTTPException(status_code=400, detail="That company has no dockets to retry.")
        text = company_name + "\n" + ",".join(dockets)
        try:
            return await manager.start(text=text)
        except (RunBusy, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/run/pause", dependencies=[Depends(auth)])
    async def pause():
        return await manager.pause()

    @app.post("/api/run/resume", dependencies=[Depends(auth)])
    async def resume():
        return await manager.resume()

    @app.post("/api/run/cancel", dependencies=[Depends(auth)])
    async def cancel():
        return await manager.cancel()

    @app.post("/api/human/continue", dependencies=[Depends(auth)])
    async def human_continue():
        manager.request_human_continue()
        return {"ok": True, "current": manager.public()}

    @app.post("/api/mapping/confirm", dependencies=[Depends(auth)])
    async def mapping_confirm(request: Request):
        body = await request.json()
        try:
            return await manager.confirm_mapping(body.get("mapping") or {})
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/api/runs", dependencies=[Depends(auth)])
    async def runs():
        stats = build_dashboard_stats(None, manager.config, manager.runs_root)
        return {
            "runs": stats["history"],
            "unfinished": manager.unfinished_runs(),
        }

    @app.get("/api/runs/{run_id}", dependencies=[Depends(auth)])
    async def run_detail(run_id: str):
        try:
            return manager.get_run(run_id)
        except RunNotFound:
            raise HTTPException(status_code=404, detail="Run not found.")

    @app.get("/api/runs/{run_id}/events", dependencies=[Depends(auth)])
    async def run_events(run_id: str):
        path = manager.runs_root / run_id / "events.jsonl"
        if not path.exists():
            raise HTTPException(status_code=404, detail="Run events not found.")
        return {"run_id": run_id, "events": manager.events_for(run_id)}

    @app.get("/api/runs/{run_id}/timeline", dependencies=[Depends(auth)])
    async def run_timeline(run_id: str):
        stats = _stats_for_run(manager, run_id)
        return {"run_id": run_id, "timeline": stats.get("charts", {}).get("timeline", [])}

    @app.get("/api/runs/{run_id}/screenshots", dependencies=[Depends(auth)])
    async def run_screenshots(run_id: str):
        directory = manager.runs_root / run_id / "screenshots"
        if not directory.exists():
            return {"run_id": run_id, "screenshots": []}
        items = []
        for path in sorted(directory.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True):
            items.append(
                {
                    "name": path.name,
                    "url": f"/api/screenshots/{run_id}/{path.name}",
                    "size": path.stat().st_size,
                    "error": "error" in path.name.lower() or "timeout" in path.name.lower(),
                }
            )
        return {"run_id": run_id, "screenshots": items}

    @app.get("/api/screenshots/{run_id}/{filename}", dependencies=[Depends(auth)])
    async def screenshot_file(run_id: str, filename: str):
        directory = manager.runs_root / run_id / "screenshots"
        try:
            path = safe_join(directory, filename)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid screenshot path.")
        if not path.exists() or path.suffix.lower() != ".png":
            raise HTTPException(status_code=404, detail="Screenshot not found.")
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=60"})

    @app.get("/api/files/{run_id}/{filename}", dependencies=[Depends(auth)])
    async def download_file(run_id: str, filename: str):
        output_dir = manager.runs_root / run_id / "output"
        candidates = list(output_dir.rglob(Path(filename).name)) if output_dir.exists() else []
        if not candidates:
            raise HTTPException(status_code=404, detail="File not found.")
        path = candidates[0]
        return FileResponse(
            path,
            filename=path.name,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/file-preview/{run_id}/{filename}", dependencies=[Depends(auth)])
    async def file_preview(run_id: str, filename: str):
        from openpyxl import load_workbook
        from office.utils import excel_value_to_text

        output_dir = manager.runs_root / run_id / "output"
        candidates = list(output_dir.rglob(Path(filename).name)) if output_dir.exists() else []
        if not candidates:
            raise HTTPException(status_code=404, detail="File not found.")
        path = candidates[0]
        try:
            wb = load_workbook(path, read_only=True, data_only=True)
            ws = wb.worksheets[0]
            preview_rows = []
            total_rows = 0
            for index, row in enumerate(ws.iter_rows(values_only=True)):
                if index == 0:
                    preview_rows.append([excel_value_to_text(value) for value in row][:30])
                    continue
                total_rows += 1
                if len(preview_rows) <= 20:
                    preview_rows.append([excel_value_to_text(value) for value in row][:30])
            wb.close()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not read the workbook: {exc}")
        if not preview_rows:
            return {"headers": [], "rows": [], "total_rows": 0, "filename": path.name}
        headers = preview_rows[0]
        rows = preview_rows[1:21]
        return {
            "headers": headers,
            "rows": rows,
            "total_rows": total_rows,
            "filename": path.name,
        }

    @app.post("/api/open-folder", dependencies=[Depends(auth)])
    async def open_folder(request: Request):
        body = await request.json()
        run_id = str(body.get("run_id") or "")
        run_dir = manager.runs_root / run_id
        if not run_dir.exists():
            raise HTTPException(status_code=404, detail="Run folder not found.")
        requested = body.get("path")
        target = Path(str(requested)) if requested else run_dir / "output"
        try:
            resolved = target.resolve()
            root = run_dir.resolve()
            if resolved != root and root not in resolved.parents:
                raise HTTPException(status_code=400, detail="Only folders inside this run can be opened.")
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid folder path.")
        if not resolved.exists():
            raise HTTPException(status_code=404, detail="Folder not found.")
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(resolved))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(resolved)])
            else:
                subprocess.Popen(["xdg-open", str(resolved)])
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Could not open the folder: {exc}")
        return {"ok": True, "path": str(resolved)}

    @app.get("/api/credentials", dependencies=[Depends(auth)])
    async def get_credentials():
        return credential_status()

    @app.put("/api/credentials", dependencies=[Depends(auth)])
    async def put_credentials(request: Request):
        body = await request.json()
        try:
            saved = save_credentials(
                str(body.get("username") or ""),
                str(body.get("password") or ""),
                bool(body.get("auto_login", True)),
            )
        except CredentialError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return saved.public()

    @app.delete("/api/credentials", dependencies=[Depends(auth)])
    async def delete_credentials():
        clear_credentials()
        return credential_status()

    @app.get("/api/settings", dependencies=[Depends(auth)])
    async def get_settings():
        return _public_settings(manager.config)

    @app.put("/api/settings", dependencies=[Depends(auth)])
    async def put_settings(request: Request):
        body = await request.json()
        errors = validate_settings(body)
        if errors:
            raise HTTPException(status_code=400, detail="; ".join(errors))
        allowed = {
            "server_host", "server_port", "open_browser", "headless", "browser_profile_dir",
            "portal_url", "use_mock_site", "timeouts_seconds", "retries", "chunk_size",
            "missing_row_policy", "order_like_input", "output_folder", "zip_outputs",
            "date_format", "ui", "column_aliases", "milestone_groups", "source_mapping",
            "mapping_confirmed", "mock_auto_login", "mock_step_delay_ms", "mock_force_modal",
        }
        update = {k: v for k, v in body.items() if k in allowed}
        saved = save_config({**manager.config, **update})
        manager.config.clear()
        manager.config.update(saved)
        return _public_settings(manager.config)

    @app.get("/api/selectors", dependencies=[Depends(auth)])
    async def get_selectors():
        return load_selectors()

    @app.put("/api/selectors", dependencies=[Depends(auth)])
    async def put_selectors(request: Request):
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Selectors must be an object.")
        save_selectors(body)
        return load_selectors()

    @app.post("/api/selectors/relearn", dependencies=[Depends(auth)])
    async def relearn_selectors():
        data = load_selectors()
        data["learned"] = {}
        save_selectors(data)
        return {"ok": True, "message": "Learned selectors were cleared. The next run will rediscover them."}

    @app.post("/api/selectors/learn", dependencies=[Depends(auth)])
    async def learn_one(request: Request):
        body = await request.json()
        step = str(body.get("step") or "").strip()
        selector = str(body.get("selector") or "").strip()
        kind = str(body.get("kind") or "css")
        if not step or not selector or kind not in ("css", "text"):
            raise HTTPException(status_code=400, detail="step, selector and a valid kind are required.")
        data = load_selectors()
        data.setdefault("learned", {})[step] = {
            "selector": selector,
            "kind": kind,
            "learned_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        save_selectors(data)
        return {"ok": True, "learned": data["learned"][step]}

    @app.get("/api/stats/{run_id}", dependencies=[Depends(auth)])
    async def stats(run_id: str):
        if run_id in ("current", "latest") and manager.run:
            return build_dashboard_stats(manager.run, manager.config, manager.runs_root)
        return _stats_for_run(manager, run_id)

    @app.get("/api/export/{run_id}/report", dependencies=[Depends(auth)])
    async def export_report(run_id: str):
        path = _ensure_report(manager, run_id)
        return FileResponse(path, filename="run_report.md", media_type="text/markdown; charset=utf-8")

    @app.get("/api/export/{run_id}/summary", dependencies=[Depends(auth)])
    async def export_summary(run_id: str):
        path = _ensure_summary(manager, run_id)
        return FileResponse(
            path,
            filename="summary.xlsx",
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    @app.get("/api/export/{run_id}/zip", dependencies=[Depends(auth)])
    async def export_zip(run_id: str):
        path = _ensure_zip(manager, run_id)
        if not path:
            raise HTTPException(status_code=404, detail="No output files are available for this run.")
        return FileResponse(path, filename=path.name, media_type="application/zip")

    @app.get("/api/preview/latest", dependencies=[Depends(auth)])
    async def preview_latest(run_id: Optional[str] = None):
        current_id = manager.run.run_id if manager.run else None
        if run_id and run_id != current_id:
            return Response(
                content=_placeholder_png("Preview is not stored for past runs"),
                media_type="image/png",
                headers={"Cache-Control": "no-store"},
            )
        previewer = manager.previewer
        if previewer and previewer.latest_png:
            return Response(
                content=previewer.latest_png,
                media_type="image/png",
                headers={"Cache-Control": "no-store"},
            )
        return Response(content=_placeholder_png(), media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.get("/api/ui-state", dependencies=[Depends(auth)])
    async def get_ui_state():
        return load_ui_state()

    @app.put("/api/ui-state", dependencies=[Depends(auth)])
    async def put_ui_state(request: Request):
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="UI state must be an object.")
        return save_ui_state(body)

    @app.websocket("/ws")
    async def websocket(websocket: WebSocket):
        supplied = websocket.cookies.get("dtdc_office_token") or websocket.query_params.get("token") or ""
        if not supplied or not secrets.compare_digest(supplied, token):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        queue = bus.subscribe()
        try:
            await websocket.send_json(
                {
                    "type": "snapshot",
                    "data": manager.public(),
                    "events": bus.recent(120),
                    "step_rail": STEP_RAIL,
                }
            )
            while True:
                event = await queue.get()
                await websocket.send_json(event)
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            bus.unsubscribe(queue)

    app.include_router(mock_router)
    if WEB_DIR.exists():
        app.mount("/web", StaticFiles(directory=str(WEB_DIR)), name="web")
    if MOCK_DIR.exists():
        app.mount("/mock", StaticFiles(directory=str(MOCK_DIR), html=True), name="mock")

    return app


def _public_settings(config: Dict[str, Any]) -> Dict[str, Any]:
    data = json.loads(json.dumps(config))
    for secret_key in ("mock_adfs_password", "mock_adfs_email"):
        data.pop(secret_key, None)
    data.pop("runtime_base_url", None)
    return data


def _stats_for_run(manager: OfficeManager, run_id: str) -> Dict[str, Any]:
    if manager.run and manager.run.run_id == run_id:
        return build_dashboard_stats(manager.run, manager.config, manager.runs_root)
    data = manager._load_state(run_id)  # same authenticated local state
    if not data:
        raise HTTPException(status_code=404, detail="Run not found.")
    run = manager._run_from_state(data)
    return build_dashboard_stats(run, manager.config, manager.runs_root)


def _ensure_report(manager: OfficeManager, run_id: str) -> Path:
    path = manager.runs_root / run_id / "run_report.md"
    if path.exists():
        return path
    stats = _stats_for_run(manager, run_id)
    data = manager._load_state(run_id)
    if not data:
        raise HTTPException(status_code=404, detail="Run not found.")
    run = manager.run if (manager.run and manager.run.run_id == run_id) else manager._run_from_state(data)
    generate_report(run, stats, manager.runs_root / run_id)
    return path


def _ensure_summary(manager: OfficeManager, run_id: str) -> Path:
    path = manager.runs_root / run_id / "summary.xlsx"
    if path.exists():
        return path
    stats = _stats_for_run(manager, run_id)
    data = manager._load_state(run_id)
    if not data:
        raise HTTPException(status_code=404, detail="Run not found.")
    run = manager.run if (manager.run and manager.run.run_id == run_id) else manager._run_from_state(data)
    generate_summary_xlsx(run, stats, path)
    return path


def _ensure_zip(manager: OfficeManager, run_id: str) -> Optional[Path]:
    run_dir = manager.runs_root / run_id
    existing = list(run_dir.glob("DTDC_Office_*.zip"))
    if existing:
        return existing[0]
    data = manager._load_state(run_id)
    if not data:
        raise HTTPException(status_code=404, detail="Run not found.")
    run = manager.run if (manager.run and manager.run.run_id == run_id) else manager._run_from_state(data)
    return make_outputs_zip(run, run_dir)


def choose_port(config: Dict[str, Any]) -> int:
    configured = config.get("server_port", "auto")
    if configured not in (None, "", "auto"):
        return int(configured)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def main() -> None:
    config = load_config()
    port = choose_port(config)
    base_url = f"http://127.0.0.1:{port}"
    config["runtime_base_url"] = base_url
    app = create_app(config=config, runtime_base_url=base_url)
    if config.get("open_browser", True):
        def open_later():
            time.sleep(1.2)
            webbrowser.open(base_url + "/")
        threading.Thread(target=open_later, daemon=True).start()
    print(f"DTDC Office {__version__} is running at {base_url}/")
    print("All files, runs and browser profiles stay inside this project folder.")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info", access_log=False)


if __name__ == "__main__":
    main()
