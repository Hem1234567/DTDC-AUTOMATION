from __future__ import annotations

from datetime import date

from office.utils import (
    format_duration,
    parse_date_text,
    sanitize_filename,
    split_docket_tokens,
    unique_filename,
)


def test_filename_illegal_characters_become_hyphen():
    assert sanitize_filename('ACME / Traders: "North"') == "ACME - Traders- -North_tracked.xlsx"


def test_filename_keeps_capitalization_and_strips_edges():
    assert sanitize_filename("  Acme Traders.  ") == "Acme Traders_tracked.xlsx"


def test_filename_long_name_is_bounded():
    name = sanitize_filename("A" * 400)
    assert len(name) <= 120
    assert name.endswith("_tracked.xlsx")


def test_filename_reserved_name():
    assert sanitize_filename("CON") == "CON_company_tracked.xlsx"


def test_unique_filename(tmp_path):
    original = tmp_path / "Acme_tracked.xlsx"
    original.write_text("x")
    candidate = unique_filename(original)
    assert candidate.name == "Acme_tracked (2).xlsx"


def test_docket_tokens_split_and_clean():
    tokens = split_docket_tokens("  'D1234567890', [7000012345];  D9999999999. ")
    assert tokens == ["D1234567890", "7000012345", "D9999999999"]


def test_parse_date_formats():
    assert parse_date_text("05-10-2026") == date(2026, 10, 5)
    assert parse_date_text("05/10/2026") == date(2026, 10, 5)
    assert parse_date_text("2026-10-05") == date(2026, 10, 5)
    assert parse_date_text("05 Oct 2026") == date(2026, 10, 5)


def test_unparseable_date_stays_unknown():
    assert parse_date_text("sometime next week") is None
    assert parse_date_text("") is None


def test_duration_formatting():
    assert format_duration(0) == "0s"
    assert format_duration(59) == "59s"
    assert format_duration(65) == "1m 05s"
    assert format_duration(3660) == "1h 01m"
