# AI Arcade — Cost & Latency Benchmark (2026-12-06)

- **Model**: `gpt-6-luna`
- **Configured Prices**: `$0.1000` / 1M input tokens, `$0.5000` / 1M output tokens
- **Raw Call Data**: [cost_report_2026-12-06.csv](cost_report_2026-12-06.csv) (`793` counted model calls across all games; warm-up `run=0` excluded)
- **Percentile Method**: Nearest-rank (`ordered[max(ceil(p/100 * N), 1) - 1]`); `latency_game_*` in `summary.json` is the sum of call `latency_s` per counted run (recomputable directly from CSV), while player-action wall-clock latencies capture full click-to-response HTTP duration.

> CrewAI reports chef and nutritionist token usage together. The CSV records this as one stage, so Fridge Wars counts and per-call latencies include combined stages. The recorded token totals include both agents.

## 1. Per-Game Results

| Game | Runs | Calls (Avg / Max) | Call Latency Avg / p50 / p95 (s) | Action Latency p50 / p95 (s) | Game Wall Time Avg / p95 (s) | Avg Tokens (In / Out) | Cost Avg / Max ($) | Error / Retry Rate |
| --- | ---: | --- | --- | --- | --- | --- | --- | --- |
| **Mystery** | 20 | 5.00 / 5 | 1.5905 / 1.4740 / 2.5592 | 1.3310 / 2.6066 | 8.4157 / 9.0130 | 1089.7 / 501.4 | $0.000360 / $0.000406 | 0.00% / 0.00% |
| **Kitchen** | 20 | 4.65 / 7 | 5.4813 / 4.2395 / 9.9643 | 26.9903 / 40.2957 | 25.7966 / 40.3053 | 2593.4 / 2575.3 | $0.001547 / $0.002572 | 1.08% / 1.08% |
| **Quiz** | 20 | 30.00 / 30 | 2.5826 / 2.1113 / 4.0083 | 2.0418 / 3.2083 | 24.1009 / 38.9026 | 7878.6 / 2597.8 | $0.002087 / $0.002226 | 0.00% / 0.00% |

## 2. Arcade Totals & Cost Projections (Equal 1/3 Mix)

| Metric | Value |
| --- | --- |
| Total counted model calls | 793 |
| Arcade call latency Mean / p50 / p95 (s) | 2.7974 / 2.1304 / 6.9194 |
| Total measured benchmark spend | $0.079870 |
| Blended cost per game (equal 1/3 mix) | $0.001331 |
| **Estimated cost per 100 games** | **$0.1331** |
| **Estimated cost per 1,000 games** | **$1.3312** |

## 3. Most Expensive Step & Cost/Latency Optimization

- **Most expensive step**. `kitchen/recipe+nutrition` had the highest aggregate token cost at $0.019544.

### Measured optimization experiment

The production Quiz panel was tested with OpenAI GPT-6 Luna at medium and low reasoning effort. Both settings answered six identical fixed science questions. Each question ran through the same five Google ADK roles, with execution order alternating between settings. The panel received only the question and four options. The test checked the typed outputs, the fact checker, the host line, and all contestant picks against an answer key held outside the panel.

| Reasoning effort | Completed panels | Avg. output tokens per panel | Median panel wall time | Total metered cost | Correct contestant picks |
| --- | ---: | ---: | ---: | ---: | ---: |
| Medium | 6 | 434.00 | 2.072 s | $0.0020613 | 18/18 |
| Low | 6 | 369.17 | 2.041 s | $0.0018668 | 18/18 |

Low reasoning used 14.9% fewer output tokens and cost 9.4% less on this sample. Median wall time was similar. These six questions measure the panel only. The main report still reflects the standard game configuration and includes its question-writing and full game flows. [Raw comparison measurements](quiz_panel_comparison_2026-12-06.json)
