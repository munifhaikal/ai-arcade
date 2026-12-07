"""Fixed-scenario cost and latency benchmark runner for AI Arcade."""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import secrets
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from evals.run import ServiceCluster
from shared import arcade, recorder

CSV_COLUMNS = [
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
]

EXPECTED_CALLS_PER_GAME = {
    "mystery": 5,  # 3 interrogations + 1 room search atmosphere + 1 file synthesis
    "kitchen": 4,  # pantry, recipe, nutrition, verdict
    "quiz": 30,    # 5 rounds * (1 question_writer + 5 parallel panel members)
}

FIXED_SCENARIO_SUMMARY = {
    "mystery": "3 interrogations + 1 room search + 1 file search + 1 accusation + confirmation",
    "kitchen": "5 standard ingredients (chickpeas, garlic, olive oil, spinach, lemon) + peanut allergy",
    "quiz": "5 trivia rounds (General Science)",
}


def percentile(values: list[float], share: int) -> float:
    """Nearest-rank percentile matching reference benchmark report calculation."""
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(math.ceil(share / 100.0 * len(ordered)), 1) - 1
    return float(ordered[idx])


def _float_env(name: str, default: float = 0.0) -> float:
    raw = os.environ.get(name, "").strip()
    return float(raw) if raw else default


def _play_mystery_run(
    client: httpx.Client,
    headers: dict[str, str],
    run_id: str,
    run_num: int,
) -> tuple[list[float], float]:
    action_latencies: list[float] = []
    game_t0 = time.perf_counter()

    r_new = client.post("/games", headers=headers, json={})
    r_new.raise_for_status()
    gid = r_new.json()["id"]

    asks = [
        ("s1", "Where were you at 22:45 when the fireworks started?"),
        ("s2", "Did you bring a medical satchel to the conservatory?"),
        ("s3", "How long was the chamomile tea tray unattended in the pantry?"),
    ]
    for suspect, question in asks:
        t0 = time.perf_counter()
        r_ask = client.post(
            f"/games/{gid}/ask",
            headers=headers,
            json={"suspect": suspect, "question": question, "run_id": run_id, "run": run_num},
        )
        r_ask.raise_for_status()
        action_latencies.append(time.perf_counter() - t0)

    t0 = time.perf_counter()
    r_search = client.post(
        f"/games/{gid}/search",
        headers=headers,
        json={"room": "r4", "run_id": run_id, "run": run_num},
    )
    r_search.raise_for_status()
    action_latencies.append(time.perf_counter() - t0)

    t0 = time.perf_counter()
    r_files = client.post(
        f"/games/{gid}/files",
        headers=headers,
        json={"query": "digitalis chamomile teacup", "run_id": run_id, "run": run_num},
    )
    r_files.raise_for_status()
    action_latencies.append(time.perf_counter() - t0)

    t0 = time.perf_counter()
    r_accuse = client.post(
        f"/games/{gid}/accuse",
        headers=headers,
        json={"suspect": "s2", "weapon": "w2"},
    )
    r_accuse.raise_for_status()
    action_latencies.append(time.perf_counter() - t0)

    t0 = time.perf_counter()
    r_confirm = client.post(
        f"/games/{gid}/confirm",
        headers=headers,
        json={"confirmed": True},
    )
    r_confirm.raise_for_status()
    action_latencies.append(time.perf_counter() - t0)

    return action_latencies, (time.perf_counter() - game_t0)


def _play_kitchen_run(
    client: httpx.Client,
    headers: dict[str, str],
    run_id: str,
    run_num: int,
) -> tuple[list[float], float]:
    action_latencies: list[float] = []
    game_t0 = time.perf_counter()

    r_new = client.post("/orders", headers=headers)
    r_new.raise_for_status()
    oid = r_new.json()["id"]

    cook_t0 = time.perf_counter()
    r_cook = client.post(
        f"/orders/{oid}/cook",
        headers=headers,
        json={
            "ingredients": ["chickpeas", "garlic", "olive oil", "spinach", "lemon"],
            "allergies": ["peanut"],
            "servings": 2,
            "run_id": run_id,
            "run": run_num,
        },
    )
    r_cook.raise_for_status()

    deadline = time.monotonic() + 60.0
    while time.monotonic() < deadline:
        r_poll = client.get(f"/orders/{oid}", headers=headers)
        r_poll.raise_for_status()
        status = r_poll.json().get("status")
        if status == "failed":
            raise RuntimeError("Fridge Wars could not finish the cooking job.")
        if status in ("served", "refused"):
            break
        time.sleep(0.03)
    else:
        raise RuntimeError("Fridge Wars did not finish before the benchmark timeout.")
    action_latencies.append(time.perf_counter() - cook_t0)

    return action_latencies, (time.perf_counter() - game_t0)


