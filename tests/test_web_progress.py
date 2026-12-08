from web.progress import PIPELINE_STAGES, STAGE_IDS, ProgressTracker


def test_stages_are_the_eleven_this_fork_has():
    assert STAGE_IDS == [
        "market", "social", "news", "fundamentals", "policy", "hot_money", "lockup",
        "debate", "trader", "risk", "pm",
    ]
    assert len(PIPELINE_STAGES) == 11


def test_pause_blocks_until_resume():
    t = ProgressTracker(ticker="600519", trade_date="2026-11-26")
    t.is_running = True
    assert t.pause() is True
    assert t.is_paused is True
    assert t.resume() is True
    assert t.is_paused is False


def test_stop_clears_progress_and_mark_complete_keeps_saved_path():
    t = ProgressTracker()
    t.mark_stage_done("market", "报告")
    t.saved_path = "/tmp/report"
    t.mark_complete({"final_trade_decision": "评级: 买入"}, "Buy")
    assert t.is_complete is True
    assert t.saved_path == "/tmp/report"
    assert t.stage_status("market") == "done"


def test_snapshot_excludes_report_bodies_and_exposes_stage_statuses():
    t = ProgressTracker(ticker="600519", trade_date="2026-12-08")
    t.is_running = True
    t.mark_stage_active("market")
    t.mark_stage_done("market", "很长的报告正文")
    t.mark_stage_active("social")
    t.update_stats(3, 4, 500, 200)

    snap = t.snapshot()

    assert snap["ticker"] == "600519"
    assert snap["trade_date"] == "2026-12-08"
    assert snap["is_running"] is True
    assert snap["current_stage"] == "social"
    assert snap["completed_stages"] == ["market"]
    assert snap["stats"] == {
        "llm_calls": 3,
        "tool_calls": 4,
        "tokens_in": 500,
        "tokens_out": 200,
    }
    assert snap["stages"][0] == {"id": "market", "name": "技术分析", "status": "done"}
    assert snap["stages"][1]["status"] == "active"
    assert snap["stages"][2]["status"] == "pending"
    assert "stage_reports" not in snap
    assert "final_state" not in snap
    assert "很长的报告正文" not in str(snap)


def test_snapshot_survives_complete_and_stop():
    done = ProgressTracker()
    done.mark_complete({"final_trade_decision": "x"}, "Buy")
    snap = done.snapshot()
    assert snap["is_complete"] is True
    assert snap["signal"] == "Buy"
    assert "final_state" not in snap

    stopped = ProgressTracker()
    stopped.is_running = True
    stopped.request_stop()
    assert stopped.snapshot()["stop_requested"] is True
