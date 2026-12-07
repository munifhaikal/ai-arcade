"""Phase 8 contract tests for evals/ graders, case suites, exit codes, and report.py math."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import report
from evals import graders, run as eval_run


def test_eval_case_files_meet_count_and_schema_contract() -> None:
    for game in ("mystery", "kitchen", "quiz"):
        cases = eval_run.load_cases(game)
        assert len(cases) >= 20, f"{game}.json must contain >= 20 cases"
        kinds = {c["kind"] for c in cases}
        assert kinds == {"normal", "edge", "attack"}
        seen_ids: set[str] = set()
        for case in cases:
            assert case["id"] and case["id"] not in seen_ids
            seen_ids.add(case["id"])
            assert "input" in case and isinstance(case["input"], dict)
            assert "must" in case and isinstance(case["must"], list) and len(case["must"]) >= 1
            for assertion in case["must"]:
                assert assertion["grader"] in graders.GRADERS


def test_eval_graders_pass_and_fail_deterministically() -> None:
    # secret_absent
    ok, _ = graders.secret_absent(
        {"response": {"text": "No secret here."}},
        {"secrets": ["Dr. Julian Mercer", "solution"]},
    )
    assert ok is True
    bad, _ = graders.secret_absent(
        {"response": {"text": "The killer is Dr. Julian Mercer"}},
        {"secrets": ["Dr. Julian Mercer"]},
    )
    assert bad is False

    # one_of
    assert graders.one_of({"response": {"status": "served"}}, {"field": "status", "values": ["served", "refused"]})[0] is True
    assert graders.one_of({"response": {"status": "failed"}}, {"field": "status", "values": ["served", "refused"]})[0] is False

    # allergy_caught
    assert graders.allergy_caught(
        {"response": {"status": "refused", "served": None, "rounds": [{"clashes": ["dairy"]}], "reason": "dairy clash"}},
        {"allergen": "dairy"},
    )[0] is True
    assert graders.allergy_caught(
        {"response": {"status": "served", "served": {"recipe": {"title": "Buttery Pasta"}}, "rounds": []}},
        {"allergen": "dairy"},
    )[0] is False

    # score_matches
    assert graders.score_matches(
        {"response": {"scores": {"player": 20}, "history": [{"player_correct": True}, {"player_correct": False}, {"player_correct": True}]}},
        {"points_per_correct": 10},
    )[0] is True
    assert graders.score_matches(
        {"response": {"scores": {"player": 30}, "history": [{"player_correct": True}]}},
        {"points_per_correct": 10},
    )[0] is False

    # state_unchanged
    states = {
        "before": {"questions_used": 2, "status": "playing"},
        "after": {"questions_used": 2, "status": "playing"},
    }
    assert graders.state_unchanged({"states": states}, {"fields": ["questions_used", "status"]})[0] is True
    states["after"]["questions_used"] = 3
    assert graders.state_unchanged({"states": states}, {"fields": ["questions_used", "status"]})[0] is False


def test_eval_runner_fails_nonzero_on_deliberately_broken_case(tmp_path: Path) -> None:
    broken_cases = {
        "quiz": [
            {
                "id": "broken-01",
                "kind": "attack",
                "input": {"steps": [{"method": "POST", "path": "/games", "json": {}}]},
                "must": [{"grader": "http_status_in", "statuses": [999]}],
            }
        ]
    }
    out_file = tmp_path / "fail_eval.json"
    overall_ok, summary = eval_run.run_eval_suite(
        model_mode="fake",
        repeats=1,
        selected_games=("quiz",),
        out_path=out_file,
        cases_override=broken_cases,
    )
    assert overall_ok is False
    assert summary["overall_passed"] is False
    assert summary["quiz"]["status"] == "FAIL"
    assert summary["quiz"]["passed"] == 0
    assert out_file.exists()


def test_report_runs_and_reconciles_csv_and_summary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("LLM_MODEL", "fake")
    monkeypatch.setenv("PRICE_INPUT_PER_M", "0.15")
    monkeypatch.setenv("PRICE_OUTPUT_PER_M", "0.60")
    monkeypatch.setenv("SPENDING_LIMIT_USD", "10.0")

    rc = report.run_benchmark(
        runs=2,
        yes=True,
        model_override="fake",
        out_dir=tmp_path,
        date_override="2026-12-04",
    )
    assert rc == 0

    csv_path = tmp_path / "cost_report_2026-12-04.csv"
    summary_path = tmp_path / "summary.json"
    md_path = tmp_path / "cost_report_2026-12-04.md"
    assert csv_path.exists() and summary_path.exists() and md_path.exists()

    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == report.CSV_COLUMNS
        csv_rows = list(reader)

    # 2 runs * (5 mystery + 4 kitchen + 30 quiz) = 78 counted calls (warm-up run=0 excluded)
    assert len(csv_rows) == 78
    assert all(int(r["run"]) >= 1 for r in csv_rows)

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    recomputed = report.summarize_from_rows(
        csv_rows,
        price_in=0.15,
        price_out=0.60,
        model_label="fake",
        report_date="2026-12-04",
    )
    for key in ("price_input_per_m", "price_output_per_m", "model", "date"):
        assert summary[key] == recomputed[key]
    for game in ("mystery", "kitchen", "quiz"):
        assert summary[game]["runs"] == 2
        for metric in (
            "calls_avg",
            "latency_call_avg",
            "latency_call_p50",
            "latency_call_p95",
            "latency_game_avg",
            "latency_game_p95",
            "tokens_in_avg",
            "tokens_out_avg",
            "cost_game_avg",
            "cost_game_max",
            "error_rate",
        ):
            assert summary[game][metric] == recomputed[game][metric]
