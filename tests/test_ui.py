from __future__ import annotations

import asyncio
import io
import socket
import threading
import time

import pytest
import uvicorn
from openpyxl import Workbook
from playwright.sync_api import sync_playwright

from app import create_app
from office.config import load_config

pytestmark = [pytest.mark.integration, pytest.mark.ui]

SAMPLE = """ABC Traders
D1234567890,D1234567891,D1234567892
XYZ Exports
7000012345,7000012346
Northwind Logistics
D9876543210,D9876543211,D9876543212"""


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_expression(page, expression: str, timeout_ms: int = 30000) -> None:
    """Poll with page.evaluate; CSP deliberately disallows eval-based helpers."""
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        if page.evaluate(expression):
            return
        time.sleep(0.2)
    raise AssertionError(f"Timed out waiting for: {expression}")


def test_office_dashboard_split_and_results(tmp_path):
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
            "browser_profile_dir": str(tmp_path / "ui_browser_profile"),
            "runtime_base_url": base,
        }
    )
    config["ui"]["show_onboarding_tour"] = False
    config["ui"]["live_browser_preview"] = True
    config["timeouts_seconds"]["download"] = 45
    app = create_app(config=config, runs_root=tmp_path / "ui_runs", runtime_base_url=base)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    assert server.started
    manager = app.state.manager
    errors = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1680, "height": 1050})
            page.on("console", lambda msg: errors.append(f"CONSOLE {msg.type}: {msg.text}") if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(f"PAGEERROR: {exc}"))
            page.goto(base + "/", wait_until="networkidle")
            page.wait_for_timeout(900)
            if page.locator("[data-tour-skip]").count():
                page.locator("[data-tour-skip]").click()
            assert page.locator(".screen:not([hidden])").get_attribute("id") == "screen-home"

            # Multi-sheet Excel: one sheet per company, empty sheets skipped.
            wb = Workbook()
            first = wb.active
            first.title = "Axiogen"
            first.append(["Docket Number"])
            first.append(["C5001149110"])
            first.append(["D1017241230"])
            second = wb.create_sheet("Nuventyra")
            second.append(["V3501965655"])
            second.append(["V3502093027"])
            wb.create_sheet("Empty Sheet")
            stream = io.BytesIO()
            wb.save(stream)
            wb.close()
            page.set_input_files(
                "#file-input",
                files=[{
                    "name": "companies.xlsx",
                    "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "buffer": stream.getvalue(),
                }],
            )
            page.wait_for_timeout(2200)
            assert page.locator(".screen:not([hidden])").get_attribute("id") == "screen-preview"
            assert page.locator("#preview-list .preview-card").count() == 2
            page.locator("#preview-back").first.click()
            page.wait_for_timeout(500)
            assert page.locator(".screen:not([hidden])").get_attribute("id") == "screen-home"

            page.fill("#consignment-input", SAMPLE)
            page.click("#parse-button")
            page.wait_for_timeout(700)
            assert page.locator("#preview-list .preview-card").count() == 3
            assert not page.locator("#start-office-btn").is_disabled()
            page.click("#start-office-btn")
            page.wait_for_timeout(3000)
            assert page.locator(".screen:not([hidden])").get_attribute("id") == "screen-run"
            run_id = page.evaluate("window.officeApp.state.run.run_id")
            assert run_id

            wait_for_expression(page, "window.officeApp.state.events.length >= 2", 30000)
            before_events = page.evaluate("window.officeApp.state.events.length")
            assert page.locator("#now-banner .banner-message").inner_text().strip()
            assert page.locator("#step-rail .rail-node").count() == 10
            assert page.locator("#company-queue .company-chip").count() == 3

            page.keyboard.press("2")
            page.wait_for_timeout(900)
            assert page.locator("#view-dashboard").evaluate("el => el.classList.contains('is-active')")
            assert page.locator("#dash-kpis .kpi-card").count() == 6
            assert page.locator("#dash-companies table").count() == 1
            assert page.locator("#chart-milestones").count() == 1
            assert page.evaluate("window.officeApp.state.run.run_id") == run_id
            assert page.evaluate("window.officeApp.state.events.length") >= before_events

            page.keyboard.press("3")
            page.wait_for_timeout(800)
            assert page.locator("#view-split").evaluate("el => el.classList.contains('is-active')")
            assert page.locator("#split-dashboard-root .compact-dash").count() == 1
            divider = page.locator("#split-divider")
            box = divider.bounding_box()
            assert box
            page.mouse.move(box["x"] + 2, box["y"] + 120)
            page.mouse.down()
            page.mouse.move(box["x"] + 90, box["y"] + 120)
            page.mouse.up()
            page.wait_for_timeout(300)
            assert page.locator("#split-left").evaluate("el => el.style.flexBasis") != ""
            page.keyboard.press("1")
            page.wait_for_timeout(700)
            assert page.locator("#view-office").evaluate("el => el.classList.contains('is-active')")
            assert page.locator("#office-host-office canvas").count() == 1
            assert page.evaluate("window.officeApp.state.run.run_id") == run_id

            # Theme and reduced motion apply immediately.
            page.evaluate("window.officeApp.applyTheme('dark', true)")
            page.wait_for_timeout(250)
            assert page.evaluate("document.documentElement.dataset.theme") == "dark"
            page.screenshot(path=str(tmp_path / "ui_office_dark.png"), full_page=False)
            page.evaluate("window.officeApp.applyMotion('reduce', true)")
            assert page.evaluate("document.documentElement.dataset.motion") == "reduce"
            page.evaluate("window.officeApp.applyTheme('light', true)")
            page.evaluate("window.officeApp.applyMotion('system', true)")

            try:
                wait_for_expression(
                    page,
                    "window.officeApp.state.run && ['completed','completed_with_warnings','failed','cancelled'].includes(window.officeApp.state.run.status)",
                    300000,
                )
            except AssertionError:
                print("UI STATE", page.evaluate("({status:window.officeApp.state.run?.status, step:window.officeApp.state.run?.step, connected:window.officeApp.state.connection, awaiting:window.officeApp.state.run?.awaiting_human})"))
                print("MANAGER STATE", manager.run.public() if manager.run else None)
                if manager.run:
                    for event in manager.events_for(manager.run.run_id)[-20:]:
                        print("EVENT", event.get("type"), event.get("agent"), event.get("task"), event.get("step"))
                page.screenshot(path=str(tmp_path / "ui_timeout.png"), full_page=True)
                raise
            page.wait_for_timeout(900)
            assert page.evaluate("window.officeApp.state.run.status") in ("completed", "completed_with_warnings")
            assert page.locator("[data-view-results]").count() == 1
            page.locator("[data-view-results]").click()
            page.wait_for_timeout(900)
            assert page.locator(".screen:not([hidden])").get_attribute("id") == "screen-results"
            assert page.locator("#results-wrap .result-card").count() == 3
            assert page.locator("#results-wrap a[download]").count() == 3
            page.screenshot(path=str(tmp_path / "ui_results.png"), full_page=True)
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    assert errors == [], errors
