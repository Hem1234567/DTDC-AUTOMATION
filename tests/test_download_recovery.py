from __future__ import annotations

import asyncio
import time

from office.browser import BrowserSession, LocalDownload
from office.config import load_config


def test_partial_crdownload_is_ignored_and_completed_xlsx_is_recovered(tmp_path):
    config = load_config()
    session = BrowserSession(config, tmp_path / "run", tmp_path / "shots")
    session.downloads_path = tmp_path / "downloads"
    session.downloads_path.mkdir()
    partial = session.downloads_path / "report.xlsx.crdownload"
    partial.write_bytes(b"PK\x03\x04" + b"0" * 1000)
    complete = session.downloads_path / "download-without-extension"
    complete.write_bytes(b"PK\x03\x04" + b"x" * 2048)

    baseline: set[str] = set()
    since = time.time() - 1
    assert session._completed_download_from_disk(baseline, since) is None
    found = session._completed_download_from_disk(baseline, since)
    assert isinstance(found, LocalDownload)
    assert found.suggested_filename.endswith(".xlsx")
    assert "crdownload" not in found.suggested_filename


def test_local_download_saves_to_the_courier_destination(tmp_path):
    config = load_config()
    session = BrowserSession(config, tmp_path / "run", tmp_path / "shots")
    source = tmp_path / "source.bin"
    source.write_bytes(b"PK\x03\x04" + b"data" * 100)
    download = LocalDownload(source, "report.xlsx")
    destination = tmp_path / "raw" / "Axiogen_raw"

    async def save():
        return await session.save_download(download, destination)

    result = asyncio.run(save())
    assert result.parent == (tmp_path / "raw").resolve() or result.parent == tmp_path / "raw"
    assert result.exists()
    assert result.read_bytes() == source.read_bytes()
