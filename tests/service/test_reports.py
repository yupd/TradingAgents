import os
from pathlib import Path

import pytest

from service import reports


def _write(path: Path, text: str = "body") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _tree(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "reports"
    results = tmp_path / "results"
    _write(results / "reports" / "600519_20261208_101010" / "complete_report.md")
    _write(results / "reports" / "600519_20261208_101010" / "complete_report.html", "<html>deep</html>")
    _write(root / "deep" / "600519" / "2026-12-05" / "complete_report.md")
    _write(root / "market" / "2026-12-08.md", "# 大盘\n\n| a | b |\n|---|---|\n| 1 | 2 |")
    _write(root / "brief" / "2026-12-08.md")
    _write(root / "pattern" / "2026-12-08" / "600519.SH.md")
    _write(root / "screen" / "2026-12-08-rotation.md")
    _write(root / "fund" / "005698.md")
    return root, results


def test_scan_finds_every_kind_and_both_deep_layouts(tmp_path):
    root, results = _tree(tmp_path)
    reports.invalidate()
    items = reports.scan_reports(reports=root, results=results)
    keys = {item["key"] for item in items}
    assert "deep-web-600519_20261208_101010" in keys
    assert "deep-cli-600519-2026-12-05" in keys
    assert {"market-2026-12-08", "brief-2026-12-08", "pattern-2026-12-08-600519.SH",
            "screen-2026-12-08", "fund-005698"} <= keys
    assert all(set(item["formats"]) >= {"md"} for item in items)


def test_list_reports_filters_and_hides_internal_fields(tmp_path):
    root, results = _tree(tmp_path)
    reports.invalidate()
    market = reports.list_reports("market", reports=root, results=results)
    assert len(market) == 1
    assert market[0]["key"] == "market-2026-12-08"
    assert not any(key.startswith("_") for key in market[0])


def test_find_report_rejects_unknown_and_traversal_keys(tmp_path):
    root, results = _tree(tmp_path)
    reports.invalidate()
    with pytest.raises(reports.ReportNotFound):
        reports.find_report("market", "../secret", reports=root, results=results)
    with pytest.raises(reports.ReportNotFound):
        reports.find_report("market", "nope", reports=root, results=results)


def test_get_report_converts_markdown_and_escapes_html(tmp_path):
    root, results = _tree(tmp_path)
    reports.invalidate()
    body, media, name = reports.get_report(
        "market", "market-2026-12-08", "html", reports=root, results=results
    )
    assert media.startswith("text/html")
    assert "<table>" in body
    assert "Content-Security-Policy" in body
    assert name.endswith(".html")

    md, media, name = reports.get_report(
        "market", "market-2026-12-08", "md", reports=root, results=results
    )
    assert media.startswith("text/markdown")
    assert md.startswith("# 大盘")


def test_markdown_renderer_escapes_raw_html_and_title():
    page = reports.render_markdown_html("<标题>", "<script>alert(1)</script>\n\n**ok**")
    assert "&lt;标题&gt;" in page
    assert "&lt;script&gt;" in page
    assert "<script>" not in page
    assert "<strong>ok</strong>" in page


def test_deep_prefers_existing_html(tmp_path):
    root, results = _tree(tmp_path)
    reports.invalidate()
    body, media, _ = reports.get_report(
        "deep", "deep-web-600519_20261208_101010", "html", reports=root, results=results
    )
    assert body == "<html>deep</html>"
    assert media.startswith("text/html")


def test_cache_can_be_invalidated(tmp_path):
    root, results = _tree(tmp_path)
    reports.invalidate()
    before = reports.scan_reports(reports=root, results=results)
    _write(root / "market" / "2026-12-09.md")
    assert len(reports.scan_reports(reports=root, results=results)) == len(before)
    reports.invalidate()
    assert len(reports.scan_reports(reports=root, results=results)) == len(before) + 1


def test_sort_is_newest_first(tmp_path):
    root, results = _tree(tmp_path)
    old = root / "market" / "2026-12-08.md"
    new = root / "market" / "2026-12-09.md"
    _write(new)
    os.utime(old, (1000, 1000))
    os.utime(new, (2000, 2000))
    reports.invalidate()
    dates = [item["date"] for item in reports.scan_reports(reports=root, results=results)
             if item["kind"] == "market"]
    assert dates == ["2026-12-09", "2026-12-08"]
