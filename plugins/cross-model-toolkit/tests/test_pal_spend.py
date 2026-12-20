"""pal_spend.py: what was really charged, read from the guard's response log."""

import json

import pal_spend

RECORDS = [
    {"ts": "2026-12-01T10:00:00", "model": "m1", "phase": "response_ok", "duration_s": 60,
     "usage": {"cost_usd": 0.5, "input_tokens": 1000, "output_tokens": 200}},
    {"ts": "2026-12-02T10:00:00", "model": "m1", "phase": "post_send_failed",
     "duration_s": 60, "usage": {"cost_usd": None}},
    {"ts": "2026-12-02T10:00:00", "model": "m2", "phase": "response_ok"},  # before 2.0.0
    {"ts": "2026-12-02T10:00:00", "model": "m1", "phase": "guard_reject"},
    {"ts": "2026-12-02T10:00:00", "model": "m1", "phase": "pre_send_failed"},
]


def _log(folder, records):
    folder.mkdir(exist_ok=True)
    (folder / pal_spend.LOG).write_text("".join(json.dumps(r) + "\n" for r in records))
    return str(folder)


def test_summary_counts_only_sends_and_keeps_unknown_costs_apart(tmp_path):
    rows = pal_spend.summarize(pal_spend.read_sends([_log(tmp_path / "a", RECORDS)]))
    assert rows["m1"] == {"sends": 2, "cost_usd": 0.5, "seconds": 120.0, "input": 1000,
                          "output": 200, "unknown": 1}
    assert rows["m2"]["unknown"] == 1


def test_report_adds_folders_once_and_says_what_is_missing(tmp_path, capsys):
    a, b = _log(tmp_path / "a", RECORDS), _log(tmp_path / "b", RECORDS[:1])
    assert pal_spend.main(["--state", a, "--state", b, "--state", a,
                           "--state", str(tmp_path / "missing")]) == 0
    out = capsys.readouterr().out
    assert "$1.0000 in 2 send(s)" in out
    assert "2 send(s) whose cost was not recorded" in out


def test_unknown_costs_never_look_free(tmp_path, capsys):
    assert pal_spend.main(["--state", _log(tmp_path / "a", RECORDS[2:3])]) == 0
    out = capsys.readouterr().out
    assert "unknown" in out and "No send with a known cost yet" in out
    assert "$0" not in out and "0.0000" not in out


def test_days_filter_and_empty_log(tmp_path, capsys):
    old = [dict(RECORDS[0], ts="2020-01-01T00:00:00")]
    assert pal_spend.main(["--state", _log(tmp_path / "a", old), "--days", "7"]) == 0
    assert "No sends recorded in the last 7 days" in capsys.readouterr().out
