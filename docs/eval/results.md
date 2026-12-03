# DriftGate Evaluation Report (`make eval`)

- **Generated:** `2026-12-03T08:25:39.303268+00:00`
- **Environment:** `Windows-10-10.0.26200-SP0` · Python `3.11.16` · CPUs `16`
- **Note:** 'off' runs real Cartographer heuristics + subprocess verifier. 'cassette' uses constrained deterministic Author fixtures (offline). 'live' calls groq/openai/gpt-oss-120b with up to 3 Verifier->Author critique iterations.

## Scenario Matrix (S1–S9)

| Mode | Scenario | Healed | LLM-Free | Escalated | False Pos | Regressions | Avg ms |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| off | S1 | 3/3 | 3 | 0 | 0 | 0 | 608.7 |
| off | S2 | 0/3 | 0 | 3 | 0 | 0 | 0.0 |
| off | S3 | 0/3 | 0 | 3 | 0 | 0 | 567.0 |
| off | S4 | 0/3 | 0 | 3 | 0 | 0 | 0.0 |
| off | S5 | 3/3 | 3 | 0 | 0 | 0 | 577.7 |
| off | S6 | 0/3 | 0 | 0 | 0 | 0 | 0.0 |
| off | S7 | 3/3 | 3 | 0 | 0 | 0 | 505.3 |
| off | S8 | 3/3 | 3 | 0 | 0 | 0 | 562.0 |
| off | S9 | 0/3 | 0 | 0 | 0 | 0 | 5.3 |
| cassette | S1 | 3/3 | 3 | 0 | 0 | 0 | 634.7 |
| cassette | S2 | 3/3 | 0 | 0 | 0 | 0 | 807.0 |
| cassette | S3 | 0/3 | 0 | 3 | 0 | 0 | 718.3 |
| cassette | S4 | 3/3 | 0 | 0 | 0 | 0 | 608.7 |
| cassette | S5 | 3/3 | 3 | 0 | 0 | 0 | 619.7 |
| cassette | S6 | 0/3 | 0 | 0 | 0 | 0 | 0.0 |
| cassette | S7 | 3/3 | 3 | 0 | 0 | 0 | 791.0 |
| cassette | S8 | 3/3 | 3 | 0 | 0 | 0 | 750.0 |
| cassette | S9 | 0/3 | 0 | 0 | 0 | 0 | 0.0 |
| live | S1 | 3/3 | 3 | 0 | 0 | 0 | 656.0 |
| live | S2 | 3/3 | 0 | 0 | 0 | 0 | 2380.0 |
| live | S3 | 0/3 | 0 | 3 | 0 | 0 | 505.0 |
| live | S4 | 3/3 | 0 | 0 | 0 | 0 | 6244.3 |
| live | S5 | 3/3 | 3 | 0 | 0 | 0 | 801.7 |
| live | S6 | 0/3 | 0 | 0 | 0 | 0 | 0.0 |
| live | S7 | 3/3 | 3 | 0 | 0 | 0 | 494.0 |
| live | S8 | 3/3 | 3 | 0 | 0 | 0 | 499.7 |
| live | S9 | 0/3 | 0 | 0 | 0 | 0 | 0.0 |

## Verifier Mutation Suite (M1–M9)

| Mutant | Description | Caught |
| :--- | :--- | :---: |
| M1 | Required field sourced from literal | PASS |
| M2 | Wrong sibling path | PASS |
| M3 | Wrong unit multiplier | PASS |
| M4 | Drops old v1 fallback | PASS |
| M5 | Two fields share one source path | PASS |
| M6 | Wrong epoch scale | PASS |
| M7 | Timeout kill | PASS |
| M8 | Unconsumed source leaf tracked by V10 | PASS |
| M9 | Rendered code diverges (V11) | PASS |
