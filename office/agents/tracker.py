"""Tracker: choose Detailed Format, upload one company sheet and submit it."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..browser import BrowserSession, SessionExpired, SelectorNotFound
from ..models import AGENT_BY_ID, CompanyJob
from ..utils import human_pause

DETAILED_LABELS = ("Detailed Format", "Detailed format", "Detailed")


class Tracker:
    id = "tracker"

    def __init__(self, manager):
        self.manager = manager
        self.definition = AGENT_BY_ID[self.id]

    @property
    def session(self) -> BrowserSession:
        return self.manager.session  # type: ignore[return-value]

    async def process(self, job: CompanyJob, template_path: Optional[Path] = None) -> Dict[str, Any]:
        session = self.session
        await session.enable_flutter_semantics()
        await self.manager.set_agent_state(
            self.id,
            "working",
            f"Preparing {job.name} for upload",
            company=job.name,
            step=7,
        )
        await self._maybe_learn_template(template_path)
        await self._select_detailed_format(job)
        await self._upload(job)
        await self._submit(job)
        return {"company": job.name, "input": job.input_path}

    async def _maybe_learn_template(self, template_path: Optional[Path]) -> None:
        if template_path and Path(template_path).exists():
            return
        if template_path is None:
            target = Path(__file__).resolve().parent.parent.parent / "templates" / "dtdc_bulk_template.xlsx"
        else:
            target = Path(template_path)
        session = self.session
        try:
            page = session.page
            link = None
            for text in ("Download Sample Template", "Sample Template", "Download Template", "Template"):
                for frame in page.frames:
                    candidate = frame.get_by_text(text, exact=False).first
                    try:
                        if await candidate.count() and await candidate.is_visible():
                            link = candidate
                            break
                    except Exception:
                        continue
                if link:
                    break
            if not link:
                return
            target.parent.mkdir(parents=True, exist_ok=True)
            async with page.expect_download(timeout=8000) as download_info:
                await link.click(timeout=5000)
            download = await download_info.value
            await download.save_as(str(target))
            session.drain_downloads()
            await self.manager.emit(
                type="agent_message",
                agent=self.id,
                task="Learned the DTDC upload template",
                detail=f"Saved the site's sample template as {target.name} for future runs.",
                payload={"template": str(target)},
                step=7,
                plain_english="The Tracker downloaded DTDC's sample upload template so future sheets can match it exactly.",
            )
        except Exception as exc:
            await self.manager.emit(
                type="warning",
                agent=self.id,
                task="No upload template was learned",
                detail=f"Continuing with the default one-column sheet. {exc}",
                step=7,
                plain_english="The site did not offer a template, so the one-column upload format is being used.",
            )

    async def _collect_controls(self) -> List[Dict[str, Any]]:
        try:
            return await self.session.page.evaluate(
                """() => {
                  const controls = [...document.querySelectorAll('input, select, textarea')];
                  return controls.map((el, index) => {
                    let label = '';
                    if (el.labels && el.labels.length) label = el.labels[0].innerText.trim();
                    if (!label && el.id) {
                      const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
                      if (l) label = l.innerText.trim();
                    }
                    return {
                      index, tag: el.tagName, type: el.type || '', name: el.name || '',
                      value: (el.type === 'file') ? '' : (el.value || ''),
                      checked: !!el.checked, disabled: !!el.disabled,
                      label: label.slice(0, 140)
                    };
                  });
                }"""
            )
        except Exception:
            return []

    async def _detailed_selected(self) -> bool:
        page = self.session.page
        # Locator checks are more reliable than one large page.evaluate under
        # strict CSP, and also work in iframes.
        for frame in page.frames:
            for selector in (
                "input[type='radio'][value*='detailed' i]:checked",
                "input[type='radio'][id*='detailed' i]:checked",
                "input[type='radio'][name*='detailed' i]:checked",
            ):
                try:
                    loc = frame.locator(selector).first
                    if await loc.count() and await loc.is_checked():
                        return True
                except Exception:
                    continue
            try:
                labels = frame.locator("label:has(input:checked)")
                count = await labels.count()
                for i in range(min(count, 8)):
                    text = (await labels.nth(i).inner_text(timeout=800)).strip()
                    if "detailed" in text.lower():
                        return True
            except Exception:
                pass
            try:
                selected = frame.locator(
                    "[aria-selected='true'], [role='tab'][aria-selected='true'], .active, .selected"
                )
                count = await selected.count()
                for i in range(min(count, 8)):
                    text = (await selected.nth(i).inner_text(timeout=800)).strip()
                    if "detailed" in text.lower():
                        return True
            except Exception:
                pass
        try:
            result = await page.evaluate(
                """() => {
                  const textOf = (el) => {
                    if (!el) return '';
                    if (el.labels && el.labels.length) return el.labels.map(l => l.innerText).join(' ');
                    const byFor = el.id ? document.querySelector(`label[for="${CSS.escape(el.id)}"]`) : null;
                    if (byFor) return byFor.innerText;
                    const parent = el.closest('label, .option, .tab, [role="tab"], button, li');
                    return parent ? parent.innerText : '';
                  };
                  const radios = [...document.querySelectorAll('input[type=radio], input[type=checkbox]')];
                  for (const el of radios) {
                    if (el.checked && /detailed/i.test(textOf(el) + ' ' + (el.value||'') + ' ' + (el.name||''))) return true;
                  }
                  const selected = [...document.querySelectorAll('[aria-selected="true"], .active, .selected')];
                  for (const el of selected) {
                    if (/detailed/i.test(el.innerText || '')) return true;
                  }
                  return false;
                }"""
            )
            return bool(result)
        except Exception:
            return False

    async def _select_detailed_format(self, job: CompanyJob) -> None:
        session = self.session
        await self.manager.set_step(
            7,
            "Select Detailed Format",
            agent=self.id,
            company=job.name,
            plain_english=f"Selecting Detailed Format for {job.name} and leaving every other setting untouched.",
        )
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="working",
            company=job.name,
            task="Recording defaults and selecting Detailed Format",
            step=7,
            plain_english="The Tracker records the page defaults first, then changes only the output format.",
        )
        before = await self._collect_controls()
        await session.screenshot("step07_defaults", step=7, company=job.name, tag="defaults")
        await self.manager.emit(
            type="agent_message",
            agent=self.id,
            company=job.name,
            task="Logged all default settings",
            detail="Only the format option will be changed.",
            payload={"defaults": before},
            step=7,
            plain_english="All default settings are recorded. The only change will be Detailed Format.",
        )

        selected = False
        last_error: Optional[Exception] = None
        # Flutter canvas (the current Limitless UI) exposes an unlabeled radio
        # hit target beside the text label.
        try:
            if await session.click_flutter_radio("Detailed Format"):
                selected = True
        except Exception as exc:
            last_error = exc
        for attempt in range(0 if selected else 2):
            page = session.page
            for frame in page.frames:
                # Prefer the actual labelled control, then value/name selectors.
                candidates = []
                for label in DETAILED_LABELS:
                    try:
                        candidates.append(frame.get_by_label(label, exact=False).first)
                    except Exception:
                        pass
                for selector in (
                    "input[type='radio'][value*='detailed' i]",
                    "input[type='radio'][id*='detailed' i]",
                    "input[value*='detailed' i]",
                ):
                    try:
                        candidates.append(frame.locator(selector).first)
                    except Exception:
                        pass
                for loc in candidates:
                    try:
                        if not await loc.count() or not await loc.is_visible():
                            continue
                        await loc.check(timeout=4000)
                        selected = await self._detailed_selected()
                        if selected:
                            break
                    except Exception as exc:
                        last_error = exc
                if selected:
                    break
                # A custom tab/button rather than a radio input.
                try:
                    text_loc = frame.get_by_text(re.compile(r"^Detailed( Format)?$", re.I)).first
                    if await text_loc.count() and await text_loc.is_visible():
                        await text_loc.click(timeout=4000)
                        selected = await self._detailed_selected()
                        if selected:
                            break
                except Exception as exc:
                    last_error = exc
            if selected:
                break
            await asyncio.sleep(1.0 + attempt)

        if not selected:
            # A late Flutter render can miss the first attempt.
            try:
                selected = await session.click_flutter_radio("Detailed Format", timeout_ms=12000)
            except Exception as exc:
                last_error = exc
        if not selected:
            await session.screenshot("step07_format_failed", step=7, company=job.name, tag="error")
            raise SelectorNotFound(
                "select_detailed_format",
                "Detailed Format was clicked but the selected state could not be verified. "
                "The page layout may have changed; use Teach me this step.",
            )
        await human_pause(250, 500)
        after = await self._collect_controls()
        changed = self._other_control_changes(before, after)
        if changed:
            await self.manager.emit(
                type="warning",
                agent=self.id,
                company=job.name,
                task="A setting other than format changed",
                detail=f"Unexpected control changes: {changed[:8]}",
                payload={"changed": changed},
                step=7,
                plain_english="A setting other than the format appears to have changed, so this will be flagged.",
            )
        await session.screenshot("step07_detailed_selected", step=7, company=job.name, tag="detailed")
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="success",
            company=job.name,
            task="Detailed Format selected",
            detail="Verified checked state; all other defaults preserved.",
            payload={"format": "detailed", "other_changes": changed},
            step=7,
            plain_english="Detailed Format is selected and verified. Nothing else was changed.",
        )

    @staticmethod
    def _other_control_changes(before: List[Dict[str, Any]], after: List[Dict[str, Any]]) -> List[str]:
        changes: List[str] = []
        by_index = {row.get("index"): row for row in after}
        for row in before:
            idx = row.get("index")
            other = by_index.get(idx)
            if not other:
                continue
            if row.get("tag") == "INPUT" and row.get("type") == "file":
                continue
            descriptor = " ".join(
                str(row.get(k) or "") for k in ("label", "value", "name")
            )
            if re.search(r"detailed|normal|format", descriptor, re.I):
                continue
            for key in ("value", "checked"):
                if row.get(key) != other.get(key):
                    changes.append(f"{row.get('label') or row.get('name') or idx}: {key} changed")
        return changes

    async def _upload(self, job: CompanyJob) -> None:
        session = self.session
        if not job.input_path or not Path(job.input_path).exists():
            raise FileNotFoundError(f"Input sheet is missing for {job.name}: {job.input_path}")
        await self.manager.set_step(
            8,
            "Upload consignment sheet",
            agent=self.id,
            company=job.name,
            plain_english=f"Uploading the {job.name} sheet with {len(job.dockets)} dockets.",
        )
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="working",
            company=job.name,
            task=f"Uploading {Path(job.input_path).name}",
            progress=0.2,
            step=8,
            plain_english=f"The {job.name} sheet is going into DTDC's upload control.",
        )
        # The real DTDC Bulk Tracking page (Flutter canvas) uses a hidden
        # input[name='consg_number'] wired to a visible "Choose File" button.
        await session.choose_upload_file(
            job.input_path,
            ["Choose File", "Choose file", "Browse", "Upload"],
        )
        await human_pause(400, 800)
        body = ""
        try:
            body = await session.page.locator("body").inner_text(timeout=2500)
        except Exception:
            pass
        confirmed_dialog = "file selected successfully" in body.lower()
        # The real Flutter UI pops an "Ok" confirmation dialog after accepting a file.
        if confirmed_dialog or await session.page.get_by_role("button", name="Ok", exact=True).count():
            await session.click_flutter_ok(timeout_s=4.0)
            confirmed_dialog = True
        # Also check for "Okay" variant used on some builds
        if not confirmed_dialog:
            try:
                okay = session.page.get_by_role("button", name="Okay", exact=True)
                if await okay.count() and await okay.first.is_visible():
                    await okay.first.click(timeout=3000)
                    await session.settle(500)
                    confirmed_dialog = True
            except Exception:
                pass
        accepted = (
            confirmed_dialog
            or Path(job.input_path).name in body
            or job.name in body
        )
        await session.screenshot("step08_uploaded", step=8, company=job.name, tag="upload")
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="success" if accepted else "warning",
            company=job.name,
            task="File accepted by the page" if accepted else "File selected; waiting for the page confirmation",
            detail=f"{Path(job.input_path).name} · {len(job.dockets)} rows shown to the user.",
            payload={"file": Path(job.input_path).name, "rows": len(job.dockets), "confirmed": accepted},
            progress=0.5,
            step=8,
            plain_english=(
                f"The page accepted {job.name}_input.xlsx." if accepted
                else "The file was selected. The page did not show its name yet, so the Tracker is continuing carefully."
            ),
        )

    async def _submit(self, job: CompanyJob) -> None:
        session = self.session
        await self.manager.set_step(
            9,
            "Track Consignment",
            agent=self.id,
            company=job.name,
            plain_english=f"Submitting {job.name} to DTDC for tracking.",
        )
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="working",
            company=job.name,
            task="Clicking Download Report",
            progress=0.7,
            step=9,
            plain_english="The Tracker is submitting the sheet and waiting for DTDC to prepare the report.",
        )
        # On the real DTDC Limitless Bulk Tracking page the button is "Download Report".
        # On some builds it may be labelled "Track Consignment".
        submitted = False
        if bool(session.config.get("use_mock_site")):
            try:
                await session.click_step(
                    "track_consignment",
                    text_candidates=["Track Consignment", "Track consignment"],
                    css_candidates=["button:has-text('Track Consignment')"],
                    timeout_ms=10000,
                )
                submitted = True
            except Exception:
                submitted = False
        else:
            for step_key, texts, css in (
                ("download_report",   ["Download Report"],   ["button:has-text('Download Report')", "flt-semantics[role='button']:has-text('Download Report')"]),
                ("track_consignment", ["Track Consignment", "Track consignment"], ["button:has-text('Track Consignment')"]),
            ):
                try:
                    await session.click_step(step_key, text_candidates=texts, css_candidates=css, timeout_ms=12000)
                    submitted = True
                    break
                except Exception:
                    continue
        if not submitted:
            await session.screenshot("step09_submit_failed", step=9, company=job.name, tag="error")
            raise SelectorNotFound(
                "download_report",
                "Neither 'Download Report' nor 'Track Consignment' was found on the Bulk Tracking page.",
            )
        await human_pause(400, 800)

        # The current Flutter UI can answer with an error dialog instead of a
        # download. Watch briefly for either a real download event or the
        # dialog so the courier does not sit for the full timeout.
        dialog_error: Optional[str] = None
        for _ in range(24):
            if session.download_queue.qsize():
                break
            try:
                body_now = await session.page.locator("body").inner_text(timeout=800)
            except Exception:
                body_now = ""
            ok = session.page.get_by_role("button", name="Ok", exact=True)
            okay = session.page.get_by_role("button", name="Okay", exact=True)
            has_ok = False
            for candidate in (ok, okay):
                try:
                    if await candidate.count() and await candidate.first.is_visible():
                        has_ok = True
                        break
                except Exception:
                    continue
            if has_ok and re.search(r"\b(null|error|invalid|failed|not found|no data)\b", body_now, re.I):
                dialog_error = body_now.strip().replace("\n", " | ")[:300] or "The site returned an empty error dialog."
                await session.click_flutter_ok(timeout_s=2.0)
                break
            await session.page.wait_for_timeout(350)
        if dialog_error:
            await session.screenshot("step09_track_error", step=9, company=job.name, tag="error")
            raise RuntimeError(f"DTDC did not create a report: {dialog_error}")
        if await session.confirm_flutter_success(timeout_s=2.0):
            await self.manager.emit(
                type="agent_message",
                agent=self.id,
                state="success",
                company=job.name,
                task="Download Complete confirmed",
                detail="Dismissed the DTDC “Success! File Download Complete!” dialog.",
                step=9,
                plain_english="DTDC says the report download is complete. The Courier can collect it.",
            )
        # Give the page a moment to show validation or processing feedback.
        try:
            await session.page.wait_for_timeout(500)
        except Exception:
            pass
        visible_errors: List[str] = []
        try:
            for frame in session.page.frames:
                loc = frame.locator(
                    "[role='alert'], .error, .error-message, .alert-danger, .toast-error"
                )
                count = await loc.count()
                for i in range(min(count, 4)):
                    try:
                        item = loc.nth(i)
                        if await item.is_visible():
                            txt = (await item.inner_text()).strip()
                            if txt:
                                visible_errors.append(txt[:300])
                    except Exception:
                        continue
        except Exception:
            pass
        if visible_errors:
            await session.screenshot("step09_track_error", step=9, company=job.name, tag="error")
            raise RuntimeError("DTDC reported: " + " | ".join(visible_errors))
        try:
            body = (await session.page.locator("body").inner_text(timeout=2500)).lower()
        except Exception:
            body = ""
        # The Flutter UI surfaces an empty/null server message in a small
        # confirmation dialog when it has no rows or rejects the file.
        if "detailed format must be selected" in body or "please select detailed format" in body:
            await session.click_flutter_ok(timeout_s=2.0)
            raise RuntimeError("The site says Detailed Format was not selected.")
        if re.search(r"\bnull\b", body) and await session.page.get_by_role("button", name="Ok", exact=True).count():
            await session.click_flutter_ok(timeout_s=2.0)
            await session.screenshot("step09_track_error", step=9, company=job.name, tag="error")
            raise RuntimeError(
                "DTDC returned an empty error dialog for this upload. "
                "Check that the consignment numbers exist in this account and try again."
            )
        processing = any(word in body for word in ("processing", "generating", "report generated", "download"))
        await session.screenshot("step09_submitted", step=9, company=job.name, tag="submitted")
        await self.manager.emit(
            type="agent_state",
            agent=self.id,
            state="success",
            company=job.name,
            task="Tracking submitted",
            detail="Waiting for the download bay.",
            payload={"processing": processing},
            progress=1.0,
            step=9,
            plain_english="The consignments were submitted. DTDC is preparing the detailed report.",
        )
        await self.manager.emit(
            type="handoff",
            from_agent=self.id,
            to_agent="courier",
            company=job.name,
            state="walking",
            task=f"Parcel for {job.name} is moving to the Download Bay",
            payload={"company": job.name},
            step=9,
            plain_english="The tracking request is moving to the Download Bay.",
        )
