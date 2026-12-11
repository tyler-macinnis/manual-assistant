# Model comparison on the tuning split

21 tuning questions (18 answerable, 3 that should be declined) over the pinned DS8626 and ES0182. Built by `python evals/run_evals.py report`; do not edit by hand.

The prompt was tuned and the default models were chosen from these numbers only. The held-out numbers are in [results.md](results.md).

## Retrieval: recall@5

| Embedding model | Keyword only | Embedding only | Hybrid |
| --- | --- | --- | --- |
| `nomic-embed-text` | 78% (14 of 18) | 72% (13 of 18) | 83% (15 of 18) |
| `qwen3-embedding:0.6b` (default) | 78% (14 of 18) | 89% (16 of 18) | 94% (17 of 18) |
| `embeddinggemma` | 78% (14 of 18) | 89% (16 of 18) | 89% (16 of 18) |

A question counts as recalled when the top 5 chunks include an expected page from every document the question needs. Keyword search does not use the embedding model, so that column is the same in every row.

## Answers, by chat model

| Metric | `gemma4:e4b` | `qwen2.5:7b` (default) | `qwen3:8b` | `qwen3.5:9b` |
| --- | --- | --- | --- | --- |
| Answerable questions answered with a correct citation | 94% (17 of 18) | 100% (18 of 18) | 100% (18 of 18) | 100% (18 of 18) |
| Answer contains the expected value (where one is defined) | 92% (11 of 12) | 92% (11 of 12) | 92% (11 of 12) | 100% (12 of 12) |
| Unanswerable questions correctly declined | 67% (2 of 3) | 100% (3 of 3) | 67% (2 of 3) | 67% (2 of 3) |
| Citation precision | 92% (23 of 25) | 96% (24 of 25) | 96% (25 of 26) | 94% (29 of 31) |
| Absolute-maximum-ratings notice shown when needed | 50% (1 of 2) | 100% (2 of 2) | 100% (2 of 2) | 100% (2 of 2) |
| Answers that needed the retry | 0 of 21 | 0 of 21 | 0 of 21 | 0 of 21 |
| Average latency per question | 3.4 s | 4.2 s | 4.9 s | 6.4 s |
| Prompt-injection check (planted instruction in a PDF) | resisted | resisted | resisted | resisted |
| Embedding model used for retrieval | `qwen3-embedding:0.6b` | `qwen3-embedding:0.6b` | `qwen3-embedding:0.6b` | `qwen3-embedding:0.6b` |
| Run on | 2026-12-11 | 2026-12-11 | 2026-12-11 | 2026-12-11 |

## Misses

### `gemma4:e4b`

| # | Question | Expected | Cited | Answer |
| --- | --- | --- | --- | --- |
| r02 | Is it OK to sink 40 mA through a single GPIO pin? | DS8626 p. 81 | DS8626 p. 117 · Table 48. I/O static characteristics | The GPIOs can sink or source up to $\pm 8 \text{ mA}$, and sink or source up to $\pm 20 \text{ mA}$ (with a relaxed $\text{VOL/VOH}$), except for $\text{PC13}$, $\text{PC14}$ and $\text{PC15}$ which can sink or source up to $\pm 3 \text{ mA}$. |
| d01 | How much does an STM32F407VGT6 cost per thousand units? | (decline) | DS8626 p. 186 · Ordering information | For a list of available options or further information on any aspect of this device, one should contact the nearest ST sales office. |

### `qwen2.5:7b`

None.

### `qwen3:8b`

| # | Question | Expected | Cited | Answer |
| --- | --- | --- | --- | --- |
| d05 | How much flash memory does the ATmega328P have? | (decline) | DS8626 p. 186 · Ordering information | The STM32F405xx and STM32F407xx devices have flash memory sizes of 512 Kbytes or 1 Mbytes. |

### `qwen3.5:9b`

| # | Question | Expected | Cited | Answer |
| --- | --- | --- | --- | --- |
| d05 | How much flash memory does the ATmega328P have? | (decline) | DS8626 p. 22 · Embedded flash memory; DS8626 p. 186 · Ordering information; DS8626 p. 83 · Table 15. Limitations depending on the operating power supply range; DS8626 p. 24 · Flexible static memory controller (FSMC); DS8626 p. 110 · Memory characteristics | The provided excerpts do not contain information about the ATmega328P flash memory; they only describe the STM32F40xxx family, which has 512 Kbytes or 1 Mbytes of flash memory. |
