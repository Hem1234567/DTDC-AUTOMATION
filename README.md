# DTDC Office — Automation Studio

A local, visual consignment-tracking studio for **DTDC Limitless** and **Bulk Tracking**.

Paste company names and docket numbers. Eleven pixel-art agents prepare one upload sheet per company, sign in to the DTDC Workspace, walk the live Limitless portal to **Tracking → Bulk Tracking**, select **Detailed Format**, upload the sheet, and bring the report back. The result is one clean `{company}_tracked.xlsx` per company with exactly eleven columns.

Everything runs on your computer. The browser is visible when ADFS/MFA needs you. There is no cloud service, no telemetry and no credential upload.

![Office, light theme](web/screenshots/office-light.png)

## The real login path

The live portal is not the old-style HTML flow. The app follows the actual path:

```text
workspace.dtdc.com
  → OneAccessDTDC
  → ADFS sign-in
  → HySecure Web Applications
  → Limitless
  → Login with ADFS
  → Limitless dashboard
  → Tracking
  → Bulk Tracking
```

The Limitless dashboard is a **Flutter Web** application. Its controls are painted on a canvas, so the browser session enables Flutter's accessibility semantics before clicking, reads the real button labels, and uses the native file chooser for uploads. The upload sheet's first column is `consg_number`, as required by the live Bulk Tracking page.

### Verified real-site behaviour

The real portal has been exercised with a live DTDC account through:

- OneAccess → ADFS with the saved account
- HySecure Web Applications
- Limitless → Login with ADFS
- Limitless dashboard readiness
- Tracking → Bulk Tracking
- Detailed Format selection on the Flutter page
- File chooser + upload and the “File selected successfully” dialog
- The `Download Report` request
- The real “Success! File Download Complete!” dialog; the app now dismisses it before saving

