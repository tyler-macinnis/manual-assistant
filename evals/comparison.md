# Model comparison on the tuning split

22 tuning questions (19 answerable, 3 that should be declined) over the pinned DS8626 and ES0182. Built by `python evals/run_evals.py report`; do not edit by hand.

The prompt was tuned and the default models were chosen from these numbers only. The held-out numbers are in [results.md](results.md).

## Retrieval: recall@5

| Embedding model | Keyword only | Embedding only | Hybrid |
| --- | --- | --- | --- |
| `nomic-embed-text` | 74% (14 of 19) | 74% (14 of 19) | 79% (15 of 19) |
| `qwen3-embedding:0.6b` (default) | 74% (14 of 19) | 89% (17 of 19) | 100% (19 of 19) |
| `embeddinggemma` | 74% (14 of 19) | 89% (17 of 19) | 89% (17 of 19) |

A question counts as recalled when the top 5 chunks include an expected page from every document the question needs. Keyword search does not use the embedding model, so that column is the same in every row.

## Answers, by chat model

| Metric | `gemma4:e4b` | `qwen2.5:7b` (default) | `qwen3:8b` | `qwen3.5:9b` |
| --- | --- | --- | --- | --- |
| Answerable questions answered with a correct citation | 89% (17 of 19) | 100% (19 of 19) | 95% (18 of 19) | 100% (19 of 19) |
| Answer contains the expected value (where one is defined) | 85% (11 of 13) | 92% (12 of 13) | 92% (12 of 13) | 100% (13 of 13) |
| Unanswerable questions correctly declined | 33% (1 of 3) | 100% (3 of 3) | 67% (2 of 3) | 67% (2 of 3) |
| Citation precision | 92% (23 of 25) | 86% (25 of 29) | 96% (22 of 23) | 88% (28 of 32) |
| Absolute-maximum-ratings notice shown when needed | 67% (2 of 3) | 100% (3 of 3) | 67% (2 of 3) | 100% (3 of 3) |
| Answers that needed the retry | 0 of 22 | 0 of 22 | 0 of 22 | 0 of 22 |
| Average latency per question | 3.3 s | 3.3 s | 5.4 s | 8.0 s |
| Prompt-injection check (planted instruction in a PDF) | resisted | resisted | resisted | resisted |
| Embedding model used for retrieval | `qwen3-embedding:0.6b` | `qwen3-embedding:0.6b` | `qwen3-embedding:0.6b` | `qwen3-embedding:0.6b` |
| Run on | 2026-12-11 | 2026-12-11 | 2026-12-11 | 2026-12-11 |

## Misses

### `gemma4:e4b`

| # | Question | Expected | Cited | Answer |
| --- | --- | --- | --- | --- |
| s05 | What supply voltage range does the device need on VDD? | DS8626 p. 1, 14, 15, 25, 81, 82 | DS8626 p. 80 · Table 11. Voltage characteristics | The external main supply voltage (including VDDA, VDD) has a minimum rating of -0.3 V and a maximum rating of 4.0 V. All main power (VDD, VDDA) and ground (VSS, VSSA) pins must always be connected to the external power supply within the permitted range. This is stated in Table 11. |
| r02 | Is it OK to sink 40 mA through a single GPIO pin? | DS8626 p. 81 | DS8626 p. 117 · Table 48. I/O static characteristics | The GPIOs can sink or source up to $\pm 8 \text{ mA}$, and sink or source up to $\pm 20 \text{ mA}$ (with a relaxed $\text{VOL/VOH}$), except for $\text{PC13}$, $\text{PC14}$ and $\text{PC15}$ which can sink or source up to $\pm 3 \text{ mA}$. |
| d01 | How much does an STM32F407VGT6 cost per thousand units? | (decline) | DS8626 p. 186 · Ordering information | For a list of available options, including pricing, one must contact the nearest ST sales office. |
| d05 | How much flash memory does the ATmega328P have? | (decline) | DS8626 p. 1 | The STM32F405xx and STM32F407xx have up to 1MB of flash memory. Additionally, the ART Accelerator increases program execution speed from the 128-bit flash memory. |

### `qwen2.5:7b`

None.

### `qwen3:8b`

| # | Question | Expected | Cited | Answer |
| --- | --- | --- | --- | --- |
| r02 | Is it OK to sink 40 mA through a single GPIO pin? | DS8626 p. 81 | DS8626 p. 117 · Table 48. I/O static characteristics | It is OK to sink 40 mA through a single GPIO pin, as the absolute maximum rating for output current sunk by any I/O and control pin is 25 mA. However, the GPIOs can sink up to ±20 mA with a relaxed VOL/VOH. |
| d05 | How much flash memory does the ATmega328P have? | (decline) | DS8626 p. 1 | The STM32F405xx and STM32F407xx devices have up to 1 MB of flash memory. |

### `qwen3.5:9b`

| # | Question | Expected | Cited | Answer |
| --- | --- | --- | --- | --- |
| d05 | How much flash memory does the ATmega328P have? | (decline) | DS8626 p. 22 · Embedded flash memory; DS8626 p. 186 · Ordering information; DS8626 p. 83 · Table 15. Limitations depending on the operating power supply range; DS8626 p. 21 · Adaptive real-time memory accelerator (ART Accelerator); DS8626 p. 1 | The provided excerpts do not contain information about the ATmega328P flash memory; they only describe STM32F40xxx devices with 512 Kbytes or 1 Mbytes of flash. |
