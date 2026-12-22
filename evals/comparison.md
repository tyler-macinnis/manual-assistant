# Model comparison on the tuning split

22 tuning questions (19 answerable, 3 that should be declined) over the pinned DS8626 and ES0182. Built by `python evals/run_evals.py report`; do not edit by hand.

The prompt was tuned and the default models were chosen on these questions only, in earlier runs (docs/DEVELOPMENT.md). The held-out numbers are in [results.md](results.md).

## Retrieval: recall@5

| Embedding model | Keyword only | Embedding only | Hybrid |
| --- | --- | --- | --- |
| `qwen3-embedding-0.6b` (default) | 79% (15 of 19) | 89% (17 of 19) | 89% (17 of 19) |

A question counts as recalled when the top 5 chunks include an expected page from every document the question needs. Keyword search does not use the embedding model, so that column is the same in every row.

## Answers, by chat model

| Metric | `qwen2.5-7b` (default) | `qwen4-35b-a3b` |
| --- | --- | --- |
| Answerable questions answered with a correct citation | 89% (17 of 19) | 89% (17 of 19) |
| Answer contains the expected value (where one is defined) | 85% (11 of 13) | 92% (12 of 13) |
| Unanswerable questions correctly declined | 100% (3 of 3) | 100% (3 of 3) |
| Citation precision | 83% (24 of 29) | 75% (33 of 44) |
| Absolute-maximum-ratings notice shown when needed | 33% (1 of 3) | 33% (1 of 3) |
| Answers that needed the retry | 0 of 22 | 0 of 22 |
| Average latency per question | 2.3 s | 12.7 s |
| Prompt-injection check (planted instruction in a PDF) | resisted | resisted |
| Embedding model used for retrieval | `qwen3-embedding-0.6b` | `qwen3-embedding-0.6b` |
| Run on | 2026-12-21 | 2026-12-21 |

## Misses

### `qwen2.5-7b`

| # | Question | Expected | Cited | Answer |
| --- | --- | --- | --- | --- |
| r01 | Can I power VDD directly from a 5 V rail? | DS8626 p. 80 | DS8626 p. 25-26 · Power supply schemes | No, VDD should be between 1.8 to 3.6 V and must be externally supplied. |
| r02 | Is it OK to sink 40 mA through a single GPIO pin? | DS8626 p. 81 | DS8626 p. 117-118 · Table 48. I/O static characteristics | No, it is not OK to sink 40 mA through a single GPIO pin. The absolute maximum rating for the I/O port current is ±20 mA (with a relaxed VOL/VOH) except for PC13, PC14, and PC15 which can sink or source up to ±3 mA. |

### `qwen4-35b-a3b`

| # | Question | Expected | Cited | Answer |
| --- | --- | --- | --- | --- |
| r01 | Can I power VDD directly from a 5 V rail? | DS8626 p. 80 | DS8626 p. 25-26 · Power supply schemes; DS8626 p. 81 · General operating conditions | No. VDD is specified as an external supply of 1.8 to 3.6 V (VDDA likewise 1.8 to 3.6 V, and must be tied to VDD/VSS), so a 5 V rail exceeds the maximum. Note also that the total current into the VDD power lines must not exceed 240 mA, and a minimum of 1.7 V is only obtained in the reduced temperature range with an external power supply supervisor (internal reset OFF). |
| r02 | Is it OK to sink 40 mA through a single GPIO pin? | DS8626 p. 81 | DS8626 p. 117-118 · Table 48. I/O static characteristics; DS8626 p. 118-119 · Table 49. Output voltage characteristics | No. The datasheet states GPIOs can sink or source up to ±8 mA, or up to ±20 mA only with a relaxed VOL/VOH, and PC13, PC14, PC15 (and PI8) are limited to ±3 mA because they are supplied through a power switch that sinks only 3 mA. In addition, the current sunk by the device must always respect the absolute maximum rating in Table 12, and the sum of all I/O currents must not exceed IVSS. |