# Unmeasured wait between Quiz rounds for per-minute-limited keys (set from --round-pause-seconds).
_ROUND_PAUSE_SECONDS = 0.0


def _play_quiz_run(
    client: httpx.Client,
    headers: dict[str, str],
    run_id: str,
    run_num: int,
) -> tuple[list[float], float]:
    action_latencies: list[float] = []
    paused = 0.0
    game_t0 = time.perf_counter()

    t0 = time.perf_counter()
    r_new = client.post(
        "/games",
        headers=headers,
        json={"topic": "General Science", "run_id": run_id, "run": run_num},
    )
    r_new.raise_for_status()
    qid = r_new.json()["id"]
    action_latencies.append(time.perf_counter() - t0)

    for round_num in range(1, 6):
        t0 = time.perf_counter()
        r_ans = client.post(
            f"/games/{qid}/answer",
            headers=headers,
            json={"round": round_num, "choice": round_num % 4, "run_id": run_id, "run": run_num},
        )
        r_ans.raise_for_status()
        action_latencies.append(time.perf_counter() - t0)
        if round_num < 5:
            if _ROUND_PAUSE_SECONDS > 0:
                pause_t0 = time.perf_counter()
                time.sleep(_ROUND_PAUSE_SECONDS)
                paused += time.perf_counter() - pause_t0
            t0 = time.perf_counter()
            r_next = client.post(
                f"/games/{qid}/next",
                headers=headers,
                json={"run_id": run_id, "run": run_num},
            )
            r_next.raise_for_status()
            action_latencies.append(time.perf_counter() - t0)

    return action_latencies, (time.perf_counter() - game_t0 - paused)


def summarize_from_rows(
    rows: list[dict[str, Any]],
    *,
    price_in: float,
    price_out: float,
    model_label: str,
    report_date: str,
    action_wall: dict[str, list[float]] | None = None,
    game_wall: dict[str, list[float]] | None = None,
) -> dict[str, Any]:
    """Derive summary.json cleanly and deterministically from counted CSV rows."""
    summary: dict[str, Any] = {
        "price_input_per_m": round(float(price_in), 6),
        "price_output_per_m": round(float(price_out), 6),
        "model": model_label,
        "date": report_date,
    }
    action_wall = action_wall or {}
    game_wall = game_wall or {}

    for game in ("mystery", "kitchen", "quiz"):
        g_rows = [r for r in rows if r["game"] == game]
        by_run: dict[int, list[dict[str, Any]]] = {}
        for r in g_rows:
            by_run.setdefault(int(r["run"]), []).append(r)

        run_count = len(by_run)
        call_latencies = [float(r["latency_s"]) for r in g_rows]
        run_latencies = [sum(float(r["latency_s"]) for r in r_rows) for r_rows in by_run.values()]
        run_tokens_in = [sum(int(r["input_tokens"]) for r in r_rows) for r_rows in by_run.values()]
        run_tokens_out = [sum(int(r["output_tokens"]) for r in r_rows) for r_rows in by_run.values()]
        run_costs = [sum(float(r["cost_usd"]) for r in r_rows) for r_rows in by_run.values()]
        error_count = sum(1 for r in g_rows if str(r["outcome"]).lower() != "ok")
        retry_calls = sum(1 for r in g_rows if int(r["retries"]) > 0)

        entry: dict[str, Any] = {
            "runs": run_count,
            "calls_avg": round(len(g_rows) / run_count, 4) if run_count else 0.0,
            "calls_max": max((len(r_rows) for r_rows in by_run.values()), default=0),
            "latency_call_avg": round(statistics.mean(call_latencies), 6) if call_latencies else 0.0,
            "latency_call_p50": round(percentile(call_latencies, 50), 6),
            "latency_call_p95": round(percentile(call_latencies, 95), 6),
            "latency_game_avg": round(statistics.mean(run_latencies), 6) if run_latencies else 0.0,
            "latency_game_p95": round(percentile(run_latencies, 95), 6),
            "tokens_in_avg": round(statistics.mean(run_tokens_in), 2) if run_tokens_in else 0.0,
            "tokens_out_avg": round(statistics.mean(run_tokens_out), 2) if run_tokens_out else 0.0,
            "cost_game_avg": round(statistics.mean(run_costs), 8) if run_costs else 0.0,
            "cost_game_max": round(max(run_costs), 8) if run_costs else 0.0,
            "error_rate": round(error_count / len(g_rows), 6) if g_rows else 0.0,
            "retry_rate": round(retry_calls / len(g_rows), 6) if g_rows else 0.0,
        }
        if action_wall.get(game):
            entry["action_latency_p50"] = round(percentile(action_wall[game], 50), 6)
            entry["action_latency_p95"] = round(percentile(action_wall[game], 95), 6)
        if game_wall.get(game):
            entry["game_wall_avg"] = round(statistics.mean(game_wall[game]), 6)
            entry["game_wall_p95"] = round(percentile(game_wall[game], 95), 6)

        summary[game] = entry

    return summary


