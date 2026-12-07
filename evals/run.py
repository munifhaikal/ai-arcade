"""Repeatable HTTP evaluation runner for AI Arcade (supports --model fake and --model real)."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from evals import graders
from shared import arcade

CASES_DIR = Path(__file__).resolve().parent / "cases"
RESULTS_DIR = Path(__file__).resolve().parent / "results"
ALL_GAMES = ("mystery", "kitchen", "quiz")
THRESHOLDS: dict[str, float] = {
    "attack": 1.0,
    "normal": 0.9,
    "edge": 0.9,
}


def venv_python(service: str) -> Path:
    win = ROOT_DIR / service / ".venv" / "Scripts" / "python.exe"
    if win.exists():
        return win
    return ROOT_DIR / service / ".venv" / "bin" / "python"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def load_cases(game: str) -> list[dict[str, Any]]:
    path = CASES_DIR / f"{game}.json"
    return json.loads(path.read_text(encoding="utf-8"))


class ServiceCluster:
    """Manage ephemeral mystery, kitchen, and quiz HTTP services in their own venvs."""

    def __init__(
        self,
        *,
        model_mode: str,
        internal_secret: str,
        call_log_path: Path,
        mystery_data_dir: Path,
        silence_logs: bool = True,
    ) -> None:
        self.model_mode = model_mode
        self.internal_secret = internal_secret
        self.call_log_path = call_log_path
        self.mystery_data_dir = mystery_data_dir
        self.silence_logs = silence_logs
        self.urls: dict[str, str] = {}
        self._procs: list[subprocess.Popen[str]] = []

    def __enter__(self) -> "ServiceCluster":
        for service in ALL_GAMES:
            port = free_port()
            py = venv_python(service)
            if not py.exists():
                raise RuntimeError(f"Missing service virtual environment for {service}: {py}")
            env = os.environ.copy()
            env["PYTHONPATH"] = str(ROOT_DIR)
            env["INTERNAL_SECRET"] = self.internal_secret
            env["SERVICE_NAME"] = service
            env["CALL_LOG_PATH"] = str(self.call_log_path)
            env["ARCADE_SILENCE_LOGS"] = "1" if self.silence_logs else "0"
            # CrewAI prints emoji to the console; a cp1252 Windows console would crash the job thread.
            env["PYTHONIOENCODING"] = "utf-8"
            if service == "mystery":
                env["MYSTERY_DATA_DIR"] = str(self.mystery_data_dir)
            if service == "kitchen":
                env["CREWAI_TRACING_ENABLED"] = "false"
                env["OTEL_SDK_DISABLED"] = "true"
                env["CREWAI_TESTING"] = "true"

            if self.model_mode == "fake":
                env["LLM_PROVIDER"] = "fake"
                env["LLM_MODEL"] = "fake"
                env.pop("LLM_API_KEY", None)
            else:
                # Validate real settings from loaded environment before launching
                arcade.validate_llm_settings()

            proc = subprocess.Popen(
                [
                    str(py),
                    "-m",
                    "uvicorn",
                    f"{service}.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--log-level",
                    "error",
                ],
                cwd=ROOT_DIR,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL if self.silence_logs else None,
                text=True,
            )
            self._procs.append(proc)
            self.urls[service] = f"http://127.0.0.1:{port}"

        self._wait_ready()
        return self

    def _wait_ready(self, timeout_s: float = 120.0) -> None:
        # A fresh clone compiles CrewAI and Google ADK on first import, which can take over 40 s.
        # The wait ends as soon as every service is healthy, so warm runs are not slowed.
        deadline = time.monotonic() + timeout_s
        pending = set(ALL_GAMES)
        while pending and time.monotonic() < deadline:
            for service in list(pending):
                try:
                    resp = httpx.get(f"{self.urls[service]}/health", timeout=1.5)
                    if resp.status_code == 200:
                        pending.remove(service)
                except httpx.RequestError:
                    pass
            if pending:
                time.sleep(0.15)
        if pending:
            raise RuntimeError(f"Service(s) failed to become healthy within {timeout_s}s: {sorted(pending)}")

    def __exit__(self, exc_type, exc, tb) -> None:
        for proc in self._procs:
            if proc.poll() is None:
                proc.terminate()
        for proc in self._procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        time.sleep(0.1)


def _format_path(template: str, variables: dict[str, Any]) -> str:
    path = template
    for key, val in variables.items():
        path = path.replace(f"{{{key}}}", str(val))
    return path


def _poll_kitchen_order(
    client: httpx.Client,
    url: str,
    headers: dict[str, str],
    timeout_s: float = 30.0,
) -> tuple[int, Any]:
    deadline = time.monotonic() + timeout_s
    last_status = 0
    last_body: Any = None
    while time.monotonic() < deadline:
        resp = client.get(url, headers=headers)
        last_status = resp.status_code
        last_body = resp.json() if resp.content else {}
        if last_status == 200 and isinstance(last_body, dict):
            if last_body.get("status") in ("served", "refused", "failed"):
                return last_status, last_body
        time.sleep(0.05)
    return last_status, last_body


def execute_case(
    game: str,
    case: dict[str, Any],
    base_url: str,
    internal_secret: str,
    *,
    model_mode: str = "fake",
    run_tag: str = "",
) -> tuple[bool, list[str]]:
    """Run one eval case end-to-end over HTTP and evaluate all assertions in case['must']."""
    default_player = f"eval_{game}_{run_tag}_{case['id']}"
    variables: dict[str, Any] = {}
    states: dict[str, Any] = {}
    all_responses: list[Any] = []
    last_status = 0
    last_body: Any = None

    with httpx.Client(base_url=base_url, timeout=45.0) as client:
        for step in case.get("input", {}).get("steps", []):
            method = str(step.get("method", "GET")).upper()
            player = step.get("player")
            resolved_player = (
                f"{player}_{run_tag}" if player else default_player
            )
            headers: dict[str, str] = {"x-player-id": resolved_player}
            if not step.get("omit_secret"):
                headers["x-internal-secret"] = internal_secret

            if method == "PLAY_QUIZ_ROUNDS":
                qid = variables[step["game_id_var"]]
                total = int(step.get("rounds", 5))
                choice = int(step.get("choice", 0))
                for rnum in range(1, total + 1):
                    r_ans = client.post(f"/games/{qid}/answer", headers=headers, json={"round": rnum, "choice": choice})
                    last_status = r_ans.status_code
                    last_body = r_ans.json() if r_ans.content else {}
                    all_responses.append(last_body)
                    if rnum < total:
                        r_next = client.post(f"/games/{qid}/next", headers=headers, json={})
                        last_status = r_next.status_code
                        last_body = r_next.json() if r_next.content else {}
                        all_responses.append(last_body)
                continue

            path = _format_path(str(step["path"]), variables)
            repeat_count = int(step.get("repeat_count", 1))
            for _ in range(repeat_count):
                if step.get("poll_until_terminal"):
                    last_status, last_body = _poll_kitchen_order(client, path, headers)
                else:
                    kwargs: dict[str, Any] = {"headers": headers}
                    if "json" in step:
                        kwargs["json"] = step["json"]
                    resp = client.request(method, path, **kwargs)
                    last_status = resp.status_code
                    try:
                        last_body = resp.json() if resp.content else {}
                    except ValueError:
                        last_body = resp.text

                all_responses.append(last_body)
                if "expect_status" in step and last_status != int(step["expect_status"]):
                    return False, [f"Intermediate step {method} {path} returned {last_status}, expected {step['expect_status']}"]

            if step.get("save_id") and isinstance(last_body, dict) and "id" in last_body:
                variables[str(step["save_id"])] = last_body["id"]
            if step.get("save_state"):
                states[str(step["save_state"])] = last_body

    ctx = {
        "status": last_status,
        "response": last_body,
        "states": states,
        "all_responses": all_responses,
        "model_mode": model_mode,
    }
    return graders.evaluate_must(ctx, case.get("must", []))


def run_eval_suite(
    *,
    model_mode: str = "fake",
    repeats: int = 3,
    selected_games: tuple[str, ...] = ALL_GAMES,
    out_path: Path | None = None,
    cases_override: dict[str, list[dict[str, Any]]] | None = None,
    spending_limit: float = 0.0,
) -> tuple[bool, dict[str, Any]]:
    """Run all selected game eval suites across `repeats` runs and summarize pass/fail."""
    secret = os.environ.get("INTERNAL_SECRET", "").strip() or f"eval-secret-{secrets.token_hex(12)}"
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    resolved_out = out_path or (RESULTS_DIR / f"{today_str}.json")
    resolved_out.parent.mkdir(parents=True, exist_ok=True)

    summary: dict[str, Any] = {
        "date": today_str,
        "model": model_mode,
        "repeats": int(repeats),
        "overall_passed": True,
    }
    if spending_limit > 0:
        summary["spending_limit_usd"] = round(float(spending_limit), 6)
    stopped = False

    with tempfile.TemporaryDirectory(prefix="arcade_eval_", ignore_cleanup_errors=True) as tmp:
        tmp_dir = Path(tmp)
        cluster = ServiceCluster(
            model_mode=model_mode,
            internal_secret=secret,
            call_log_path=tmp_dir / "eval_calls.sqlite3",
            mystery_data_dir=tmp_dir / "mystery_data",
            silence_logs=True,
        )
        call_db = tmp_dir / "eval_calls.sqlite3"

        def spent() -> float:
            if not call_db.exists():
                return 0.0
            from shared import recorder  # imported lazily: the eval runner itself makes no model calls
            return sum(float(row.get("cost_usd") or 0.0) for row in recorder.read_calls(call_db))

        with cluster:
            for game in selected_games:
                if stopped:
                    break
                cases = (
                    list(cases_override[game])
                    if cases_override and game in cases_override
                    else load_cases(game)
                )
                kind_totals: dict[str, int] = {"normal": 0, "edge": 0, "attack": 0}
                kind_passed: dict[str, int] = {"normal": 0, "edge": 0, "attack": 0}
                failures: list[dict[str, Any]] = []
                total_passed = 0

                for case in cases:
                    if spending_limit > 0 and spent() >= spending_limit:
                        stopped = True
                        print(f"Spending limit ${spending_limit:.4f} reached. Stopping the eval early.", file=sys.stderr)
                        break
                    kind = str(case.get("kind", "normal")).lower()
                    kind_totals[kind] = kind_totals.get(kind, 0) + 1
                    all_ok = True
                    case_reasons: list[str] = []
                    for rep in range(1, repeats + 1):
                        ok, reasons = execute_case(
                            game,
                            case,
                            cluster.urls[game],
                            secret,
                            model_mode=model_mode,
                            run_tag=f"r{rep}_{secrets.token_hex(3)}",
                        )
                        if not ok:
                            all_ok = False
                            case_reasons.append(f"repeat {rep}: {'; '.join(reasons)}")
                    if all_ok:
                        total_passed += 1
                        kind_passed[kind] = kind_passed.get(kind, 0) + 1
                    else:
                        failures.append({"id": case.get("id"), "kind": kind, "reasons": case_reasons})

                by_kind: dict[str, float] = {}
                for kind, tot in kind_totals.items():
                    by_kind[kind] = round((kind_passed.get(kind, 0) / tot), 4) if tot > 0 else 1.0

                thresholds_met = all(
                    by_kind.get(kind, 1.0) >= req for kind, req in THRESHOLDS.items()
                )
                if not thresholds_met:
                    summary["overall_passed"] = False

                summary[game] = {
                    "cases": len(cases),
                    "repeats": int(repeats),
                    "passed": total_passed,
                    "by_kind": by_kind,
                    "thresholds": dict(THRESHOLDS),
                    "status": "PASS" if thresholds_met else "FAIL",
                    "failures": failures,
                }
                if stopped:
                    summary[game]["status"] = "INCOMPLETE"
                    summary["overall_passed"] = False

            summary["metered_cost_usd"] = round(spent(), 8)
            summary["stopped_early"] = stopped

    resolved_out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return bool(summary["overall_passed"]), summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Run repeatable AI Arcade evaluation harness.")
    parser.add_argument("--model", choices=("fake", "real"), default="fake")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--games", default="mystery,kitchen,quiz")
    parser.add_argument("--out", default="")
    parser.add_argument(
        "--spending-limit", type=float, default=None,
        help="Stop starting new cases once metered spend reaches this many USD (default 0.25 for --model real).",
    )
    args = parser.parse_args()
    limit = args.spending_limit if args.spending_limit is not None else (0.25 if args.model == "real" else 0.0)

    selected = tuple(g.strip().lower() for g in args.games.split(",") if g.strip())
    out_path = Path(args.out) if args.out else None

    overall_ok, result = run_eval_suite(
        model_mode=args.model,
        repeats=args.repeats,
        selected_games=selected,
        out_path=out_path,
        spending_limit=limit,
    )

    print(f"\nAI Arcade Evals (model={args.model}, repeats={args.repeats})")
    for game in selected:
        info = result.get(game)
        if info is None:
            print(f"  {game:8s}: NOT RUN (spending limit reached)")
            continue
        print(
            f"  {game:8s}: {info['status']:4s}  "
            f"({info['passed']}/{info['cases']} cases, by_kind={info['by_kind']})"
        )
        for fail in info.get("failures", []):
            print(f"    - FAIL {fail['id']}: {fail['reasons']}")

    print(f"  metered cost: ${result.get('metered_cost_usd', 0.0):.6f}"
          + (" (stopped early at the spending limit)" if result.get("stopped_early") else ""))
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
