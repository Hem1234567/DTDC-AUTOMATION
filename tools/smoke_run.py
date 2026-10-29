"""Ad-hoc mock smoke run used during development (kept as a diagnostic helper)."""
from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import create_app
from office.config import load_config

PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"


async def main() -> None:
    config = load_config()
    config.update(
        {
            "use_mock_site": True,
            "mock_auto_login": True,
            "headless": True,
            "mapping_confirmed": True,
            "open_browser": False,
            "browser_profile_dir": "tmp/smoke_profile",
            "zip_outputs": True,
        }
    )
    config["ui"]["live_browser_preview"] = True
    config["timeouts_seconds"]["download"] = 40
    config["runtime_base_url"] = BASE
    app = create_app(config=config, runtime_base_url=BASE)
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning", access_log=False)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        await asyncio.sleep(0.1)
    manager = app.state.manager
    text = """ABC Traders
D1234567890,D1234567891,D1234567892
XYZ Exports
7000012345,7000012346
Northwind Logistics
D9876543210,D9876543211,D9876543212"""
    try:
        await manager.start(text)
        start = time.monotonic()
        while manager.active and time.monotonic() - start < 120:
            await asyncio.sleep(0.5)
        print("STATUS", manager.run.status if manager.run else "none")
        print("SUMMARY", manager.run.summary if manager.run else {})
        if manager.run:
            for job in manager.run.companies:
                print(job.name, job.status, job.output_name, job.error, job.inspection)
            print("OUTPUT", manager.run.output_dir)
    finally:
        await manager.shutdown()
        server.should_exit = True
        thread.join(timeout=5)


if __name__ == "__main__":
    asyncio.run(main())
