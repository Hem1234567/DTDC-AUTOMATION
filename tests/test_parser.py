from __future__ import annotations

from office.parser import parse_submission


def test_normal_multi_company_parse():
    text = """ABC Traders
D1234567890,D1234567891,D1234567892
XYZ Exports
7000012345,7000012346
7000012347
"""
    preview = parse_submission(text)
    assert preview.errors == []
    assert len(preview.companies) == 2
    assert preview.companies[0].name == "ABC Traders"
    assert preview.companies[0].dockets == ["D1234567890", "D1234567891", "D1234567892"]
    assert preview.companies[1].dockets == ["7000012345", "7000012346", "7000012347"]
    assert preview.unique_docket_count == 6


def test_duplicate_company_and_duplicate_dockets_are_merged():
    text = """Acme Ltd
D1234567890,D1234567891
Acme Ltd
D1234567890,D1234567892
"""
    preview = parse_submission(text)
    assert len(preview.companies) == 1
    assert preview.companies[0].dockets == ["D1234567890", "D1234567891", "D1234567892"]
    assert preview.companies[0].duplicates_removed == 1
    assert preview.total_duplicates_removed == 1
    assert any("Merged duplicate company" in warning for warning in preview.warnings)


def test_rejected_token_is_reported_and_not_sent():
    text = """Acme Ltd
D1234567890,BAD!!
D1234567891
"""
    preview = parse_submission(text)
    dockets = preview.companies[0].dockets
    assert dockets == ["D1234567890", "D1234567891"]
    assert len(preview.companies[0].rejected_tokens) == 1
    rejected = preview.companies[0].rejected_tokens[0]
    assert rejected.token == "BAD!!"
    assert rejected.line == 2
    assert preview.total_rejected == 1


def test_zero_width_and_quotes_are_cleaned():
    text = "  \u200bAcme\u00a0Ltd  \n  'D1234567890',  “D1234567891”  \n"
    preview = parse_submission(text)
    assert len(preview.companies) == 1
    assert preview.companies[0].name == "Acme Ltd"
    assert preview.companies[0].dockets == ["D1234567890", "D1234567891"]


def test_multiword_alphabetical_company_is_not_a_docket_line():
    text = """Northwind Logistics
D9876543210
Blue Horizon Shipping
D9876543211
"""
    preview = parse_submission(text)
    assert [c.name for c in preview.companies] == ["Northwind Logistics", "Blue Horizon Shipping"]
    assert preview.unique_docket_count == 2


def test_first_line_that_looks_like_a_docket_is_ambiguous():
    text = """AB12CD34
D1234567890
D1234567891
"""
    preview = parse_submission(text)
    assert len(preview.ambiguities) == 1
    assert preview.ambiguities[0].line == 1
    assert preview.ambiguities[0].default_role == "company"
    assert preview.companies[0].name == "AB12CD34"
    assert preview.companies[0].dockets == ["D1234567890", "D1234567891"]


def test_first_line_can_be_resolved_as_dockets():
    text = """AB12CD34
D1234567890
"""
    preview = parse_submission(text, {"1": "dockets"})
    assert preview.ambiguities == []
    assert preview.unnamed_present is True
    assert preview.companies[0].name == "UNNAMED"
    assert preview.companies[0].dockets == ["AB12CD34", "D1234567890"]


def test_dockets_before_company_become_unnamed():
    text = """D1234567890,D1234567891
Acme Ltd
D1234567892
"""
    preview = parse_submission(text)
    assert preview.unnamed_present is True
    assert preview.companies[0].name == "UNNAMED"
    assert preview.companies[0].dockets == ["D1234567890", "D1234567891"]


def test_company_with_no_valid_dockets_is_skipped():
    text = """Empty Company
Another Company
D1234567890
"""
    preview = parse_submission(text)
    assert len(preview.companies) == 1
    assert preview.companies[0].name == "Another Company"
    assert any("Skipped 'Empty Company'" in warning for warning in preview.warnings)


def test_plain_company_name_after_dockets_is_never_a_docket():
    text = (
        "Axiogen\n"
        "C5001149110,D1017241230,D1017241241\n"
        "Nuventyra\n"
        "V3501965655 ,V3502093027"
    )
    preview = parse_submission(text)
    assert preview.ambiguities == []
    assert [(c.name, c.dockets) for c in preview.companies] == [
        ("Axiogen", ["C5001149110", "D1017241230", "D1017241241"]),
        ("Nuventyra", ["V3501965655", "V3502093027"]),
    ]


def test_empty_input_returns_an_error():
    preview = parse_submission(" \n\n ")
    assert preview.companies == []
    assert preview.errors
    assert "Paste at least one" in preview.errors[0]


def test_docket_leading_zeros_are_preserved():
    preview = parse_submission("Acme Ltd\n0000012345\n")
    assert preview.companies[0].dockets == ["0000012345"]