The final live report file still depends on the consignment numbers existing in your account. The bundled mock run verifies the complete download → format → inspect → deliver path end to end. See [Real-site notes](#real-site-notes).

## Screenshots

### Light

| Office | Dashboard | Split |
|---|---|---|
| ![Office, light](web/screenshots/office-light.png) | ![Dashboard, light](web/screenshots/dashboard-light.png) | ![Split, light](web/screenshots/split-light.png) |

### Dark

| Office | Dashboard | Split |
|---|---|---|
| ![Office, dark](web/screenshots/office-dark.png) | ![Dashboard, dark](web/screenshots/dashboard-dark.png) | ![Split, dark](web/screenshots/split-dark.png) |

A completed run:

![Results](web/screenshots/results-light.png)

## Quick start

Requirements: Windows 10/11, Python 3.10+ (3.11 recommended), and an internet connection for the real DTDC site.

```powershell
cd D:\000000000-dsh-projects\DTDC-AGENT
python -m pip install -r requirements.txt
python -m playwright install chromium
python app.py
```

The server binds to `127.0.0.1` only, chooses a free port, prints the URL, and opens your default browser.

On first open, the short onboarding tour explains the flow. You can reopen it from **Settings → Interface → Open onboarding tour**.

## First real run

1. Open **Settings → DTDC credentials**.
2. Enter the DTDC username (for example `Dtdcexp\yourname`) and password.
3. Leave **Use saved credentials automatically** on if you want the app to fill the DTDC and ADFS fields. MFA and CAPTCHA are never automated.
4. Save. The password is protected locally with **Windows DPAPI** and is never returned by the local API.
5. Paste companies and dockets, drop a `.txt` file, or drop a multi-sheet `.xlsx` workbook (one sheet per company).
6. Review the companies, duplicates, rejected tokens and any ambiguous line.
7. Start the office and complete ADFS/MFA in the visible browser window if asked.
8. On the first real download, confirm the DTDC column mapping once. It is remembered in `config.yaml`.
9. Collect the workbooks from `runs/{run_id}/output/`, or use **Download all (ZIP)** in Results.

The app can also be used without saved credentials. It pauses at the human sign-in step and resumes automatically when the Limitless dashboard appears.

## Input formats

### Text

```text
Axiogen
C5001149110,D1017241230,D1017241241
Nuventyra
V3501965655 ,V3502093027
```

- A plain alphabetic line is a company name.
- Comma-separated dockets belong to the company above them.
- Spaces before/after commas, blank lines and surrounding whitespace are ignored.
- A docket must contain at least one digit; `Nuventyra` can never become a docket.
- Any number of companies and dockets is supported.

### Multi-sheet Excel

Drop a `.xlsx`/`.xlsm` workbook into the composer. Each **sheet name is the company name**, and the densest docket column in that sheet is read. Empty or unreadable sheets are skipped with a warning; the other sheets still run. The server returns the generated text and the preview, and the normal one-company-at-a-time pipeline follows.

### Bulk Tracking upload file

The Sheet Builder writes exactly one column, header in row 1, and continuous docket rows from row 2 — no notes, no extra columns, no gaps:

```text
consg_number
C5001149110
D1017241230
D1017241241
```

`consg_number` is the header required by the live DTDC Bulk Tracking page. The local preview screen and output filenames use the company names, not this technical header.

### Download Bay

The Courier watches `runs/{run_id}/raw/`. A downloaded file is saved there with its detected extension. Partial `.crdownload`/`.tmp` files are ignored while they are still being written; when Chromium finishes and renames the file, it is recovered even if the normal Playwright download event was missed. The real “Success! File Download Complete!” dialog is dismissed before saving, and the live download timeout is 300 seconds.

## What the office produces

For every company:

```text
runs/{run_id}/input/{company}_input.xlsx
runs/{run_id}/raw/{company}_raw.xlsx
runs/{run_id}/output/{company}_tracked.xlsx
runs/{run_id}/screenshots/*.png
runs/{run_id}/events.jsonl
runs/{run_id}/state.json
runs/{run_id}/run_report.md
runs/{run_id}/summary.xlsx
runs/{run_id}/outputs.zip
```

Exactly eleven output columns, in this order:

| # | Column |
|---|---|
| 1 | S.No |
| 2 | CnNo |
| 3 | Last Milestone |
| 4 | Destination City |
| 5 | Destination Pincode |
| 6 | Booking Date |
| 7 | Weight |
| 8 | NEW WEIGHT |
| 9 | AMOUNT |
| 10 | No. of Pieces |
| 11 | EDD Date |

Rules:

- `S.No` is continuous `1..n`.
- `CnNo` and `Destination Pincode` are stored as text, preserving leading zeros.
- `NEW WEIGHT` and `AMOUNT` are present but blank.
- Raw downloads are never modified.
- A missing docket gets a clearly labelled row by default, or is skipped if that setting is chosen.
- The workbook is checked by the Inspector before delivery.

## Views and shortcuts

| Key | View | What it shows |
|---|---|---|
| `1` | Office | Pixel office, active agent, room, handoff, live browser preview, activity feed |
| `2` | Dashboard | KPIs, agent pipeline, company queue, charts, Gantt, files, live log, issues, history |
| `3` | Split | Office and compact dashboard side by side, with a draggable divider |

The chosen view is remembered. Switching views never resets the run, charts or feed. Split is hidden below 900 px. The activity panel is collapsible and the Office canvas remains interactive.

Other interface controls:

- Toolbar: speed, Demo, Follow, Spotlight, Explain, Legend, Activity
- Theme: light / dark / system
- Reduced motion: system / reduce / no-preference
- Onboarding tour: first open, or from Settings
- Results: per-file download, report, summary workbook, ZIP, output folder, company details

## Settings

Everything in the web Settings page writes to `config.yaml` except credentials:

- **DTDC credentials** — encrypted username/password and auto-login toggle. Never written to config or logs.
- **Run behavior** — chunk size, missing-row policy, preferred output folder, date override, ZIP, input order.
- **Browser & login** — visible/headless, action/navigation/download/manual-login timeouts, retry counts.
- **Interface** — theme, reduced motion, office speed, default view, remember view, tour, explain, spotlight, live preview, preview interval.
- **Column mapping** — source column mapping, header aliases, milestone groups.
- **Selectors** — inspect learned selectors, re-learn, or teach a specific step a CSS/text selector.

The DTDC portal URL is also editable in Browser & login.

## Mock mode and tests

The bundled mock site is a complete local replica of the workflow. It is used by the test suite and for safe demonstrations.

```powershell
# Unit, API, state-machine, formatter, stats and credential tests
python -m pytest -q -m "not integration"

# Full mock browser E2E (headless Chromium + local mock)
python -m pytest -q tests/test_integration_mock.py

# Browser UI test: parse → run → Office → Dashboard → Split → Results
python -m pytest -q tests/test_ui.py
```

The integration test covers:

- fresh login and the optional announcement modal
- saved-session reuse with no modal
- file and Inspection checks
- report/summary/ZIP generation
- one company failing while the next succeeds
- no credential text in the event log

To run the visual demo server manually:

```powershell
python tools/dev_server.py 8799
```

`tools/smoke_run.py` runs the mock pipeline without the web UI. `tools/capture_screenshots.py` regenerates the README images from a live mock run.

## Security and privacy

- Server binds to `127.0.0.1`; every API and WebSocket is token-authenticated.
- A random per-process token is embedded in the local page and sent as an HttpOnly cookie / header.
- Credentials are encrypted with **Windows DPAPI** under `.secrets/` and are never committed.
- The credential API returns only `configured`, username, auto-login and timestamps; it never returns the password.
- Login/ADFS pages are blurred in the live preview and in saved screenshots.
- Event logs do not contain passwords.
- The browser does not use a cloud browser service; it launches locally.
- `.secrets/`, `browser_profile/`, `runs/`, `tmp/` and `ui_state.json` are git-ignored.
- The only outbound traffic is to DTDC, plus the local mock site when enabled. Google Fonts/CDNs are not used.

## Architecture

```text
app.py                     FastAPI server, token auth, REST + WebSocket, static UI
office/manager.py          Run state machine, pause/resume/cancel, recovery, reports
office/browser.py          Playwright session, selector discovery, Flutter semantics, privacy
office/credentials.py      DPAPI-encrypted local credential store
office/agents/*.py         The eleven agent roles
office/sheets.py           Input workbook and chunk files
office/agents/formatter.py Mapping, cleaning, exact 11-column output, styling
office/agents/inspector.py Strict pre-delivery workbook checks
office/stats.py            Dashboard numbers derived only from delivered workbooks
office/report.py           run_report.md, summary.xlsx, ZIP
office/mock_site.py        Local mock tracking API and template
web/                       Vanilla ES modules; no build step and no CDN
mock_site/                 Local mock portal pages
tests/                     Unit, API, integration and UI tests
```

The frontend is plain ES modules. There is no Node build requirement and no external asset.

## Troubleshooting

**The office waits at “Your turn to sign in.”**  
Complete OneAccess/ADFS/MFA in the browser window. The app resumes automatically. If the portal opens a new tab, leave it open.

**The app opened “Track your consignment” instead of Limitless.**  
This is blocked in the current build. Only `limitless.workspace.dtdc.com` (a non-root path) counts as the dashboard. The HySecure **Web Applications** page contains a public “Tracking” card, and the Desk Assistant now refuses to use it. If an older browser tab is still on that page, close it and start the run again.

**The dashboard was not detected.**  
Make sure you reached the Limitless dashboard (not HySecure Web Applications). The app distinguishes the Web Applications “Tracking” app card from the real Limitless sidebar.

**First download asks for a column mapping.**  
That is intentional. The first real DTDC report shape is confirmed once and saved to `config.yaml`.

**The Bulk Tracking page changed.**  
Use **Settings → Selectors → Teach selector** or **Re-learn selectors**. The app tries learned selectors, then role/text and CSS candidates.

**The browser profile is locked.**  
Close the automation browser window and start the run again. Only one run can use a profile at a time.

**The browser says “Success! File Download Complete!” but the Download Bay waits.**  
The current build dismisses that success dialog automatically in the Tracker and while the Courier watches. It also no longer re-clicks Download Report while a report is generating, which could cancel the first download. The live download timeout is 300 seconds.

**The real report dialog says “null.”**  
The live site returns that dialog when it has no report for the uploaded consignments. Check that the consignment numbers exist for the signed-in account and are not expired. The app closes the dialog and reports the issue clearly.

**Everything is slow on the first run.**  
The first real run may wait for the portal, ADFS and Flutter to load. Later runs reuse the browser session.

## Real-site notes

These items cannot be fully guaranteed from a local build because they depend on the live DTDC account and site version:

- The exact column shape of a real **Detailed Format** report depends on DTDC. The first-download mapping modal handles it; the mapping is stored and reused.
- The live **Download Report** produces a file only when the signed-in account has matching consignments. The app handles the `null`/error dialog and continues to the next company.
- ADFS variants (MFA prompt, conditional access, CAPTCHA, password reset) remain human steps.
- The real portal's Flutter UI can change. Selectors are learned and can be re-taught from Settings.
- The automation is hard-guarded to the Limitless host. The HySecure Web Applications “Tracking” card is never treated as the office dashboard.
- Upload limits above 10,000 consignments are enforced by DTDC. The local mock covers the normal path; very large live batches should be split into separate runs.

The **mock** E2E run verifies the complete pipeline: 3 companies, 8 dockets, 3 raw files, 3 tracked workbooks, 11 headers, passing Inspections, dashboard counts, report and ZIP. The **real** run verifies sign-in through Bulk Tracking, Detailed Format, upload, Download Report and the “File Download Complete” dialog with the configured account. The mock run verifies the save → format → inspect → deliver handoff end to end.

## Acceptance checklist

- [x] Downloaded file is saved into `runs/{run_id}/raw/` and the Courier picks it up; partial `.crdownload`/`.tmp` files are ignored; the success dialog is dismissed; step 10 completes.
- [x] A plain-name line is a company; comma/space-separated dockets stay with that company; `Axiogen` / `Nuventyra` example parses exactly; a company never enters a docket list.
- [x] A multi-sheet `.xlsx` is accepted, each sheet becomes a company, empty sheets are skipped with a warning, and every valid company runs separately.
- [x] Bulk Tracking input is one column, header row 1 (`consg_number`), continuous docket rows from row 2, no notes/extra columns/gaps.
- [x] Final output has exactly 11 columns in order: `S.No`, `CnNo`, `Last Milestone`, `Destination City`, `Destination Pincode`, `Booking Date`, `Weight`, `NEW WEIGHT`, `AMOUNT`, `No. of Pieces`, `EDD Date`; `NEW WEIGHT`/`AMOUNT` are empty.
- [x] A failure in one company is recorded and the remaining companies continue; the Watchdog retry message includes the concrete failure reason.
- [x] Unit/API tests, mock E2E and browser UI tests pass.

## Repository

`https://github.com/Hem1234567/DTDC-AUTOMATION`

No credentials, browser profile, generated workbooks or runtime logs are included in the repository.
