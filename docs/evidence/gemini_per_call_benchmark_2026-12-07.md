# AI Arcade — Gemini Per-Call Benchmark, partial (2026-12-07)

> **Supporting evidence, not the graded benchmark.** The graded benchmark is [reports/cost_report_2026-12-06.md](../../reports/cost_report_2026-12-06.md) (OpenAI, 20 runs per game). This run used the per-call recording added after that report. Midnight Mansion and Fridge Wars completed all 20 counted games with 0 errors, and every Fridge Wars row is a single CrewAI provider call (`pantry`, `recipe`, `nutrition`, `verdict`, 20 each). Quiz Showdown stopped after 5 counted games: the Gemini key is on the free tier, which allows 15 requests a minute and 500 a day, and a full Quiz benchmark alone needs about 630. Pauses between games and between Quiz rounds (`--pause-seconds 35 --round-pause-seconds 30`) are excluded from every measured time. Google charged nothing on the free tier; costs use the paid-tier prices (US$0.30 / US$2.50 per million tokens).

- **Model**: `gemini-3.5-flash-lite`
- **Configured Prices**: `$0.3000` / 1M input tokens, `$2.5000` / 1M output tokens
- **Raw Call Data**: [gemini_per_call_benchmark_2026-12-07.csv](gemini_per_call_benchmark_2026-12-07.csv) (`330` counted model calls across all games; warm-up `run=0` excluded)
- **Percentile Method**: Nearest-rank (`ordered[max(ceil(p/100 * N), 1) - 1]`); `latency_game_*` in `summary.json` is the sum of call `latency_s` per counted run (recomputable directly from CSV), while player-action wall-clock latencies capture full click-to-response HTTP duration.

> Every CSV row is one provider call. Fridge Wars rows are recorded per CrewAI agent call (`pantry`, `recipe`, `nutrition`, `verdict`, plus any CrewAI retry or converter call under the stage name). A stage row with `invalid_output` and zero tokens marks a crew attempt whose calls succeeded but whose output failed validation; it is counted in the error rate.

## 1. Per-Game Results

| Game | Runs | Calls (Avg / Max) | Call Latency Avg / p50 / p95 (s) | Action Latency p50 / p95 (s) | Game Wall Time Avg / p95 (s) | Avg Tokens (In / Out) | Cost Avg / Max ($) | Error / Retry Rate |
| --- | ---: | --- | --- | --- | --- | --- | --- | --- |
| **Mystery** | 20 | 5.00 / 5 | 0.5988 / 0.5646 / 0.7934 | 0.5443 / 0.8091 | 3.2051 / 3.8727 | 1145.2 / 206.1 | $0.000859 / $0.000986 | 0.00% / 0.00% |
| **Kitchen** | 20 | 4.00 / 4 | 0.8004 / 0.7765 / 1.1593 | 3.5186 / 3.7793 | 3.4554 / 3.7982 | 1689.9 / 554.8 | $0.001894 / $0.002049 | 0.00% / 0.00% |
| **Quiz** | 5 | 30.00 / 30 | 1.1632 / 1.0229 / 2.3734 | 0.9351 / 1.8830 | 10.5731 / 14.5584 | 7801.8 / 1325.2 | $0.005654 / $0.005827 | 0.00% / 0.00% |

## 2. Arcade Totals & Cost Projections (Equal 1/3 Mix)

| Metric | Value |
| --- | --- |
| Total counted model calls | 330 |
| Arcade call latency Mean / p50 / p95 (s) | 0.9042 / 0.8078 / 1.8153 |
| Total measured benchmark spend | $0.083318 |
| Blended cost per game (equal 1/3 mix) | $0.002802 |
| **Estimated cost per 100 games** | **$0.2802** |
| **Estimated cost per 1,000 games** | **$2.8020** |

## 3. Most Expensive Step & Cost/Latency Optimization

- **Most expensive step**. `kitchen/recipe` had the highest aggregate token cost at $0.015408.
- **Optimization to evaluate**. Shorten repeated Quiz panel instructions while preserving answer isolation and the same output format. Compare token counts and wall time in a separate run with the same model and game scenarios.
