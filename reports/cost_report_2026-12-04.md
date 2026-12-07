# AI Arcade — Cost & Latency Benchmark (2026-12-04)

- **Model**: `fake`
- **Configured Prices**: `$0.0000` / 1M input tokens, `$0.0000` / 1M output tokens
- **Raw Call Data**: [cost_report_2026-12-04.csv](cost_report_2026-12-04.csv) (`780` counted model calls across all games; warm-up `run=0` excluded)
- **Percentile Method**: Nearest-rank (`ordered[max(ceil(p/100 * N), 1) - 1]`); `latency_game_*` in `summary.json` is the sum of call `latency_s` per counted run (recomputable directly from CSV), while player-action wall-clock latencies capture full click-to-response HTTP duration.

> [!NOTE]
> This report was generated in deterministic `fake` mode (`LLM_PROVIDER=fake`, `$0.00` spend) to verify pipeline math, cross-process SQLite WAL recording, and CSV-to-JSON reconciliation. Re-run `python report.py --runs 20` after setting real provider credentials and token pricing in `.env` for live cloud-model figures.

## 1. Per-Game Results

| Game | Runs | Calls (Avg / Max) | Call Latency Avg / p50 / p95 (s) | Action Latency p50 / p95 (s) | Game Latency Avg / p95 (s) | Avg Tokens (In / Out) | Cost Avg / Max ($) | Error / Retry Rate |
| --- | ---: | --- | --- | --- | --- | --- | --- | --- |
| **Mystery** | 20 | 5.00 / 5 | 0.0000 / 0.0000 / 0.0000 | 0.0203 / 0.0334 | 0.0002 / 0.0010 | 773.0 / 85.0 | $0.000000 / $0.000000 | 0.00% / 0.00% |
| **Kitchen** | 20 | 4.00 / 4 | 0.0000 / 0.0000 / 0.0000 | 0.0820 / 0.1283 | 0.0002 / 0.0010 | 76.0 / 97.0 | $0.000000 / $0.000000 | 0.00% / 0.00% |
| **Quiz** | 20 | 30.00 / 30 | 0.0001 / 0.0000 / 0.0006 | 0.0450 / 0.1089 | 0.0020 / 0.0033 | 920.0 / 331.0 | $0.000000 / $0.000000 | 0.00% / 0.00% |

## 2. Arcade Totals & Cost Projections (Equal 1/3 Mix)

| Metric | Value |
| --- | --- |
| Total counted model calls | 780 |
| Arcade call latency Mean / p50 / p95 (s) | 0.0001 / 0.0000 / 0.0006 |
| Total measured benchmark spend | $0.000000 |
| Blended cost per game (equal 1/3 mix) | $0.000000 |
| **Estimated cost per 100 games** | **$0.0000** |
| **Estimated cost per 1,000 games** | **$0.0000** |

## 3. Most Expensive Step & Cost/Latency Optimization

- **Most expensive game / step**: **Quiz Showdown** accounts for **30 model calls per 5-round game** (1 `question_writer` + 5 parallel panel members × 5 rounds), compared to 5 calls in Mystery (3 interrogations + 1 room atmosphere + 1 case-file synthesis) and 4 calls in Kitchen (pantry + recipe + nutrition + verdict).
- **Optimization leveraged & next step**: Quiz panel evaluation already fans out all 5 independent panel roles (`fact_checker`, `host`, `rookie`, `professor`, `joker`) concurrently inside Google ADK's `ParallelAgent`, keeping per-round action latency bounded to ~1x single-call RTT instead of ~5x sequential. To reduce Quiz token spend further in real-model mode without hurting question quality, route the 5 lightweight panel personas (`rookie`, `professor`, `joker`, `fact_checker`, `host`) to a lower-cost mini/flash tier while reserving the higher-capability model for `question_writer`, then re-run `python report.py --runs 20` to measure before-vs-after savings.