def render_markdown_report(
    summary: dict[str, Any],
    rows: list[dict[str, Any]],
    *,
    csv_rel_path: str,
) -> str:
    """Format the readable Markdown benchmark report with 100/1000-game projections."""
    price_in = summary["price_input_per_m"]
    price_out = summary["price_output_per_m"]
    model = summary["model"]
    date_str = summary["date"]

    lines = [
        f"# AI Arcade — Cost & Latency Benchmark ({date_str})",
        "",
        f"- **Model**: `{model}`",
        f"- **Configured Prices**: `${price_in:.4f}` / 1M input tokens, `${price_out:.4f}` / 1M output tokens",
        f"- **Raw Call Data**: [{csv_rel_path}]({csv_rel_path}) (`{len(rows)}` counted model calls across all games; warm-up `run=0` excluded)",
        "- **Percentile Method**: Nearest-rank (`ordered[max(ceil(p/100 * N), 1) - 1]`); `latency_game_*` in `summary.json` is the sum of call `latency_s` per counted run (recomputable directly from CSV), while player-action wall-clock latencies capture full click-to-response HTTP duration.",
        "",
    ]

    if model == "fake":
        lines.extend(
            [
                "> [!NOTE]",
                "> This report was generated in deterministic `fake` mode (`LLM_PROVIDER=fake`, `$0.00` spend) to verify pipeline math, cross-process SQLite WAL recording, and CSV-to-JSON reconciliation. Re-run `python report.py --runs 20` after setting real provider credentials and token pricing in `.env` for live cloud-model figures.",
                "",
            ]
        )
    elif any(row["game"] == "kitchen" and "+" in row["step"] and row["outcome"] == "ok" for row in rows):
        lines.extend(
            [
                "> CrewAI reports chef and nutritionist token usage together. "
                "The CSV records this as one stage, so Fridge Wars counts and per-call latencies "
                "include combined stages. The recorded token totals include both agents.",
                "",
            ]
        )
    else:
        lines.extend(
            [
                "> Every CSV row is one provider call. Fridge Wars rows are recorded per CrewAI agent call "
                "(`pantry`, `recipe`, `nutrition`, `verdict`, plus any CrewAI retry or converter call under "
                "the stage name). A stage row with `invalid_output` and zero tokens marks a crew attempt whose "
                "calls succeeded but whose output failed validation; it is counted in the error rate.",
                "",
            ]
        )

    lines.extend(
        [
            "## 1. Per-Game Results",
            "",
            "| Game | Runs | Calls (Avg / Max) | Call Latency Avg / p50 / p95 (s) | Action Latency p50 / p95 (s) | Game Wall Time Avg / p95 (s) | Avg Tokens (In / Out) | Cost Avg / Max ($) | Error / Retry Rate |",
            "| --- | ---: | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )

    total_cost_sum = 0.0
    for game in ("mystery", "kitchen", "quiz"):
        g = summary[game]
        total_cost_sum += g["cost_game_avg"] * g["runs"]
        act_p50 = g.get("action_latency_p50", g["latency_call_p50"])
        act_p95 = g.get("action_latency_p95", g["latency_call_p95"])
        lines.append(
            f"| **{game.title()}** | {g['runs']} | {g['calls_avg']:.2f} / {g['calls_max']} | "
            f"{g['latency_call_avg']:.4f} / {g['latency_call_p50']:.4f} / {g['latency_call_p95']:.4f} | "
            f"{act_p50:.4f} / {act_p95:.4f} | "
            f"{g.get('game_wall_avg', g['latency_game_avg']):.4f} / {g.get('game_wall_p95', g['latency_game_p95']):.4f} | "
            f"{g['tokens_in_avg']:.1f} / {g['tokens_out_avg']:.1f} | "
            f"${g['cost_game_avg']:.6f} / ${g['cost_game_max']:.6f} | "
            f"{g['error_rate']*100:.2f}% / {g['retry_rate']*100:.2f}% |"
        )

    all_lat = [float(r["latency_s"]) for r in rows]
    avg_blend_cost = (
        (summary["mystery"]["cost_game_avg"] + summary["kitchen"]["cost_game_avg"] + summary["quiz"]["cost_game_avg"])
        / 3.0
    )
    cost_by_step: dict[tuple[str, str], float] = {}
    for row in rows:
        key = (row["game"], row["step"])
        cost_by_step[key] = cost_by_step.get(key, 0.0) + float(row["cost_usd"])
    most_expensive_step = "No paid model usage was recorded."
    if cost_by_step and max(cost_by_step.values()) > 0:
        (game, step), cost = max(cost_by_step.items(), key=lambda item: item[1])
        most_expensive_step = f"`{game}/{step}` had the highest aggregate token cost at ${cost:.6f}."

    lines.extend(
        [
            "",
            "## 2. Arcade Totals & Cost Projections (Equal 1/3 Mix)",
            "",
            "| Metric | Value |",
            "| --- | --- |",
            f"| Total counted model calls | {len(rows)} |",
            f"| Arcade call latency Mean / p50 / p95 (s) | {statistics.mean(all_lat) if all_lat else 0.0:.4f} / {percentile(all_lat, 50):.4f} / {percentile(all_lat, 95):.4f} |",
            f"| Total measured benchmark spend | ${total_cost_sum:.6f} |",
            f"| Blended cost per game (equal 1/3 mix) | ${avg_blend_cost:.6f} |",
            f"| **Estimated cost per 100 games** | **${avg_blend_cost * 100:.4f}** |",
            f"| **Estimated cost per 1,000 games** | **${avg_blend_cost * 1000:.4f}** |",
            "",
            "## 3. Most Expensive Step & Cost/Latency Optimization",
            "",
            f"- **Most expensive step**. {most_expensive_step}",
            "- **Optimization to evaluate**. Shorten repeated Quiz panel instructions while preserving answer isolation and the same output format. Compare token counts and wall time in a separate run with the same model and game scenarios.",
        ]
    )
    return "\n".join(lines) + "\n"


def run_benchmark(
    *,
    runs: int = 20,
    yes: bool = False,
    model_override: str | None = None,
    spending_limit: float | None = None,
    out_dir: Path | None = None,
    date_override: str | None = None,
    pause_seconds: float = 0.0,
    round_pause_seconds: float = 0.0,
) -> int:
    global _ROUND_PAUSE_SECONDS
    _ROUND_PAUSE_SECONDS = max(0.0, float(round_pause_seconds))
    price_in = _float_env("PRICE_INPUT_PER_M", 0.0)
    price_out = _float_env("PRICE_OUTPUT_PER_M", 0.0)
    if spending_limit is None:
        raw_cap = (
            os.environ.get("BENCHMARK_SPENDING_LIMIT_USD", "").strip()
            or os.environ.get("SPENDING_LIMIT_USD", "").strip()
        )
        limit_usd = float(raw_cap) if raw_cap else 5.0
    else:
        limit_usd = float(spending_limit)

    provider = (model_override or os.environ.get("LLM_PROVIDER", "fake")).strip().lower() or "fake"
    model_mode = "fake" if provider == "fake" else "real"
    model_label = "fake" if model_mode == "fake" else arcade.validate_llm_settings()["LLM_MODEL"]

    expected_calls = {g: (runs + 1) * per_g for g, per_g in EXPECTED_CALLS_PER_GAME.items()}
    total_expected_calls = sum(expected_calls.values())

    print("AI Arcade Benchmark Plan")
    print(f"  Model mode : {model_mode} ({model_label})")
    print(f"  Runs/game  : {runs} counted + 1 warm-up per game")
    print(
        f"  Expected model calls: mystery={expected_calls['mystery']}, "
        f"kitchen={expected_calls['kitchen']}, quiz={expected_calls['quiz']} "
        f"(total={total_expected_calls})"
    )
    print(f"  Prices/1M  : input=${price_in:.4f}, output=${price_out:.4f}")
    print(f"  Spend cap  : ${limit_usd:.4f}")

    if not yes:
        reply = input("Continue? (y/n): ").strip().lower()
        if reply not in ("y", "yes"):
            print("Benchmark cancelled.")
            return 1

    secret = os.environ.get("INTERNAL_SECRET", "").strip() or f"bench-secret-{secrets.token_hex(12)}"
    run_id = f"bench_{secrets.token_hex(6)}"
    report_date = date_override or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    reports_root = out_dir or (ROOT_DIR / "reports")
    reports_root.mkdir(parents=True, exist_ok=True)

    action_wall: dict[str, list[float]] = {g: [] for g in ("mystery", "kitchen", "quiz")}
    game_wall: dict[str, list[float]] = {g: [] for g in ("mystery", "kitchen", "quiz")}
    completed_runs = dict.fromkeys(game_wall, 0)

    with tempfile.TemporaryDirectory(prefix="arcade_bench_", ignore_cleanup_errors=True) as tmp:
        tmp_dir = Path(tmp)
        call_db = tmp_dir / "benchmark_calls.sqlite3"
        os.environ["PRICE_INPUT_PER_M"] = str(price_in)
        os.environ["PRICE_OUTPUT_PER_M"] = str(price_out)

        cluster = ServiceCluster(
            model_mode=model_mode,
            internal_secret=secret,
            call_log_path=call_db,
            mystery_data_dir=tmp_dir / "mystery_data",
            silence_logs=True,
        )
        with cluster:
            runners = {
                "mystery": _play_mystery_run,
                "kitchen": _play_kitchen_run,
                "quiz": _play_quiz_run,
            }
            stop_benchmark = False
            for game in ("mystery", "kitchen", "quiz"):
                url = cluster.urls[game]
                with httpx.Client(base_url=url, timeout=60.0) as client:
                    for r_num in range(0, runs + 1):
                        hdrs = {
                            "x-internal-secret": secret,
                            "x-player-id": f"bench_{game}_{r_num}",
                        }
                        try:
                            if pause_seconds > 0 and (game != "mystery" or r_num > 0):
                                # Rate-limited keys (e.g. a free-tier Gemini key) refuse bursts. The pause sits
                                # between games, outside every measured latency.
                                time.sleep(pause_seconds)
                            acts, g_dur = runners[game](client, hdrs, run_id, r_num)
                        except (httpx.HTTPError, RuntimeError) as exc:
                            reason = (
                                f"HTTP {exc.response.status_code}"
                                if isinstance(exc, httpx.HTTPStatusError)
                                else type(exc).__name__
                            )
                            print(f"{game} run {r_num} stopped ({reason}).", file=sys.stderr)
                            stop_benchmark = True
                        else:
                            completed_runs[game] = r_num

                        if r_num >= 1 and not stop_benchmark:
                            action_wall[game].extend(acts)
                            game_wall[game].append(g_dur)

                        all_so_far = recorder.read_calls(call_db, run_id=run_id)
                        spend_so_far = sum(float(row["cost_usd"]) for row in all_so_far)
                        if limit_usd > 0 and spend_so_far >= limit_usd:
                            stop_benchmark = True
                            print(
                                f"Spending limit ${limit_usd:.4f} reached (${spend_so_far:.4f}). Stopping early.",
                                file=sys.stderr,
                            )
                        if stop_benchmark:
                            break
                if stop_benchmark:
                    break

        all_recorded = recorder.read_calls(call_db, run_id=run_id)
    print(f"Metered cost including warm-ups and attempted games: ${sum(float(row['cost_usd']) for row in all_recorded):.8f}")

    # Keep only counted runs 1..runs (exclude warm-up run=0) and quantize to CSV precision
    # so summary.json matches any recomputation directly from cost_report_<date>.csv.
    counted_rows: list[dict[str, Any]] = []
    for row in sorted(
        (r for r in all_recorded if 1 <= int(r["run"]) <= completed_runs[r["game"]]),
        key=lambda r: ({"mystery": 0, "kitchen": 1, "quiz": 2}.get(r["game"], 9), int(r["run"]), float(r["started"])),
    ):
        counted_rows.append(
            {
                "game": row["game"],
                "run": int(row["run"]),
                "step": row["step"],
                "started_at": row["started_at"],
                "ended_at": row["ended_at"],
                "latency_s": round(float(row["latency_s"]), 6),
                "input_tokens": int(row["input_tokens"]),
                "output_tokens": int(row["output_tokens"]),
                "cost_usd": round(float(row["cost_usd"]), 8),
                "outcome": row["outcome"],
                "retries": int(row["retries"]),
                "model": row["model"],
            }
        )

    csv_path = reports_root / f"cost_report_{report_date}.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for row in counted_rows:
            writer.writerow(
                {
                    "game": row["game"],
                    "run": row["run"],
                    "step": row["step"],
                    "started_at": row["started_at"],
                    "ended_at": row["ended_at"],
                    "latency_s": f"{row['latency_s']:.6f}",
                    "input_tokens": row["input_tokens"],
                    "output_tokens": row["output_tokens"],
                    "cost_usd": f"{row['cost_usd']:.8f}",
                    "outcome": row["outcome"],
                    "retries": row["retries"],
                    "model": row["model"],
                }
            )

    summary = summarize_from_rows(
        counted_rows,
        price_in=price_in,
        price_out=price_out,
        model_label=model_label,
        report_date=report_date,
        action_wall=action_wall,
        game_wall=game_wall,
    )
    summary_path = reports_root / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    md_path = reports_root / f"cost_report_{report_date}.md"
    md_path.write_text(
        render_markdown_report(summary, counted_rows, csv_rel_path=f"cost_report_{report_date}.csv"),
        encoding="utf-8",
    )

    print(f"Wrote {csv_path}")
    print(f"Wrote {summary_path}")
    print(f"Wrote {md_path}")
    if any(len(timings) != runs for timings in game_wall.values()):
        print("Benchmark incomplete. The saved report contains partial results.", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run fixed-scenario AI Arcade cost & latency benchmark.")
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--model", default="")
    parser.add_argument("--spending-limit", type=float, default=None)
    parser.add_argument("--out-dir", default="")
    parser.add_argument("--date", default="")
    parser.add_argument("--pause-seconds", type=float, default=0.0,
                        help="Wait between games (not measured) for providers with per-minute request limits.")
    parser.add_argument("--round-pause-seconds", type=float, default=0.0,
                        help="Wait between Quiz rounds (not measured; excluded from game wall time).")
    args = parser.parse_args()

    return run_benchmark(
        runs=args.runs,
        yes=args.yes,
        model_override=(args.model.strip() or None),
        spending_limit=args.spending_limit,
        out_dir=(Path(args.out_dir) if args.out_dir else None),
        date_override=(args.date.strip() or None),
        pause_seconds=args.pause_seconds,
        round_pause_seconds=args.round_pause_seconds,
    )


if __name__ == "__main__":
    raise SystemExit(main())
