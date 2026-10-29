"""Capture the six README screenshots from a real mock browser run.

All artifacts stay inside the project folder.
"""
from __future__ import annotations

import shutil
import socket
import sys
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import create_app
from office.config import load_config

OUT = ROOT / "web" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
PROFILE = ROOT / "tmp" / "readme_profile"
RUNS = ROOT / "tmp" / "readme_runs"
for path in (PROFILE, RUNS):
    if path.exists():
        shutil.rmtree(path)

SAMPLE = """ABC Traders
D1234567890,D1234567891,D1234567892
XYZ Exports
7000012345,7000012346,7000012347
Northwind Logistics
D9876543210,D9876543211,D9876543212
Blue Horizon Shipping
D5555555550,D5555555551,D5555555552
Meridian Supplies
7000099001,7000099002,7000099003"""


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for(page, expression: str, timeout_s: int = 180, interval: float = 0.4):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            if page.evaluate(expression):
                return True
        except Exception:
            pass
        time.sleep(interval)
    return False


def main() -> None:
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    config = load_config()
    config.update(
        {
            "use_mock_site": True,
            "mock_auto_login": True,
            "headless": True,
            "mapping_confirmed": True,
            "open_browser": False,
            "browser_profile_dir": str(PROFILE),
            "runtime_base_url": base,
            "zip_outputs": True,
        }
    )
    config["ui"].update(
        {
            "show_onboarding_tour": False,
            "live_browser_preview": True,
            "activity_collapsed": False,
            "theme": "light",
            "default_view": "office",
        }
    )
    config["timeouts_seconds"]["download"] = 45
    app = create_app(config=config, runs_root=RUNS, runtime_base_url=base)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(120):
        if server.started:
            break
        time.sleep(0.1)
    if not server.started:
        raise SystemExit("server did not start")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1680, "height": 1050}, device_scale_factor=1)
            page.goto(base + "/", wait_until="networkidle")
            page.wait_for_timeout(800)
            if page.locator("[data-tour-skip]").count():
                page.locator("[data-tour-skip]").click()
            page.fill("#consignment-input", SAMPLE)
            page.click("#parse-button")
            page.wait_for_timeout(800)
            if page.locator("#preview-list .preview-card").count() != 5:
                raise SystemExit("preview did not show five companies")
            page.click("#start-office-btn")
            page.wait_for_timeout(1200)
            page.evaluate("window.officeApp.switcher.setView('office', {persist:false, transition:false})")
            page.evaluate("window.officeApp.state.activityCollapsed = false")
            page.evaluate("window.officeApp.state.splitWidth = 50")
            page.evaluate("document.querySelector('#activity-panel')?.classList.remove('is-collapsed')")
            page.evaluate("document.querySelector('#activity-panel').hidden = false")
            ready = wait_for(
                page,
                "window.officeApp.state.run && window.officeApp.state.run.companies.filter(c => c.status === 'done' || c.status === 'done_with_warnings').length >= 2",
                timeout_s=180,
            )
            if not ready:
                raise SystemExit("run did not reach two completed companies in time")
            page.wait_for_timeout(800)

            def capture(name: str):
                page.evaluate("document.querySelector('#toast-region').innerHTML = ''")
                page.wait_for_timeout(550)
                page.screenshot(path=str(OUT / name), full_page=False)
                print("captured", OUT / name)

            for theme in ("light", "dark"):
                page.evaluate("window.officeApp.switcher.setView('office', {persist:false, transition:false})")
                page.evaluate(f"window.officeApp.applyTheme('{theme}', false)")
                page.wait_for_timeout(450)
                capture(f"office-{theme}.png")
                page.evaluate("window.officeApp.switcher.setView('dashboard', {persist:false, transition:false})")
                page.wait_for_timeout(700)
                capture(f"dashboard-{theme}.png")
                page.evaluate("window.officeApp.switcher.setView('split', {persist:false, transition:false})")
                page.wait_for_timeout(700)
                capture(f"split-{theme}.png")

            # A bonus results capture once the office has finished.
            page.evaluate("window.officeApp.switcher.setView('office', {persist:false, transition:false})")
            page.evaluate("window.officeApp.applyTheme('light', false)")
            try:
                wait_for(
                    page,
                    "window.officeApp.state.run && ['completed','completed_with_warnings'].includes(window.officeApp.state.run.status)",
                    timeout_s=120,
                )
                if page.locator("[data-view-results]").count():
                    page.locator("[data-view-results]").click()
                    page.wait_for_timeout(800)
                    page.screenshot(path=str(OUT / "results-light.png"), full_page=False)
                    print("captured", OUT / "results-light.png")
            except Exception as exc:
                print("results capture skipped", exc)
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


if __name__ == "__main__":
    main()
