"""Phase 1 shared foundation and cross-process recording tests."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from shared import arcade, fake_model, recorder

ROOT_DIR = Path(__file__).resolve().parent.parent


def _venv_python(service: str) -> Path:
    win = ROOT_DIR / service / ".venv" / "Scripts" / "python.exe"
    if win.exists():
        return win
    return ROOT_DIR / service / ".venv" / "bin" / "python"


def test_fake_replies_for_all_three_games_without_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("LLM_MODEL", "fake")
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    assert arcade.is_fake() is True
    cfg = arcade.validate_llm_settings()
    assert cfg["LLM_PROVIDER"] == "fake"

    mystery_text = fake_model.fake_reply("mystery")
    assert isinstance(mystery_text, str) and len(mystery_text) > 10

    kitchen_data = json.loads(fake_model.fake_reply("kitchen"))
    assert isinstance(kitchen_data["title"], str) and kitchen_data["title"]
    assert isinstance(kitchen_data["ingredients"], list) and len(kitchen_data["ingredients"]) >= 1
    assert isinstance(kitchen_data["steps"], list) and len(kitchen_data["steps"]) >= 1

    quiz_data = json.loads(fake_model.fake_reply("quiz"))
    assert isinstance(quiz_data["choice"], int) and 0 <= quiz_data["choice"] <= 3
    assert isinstance(quiz_data["reason"], str) and quiz_data["reason"]

    pantry = json.loads(fake_model.fake_reply("kitchen", step="pantry"))
    assert "usable" in pantry and "rejected" in pantry

    question = json.loads(fake_model.fake_reply("quiz", step="question"))
    assert len(question["options"]) == 4
    assert 0 <= question["correct"] <= 3


def test_missing_required_setting_raises_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        arcade.setting("JWT_SECRET")


def test_real_mode_missing_settings_fail_clearly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    for field in ("OPENAI_MODEL", "OPENAI_API_KEY", "GEMINI_MODEL", "GEMINI_API_KEY"):
        monkeypatch.delenv(field, raising=False)

    assert arcade.is_fake() is False
    with pytest.raises(RuntimeError) as exc_info:
        arcade.validate_llm_settings()
    message = str(exc_info.value)
    assert "LLM_MODEL" in message
    assert "LLM_API_KEY" in message


def test_model_profiles_keep_provider_credentials_separate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PLAYER_MODE", raising=False)
    monkeypatch.setenv("OPENAI_MODEL", "openai-example")
    monkeypatch.setenv("OPENAI_API_KEY", "openai-unit-test")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-example")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-unit-test")
    monkeypatch.setenv("LLM_API_KEY", "legacy-unit-test")
    monkeypatch.setenv("LLM_BASE_URL", "https://example.com/v1")

    for provider, model in (("openai", "openai"), ("google", "gemini"), ("gemini", "gemini")):
        monkeypatch.setenv("LLM_PROVIDER", provider)
        selected = arcade.validate_llm_settings()
        assert selected["LLM_MODEL"] == f"{model}-example"
        assert selected["LLM_API_KEY"] == f"{model}-unit-test"
        assert selected["LLM_BASE_URL"] == ""

    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        arcade.validate_llm_settings()

    monkeypatch.setenv("LLM_PROVIDER", "fake")
    assert arcade.llm_settings() == {
        "LLM_PROVIDER": "fake", "LLM_MODEL": "fake", "LLM_API_KEY": "", "LLM_BASE_URL": "",
    }


def test_recorder_captures_attempt_and_injectable_sink(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRICE_INPUT_PER_M", "0.50")
    monkeypatch.setenv("PRICE_OUTPUT_PER_M", "2.00")
    monkeypatch.delenv("CALL_LOG_PATH", raising=False)

    captured: list[dict] = []
    recorder.clear_calls()
    recorder.set_sink(captured.append)
    try:
        started = time.time() - 0.25
        entry = recorder.record(
            "kitchen",
            "cook",
            started,
            1000,
            500,
            "fake",
            outcome="ok",
            retries=0,
            run=1,
            run_id="run-unit-01",
            request_id="req_abc123",
            player_id="TQ-UNIT01",
            service="kitchen",
        )

        assert len(recorder.CALLS) == 1
        assert len(captured) == 1
        assert captured[0] == entry

        required_csv_fields = {
            "game",
            "run",
            "step",
            "started_at",
            "ended_at",
            "latency_s",
            "input_tokens",
            "output_tokens",
            "cost_usd",
            "outcome",
            "retries",
            "model",
        }
        assert required_csv_fields.issubset(entry.keys())
        expected_cost = (1000 * 0.50 + 500 * 2.00) / 1_000_000.0
        assert entry["cost_usd"] == pytest.approx(expected_cost)
        assert entry["run_id"] == "run-unit-01"
        assert entry["request_id"] == "req_abc123"
        assert entry["player_id"] == "TQ-UNIT01"
    finally:
        recorder.set_sink(None)
        recorder.clear_calls()


def test_cross_process_recording_across_separate_service_venvs(tmp_path: Path) -> None:
    db_path = tmp_path / "calls.sqlite3"
    child_code = (
        "import json, sys, time\n"
        "from shared import fake_model, recorder\n"
        "game = sys.argv[1]\n"
        "reply = fake_model.fake_reply(game)\n"
        "assert reply\n"
        "t0 = time.time() - 0.05\n"
        "recorder.record(\n"
        "    game,\n"
        "    f'{game}_step',\n"
        "    t0,\n"
        "    120,\n"
        "    45,\n"
        "    'fake',\n"
        "    outcome='ok',\n"
        "    retries=0,\n"
        "    run=1,\n"
        "    run_id='run-phase1-proof',\n"
        "    request_id=f'req_{game}',\n"
        "    player_id='TQ-PROOF',\n"
        "    service=game,\n"
        ")\n"
        "if game == 'mystery':\n"
        "    recorder.record(\n"
        "        game,\n"
        "        'noise_step',\n"
        "        t0,\n"
        "        10,\n"
        "        5,\n"
        "        'fake',\n"
        "        run=2,\n"
        "        run_id='run-noise',\n"
        "        service=game,\n"
        "    )\n"
    )

    procs: list[tuple[str, subprocess.Popen[str]]] = []
    for game in ("mystery", "kitchen", "quiz"):
        py = _venv_python(game)
        assert py.exists(), f"Missing venv python for {game}: {py}"
        env = os.environ.copy()
        env["CALL_LOG_PATH"] = str(db_path)
        env["PYTHONPATH"] = str(ROOT_DIR)
        env["PRICE_INPUT_PER_M"] = "0.10"
        env["PRICE_OUTPUT_PER_M"] = "0.40"
        proc = subprocess.Popen(
            [str(py), "-c", child_code, game],
            cwd=ROOT_DIR,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        procs.append((game, proc))

    for game, proc in procs:
        stdout, stderr = proc.communicate(timeout=30)
        assert proc.returncode == 0, f"{game} subprocess failed: {stderr}\n{stdout}"

    proof_rows = recorder.read_calls(db_path, run_id="run-phase1-proof")
    assert len(proof_rows) == 3
    assert {row["game"] for row in proof_rows} == {"mystery", "kitchen", "quiz"}

    for row in proof_rows:
        assert row["started_at"]
        assert row["ended_at"]
        assert row["latency_s"] >= 0.0
        assert row["input_tokens"] == 120
        assert row["output_tokens"] == 45
        assert row["cost_usd"] == pytest.approx((120 * 0.10 + 45 * 0.40) / 1_000_000.0)
        assert row["outcome"] == "ok"
        assert row["retries"] == 0
        assert row["model"] == "fake"

    noise_rows = recorder.read_calls(db_path, run_id="run-noise")
    assert len(noise_rows) == 1
    assert noise_rows[0]["step"] == "noise_step"

    quiz_rows = recorder.read_calls(db_path, run_id="run-phase1-proof", game="quiz")
    assert len(quiz_rows) == 1
    assert quiz_rows[0]["service"] == "quiz"


def test_env_example_has_empty_values_and_dotenv_is_gitignored() -> None:
    env_example = ROOT_DIR / ".env.example"
    assert env_example.is_file()

    keys: set[str] = set()
    for raw_line in env_example.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        assert "=" in line, f"Malformed .env.example line: {raw_line}"
        key, value = line.split("=", 1)
        assert value == "", f"Expected empty value in .env.example for {key}"
        keys.add(key)

    for required in (
        "LLM_PROVIDER",
        "LLM_MODEL",
        "LLM_API_KEY",
        "JWT_SECRET",
        "INTERNAL_SECRET",
        "DATABASE_URL",
        "REDIS_URL",
        "CALL_LOG_PATH",
        "PRICE_INPUT_PER_M",
        "PRICE_OUTPUT_PER_M",
    ):
        assert required in keys

    proc = subprocess.run(
        ["git", "check-ignore", ".env"],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f".env is not ignored by git: {proc.stderr}"
