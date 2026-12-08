from brief.watchlist import load_watchlist as cli_load_watchlist
from service.watchlist import load_watchlist, save_watchlist


def test_round_trip_add_edit_remove(tmp_path):
    path = tmp_path / "watchlist.yaml"
    saved = save_watchlist(
        [
            {"code": "600519", "notes": "白酒"},
            {"code": "000001", "notes": "银行"},
        ],
        path,
    )
    assert saved == [
        {"code": "600519", "notes": "白酒"},
        {"code": "000001", "notes": "银行"},
    ]
    assert load_watchlist(path) == saved

    save_watchlist([{"code": "600519", "notes": "白酒龙头"}], path)
    assert load_watchlist(path) == [{"code": "600519", "notes": "白酒龙头"}]


def test_invalid_code_does_not_touch_file(tmp_path):
    path = tmp_path / "watchlist.yaml"
    save_watchlist([{"code": "600519", "notes": ""}], path)
    before = path.read_text(encoding="utf-8")

    try:
        save_watchlist([{"code": "茅台", "notes": ""}], path)
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")

    assert path.read_text(encoding="utf-8") == before


def test_duplicate_codes_are_collapsed(tmp_path):
    path = tmp_path / "watchlist.yaml"
    saved = save_watchlist(
        [
            {"code": "SH600519", "notes": "a"},
            {"code": "600519.SS", "notes": "b"},
            {"code": "000001", "notes": ""},
        ],
        path,
    )
    assert [item["code"] for item in saved] == ["600519", "000001"]


def test_empty_list_is_allowed(tmp_path):
    path = tmp_path / "watchlist.yaml"
    assert save_watchlist([], path) == []
    assert load_watchlist(path) == []


def test_written_file_is_readable_by_cli_loader(tmp_path):
    path = tmp_path / "watchlist.yaml"
    save_watchlist([{"code": "600519", "notes": "白酒"}], path)
    items = cli_load_watchlist(path)
    assert [(item.code, item.notes) for item in items] == [("600519", "白酒")]


def test_missing_file_reads_as_empty(tmp_path):
    assert load_watchlist(tmp_path / "missing.yaml") == []


def test_header_and_no_temp_file_remains(tmp_path):
    path = tmp_path / "watchlist.yaml"
    save_watchlist([{"code": "600519", "notes": ""}], path)
    assert path.read_text(encoding="utf-8").startswith("# Daily brief watchlist.")
    assert not (tmp_path / "watchlist.yaml.tmp").exists()
