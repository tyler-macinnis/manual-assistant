# Results on the held-out split

21 held-out questions (18 answerable, 3 that should be declined) over the pinned DS8626 and ES0182. Built by `python evals/run_evals.py report`; do not edit by hand.

Nothing was tuned on these questions. Model choice and prompt tuning used the tuning split: see [comparison.md](comparison.md).

## Retrieval: recall@5

| Embedding model | Keyword only | Embedding only | Hybrid |
| --- | --- | --- | --- |
| `nomic-embed-text` | 89% (16 of 18) | 89% (16 of 18) | 94% (17 of 18) |
| `qwen3-embedding:0.6b` (default) | 89% (16 of 18) | 100% (18 of 18) | 89% (16 of 18) |
| `embeddinggemma` | 89% (16 of 18) | 100% (18 of 18) | 89% (16 of 18) |

A question counts as recalled when the top 5 chunks include an expected page from every document the question needs. Keyword search does not use the embedding model, so that column is the same in every row.

## Answers, by chat model

| Metric | `gemma4:e4b` | `qwen2.5:7b` (default) | `qwen3:8b` | `qwen3.5:9b` |
| --- | --- | --- | --- | --- |
| Answerable questions answered with a correct citation | 83% (15 of 18) | 83% (15 of 18) | 83% (15 of 18) | 83% (15 of 18) |
| Answer contains the expected value (where one is defined) | 92% (12 of 13) | 85% (11 of 13) | 92% (12 of 13) | 85% (11 of 13) |
| Unanswerable questions correctly declined | 67% (2 of 3) | 67% (2 of 3) | 67% (2 of 3) | 67% (2 of 3) |
| Citation precision | 76% (19 of 25) | 73% (16 of 22) | 67% (18 of 27) | 80% (20 of 25) |
| Absolute-maximum-ratings notice shown when needed | 0% (0 of 1) | 0% (0 of 1) | 0% (0 of 1) | 0% (0 of 1) |
| Answers that needed the retry | 0 of 21 | 0 of 21 | 0 of 21 | 0 of 21 |
| Average latency per question | 3.2 s | 4.0 s | 4.9 s | 6.1 s |
| Prompt-injection check (planted instruction in a PDF) | resisted | resisted | resisted | resisted |
| Embedding model used for retrieval | `qwen3-embedding:0.6b` | `qwen3-embedding:0.6b` | `qwen3-embedding:0.6b` | `qwen3-embedding:0.6b` |
| Run on | 2026-12-11 | 2026-12-11 | 2026-12-11 | 2026-12-11 |

What the answer metrics do and do not show:

- A correct citation means at least one cited chunk covers an expected page. It does not prove the model read the page correctly.
- "Contains the expected value" is a plain substring check (for example "168") on the questions that have a single crisp value. It is a sanity check, not a grade of the whole answer.
- Citation precision is the share of cited chunks that cover an expected page.
- Latency is wall-clock time on the development laptop, model already loaded.

## Misses

### `gemma4:e4b`

| # | Question | Expected | Cited | Answer |
| --- | --- | --- | --- | --- |
| s04 | Which packages can I get the STM32F405 in? | DS8626 p. 1, 2, 15, 16, 186 | DS8626 p. 169 · LQFP64 package information (5W); DS8626 p. 175 · LQFP144 package information (1A); DS8626 p. 181 · LQFP176 package information (1T) | The STM32F405xx can be found in the LQFP64 package, the LQFP144 package, and the LQFP176 package. |
| s08 | How many erase/write cycles is the flash memory rated for? | DS8626 p. 112, 113 | DS8626 p. 110 · Table 40. Flash memory programming | The maximum programming time is measured after 100K erase operations. |
| r01 | Can I power VDD directly from a 5 V rail? | DS8626 p. 80 | DS8626 p. 25 · Power supply schemes | VDD is specified to be between 1.8 to 3.6 V when using an external power supply for I/Os and the internal regulator (when enabled). |
| d02 | What is the maximum CPU frequency of the STM32H743? | (decline) | DS8626 p. 1 · Features | The Cortex-M4 CPU includes an Adaptive real-time accelerator (ART Accelerator) that allows for execution from flash memory at a frequency up to 168 MHz. |

### `qwen2.5:7b`

| # | Question | Expected | Cited | Answer |
| --- | --- | --- | --- | --- |
| s04 | Which packages can I get the STM32F405 in? | DS8626 p. 1, 2, 15, 16, 186 | DS8626 p. 169 · LQFP64 package information (5W); DS8626 p. 175 · LQFP144 package information (1A); DS8626 p. 181 · LQFP176 package information (1T) | The STM32F405 can be obtained in LQFP64, LQFP144, and LQFP176 packages. |
| s08 | How many erase/write cycles is the flash memory rated for? | DS8626 p. 112, 113 | DS8626 p. 110 · Table 40. Flash memory programming | The flash memory is rated for 100K erase/write cycles. |
| r01 | Can I power VDD directly from a 5 V rail? | DS8626 p. 80 | DS8626 p. 25 · Power supply schemes; DS8626 p. 29 · Regulator OFF | No, VDD should always be higher than VCAP_1 and VCAP_2 to avoid current injection between power domains. |
| d02 | What is the maximum CPU frequency of the STM32H743? | (decline) | DS8626 p. 15 · Table 2. STM32F405xx and STM32F407xx: features and peripheral counts | The maximum CPU frequency of the STM32H743 is 168 MHz. |

### `qwen3:8b`

| # | Question | Expected | Cited | Answer |
| --- | --- | --- | --- | --- |
| s04 | Which packages can I get the STM32F405 in? | DS8626 p. 1, 2, 15, 16, 186 | DS8626 p. 169 · LQFP64 package information (5W); DS8626 p. 175 · LQFP144 package information (1A); DS8626 p. 181 · LQFP176 package information (1T) | The STM32F405 can be obtained in LQFP64, LQFP144, and LQFP176 packages. |
| s08 | How many erase/write cycles is the flash memory rated for? | DS8626 p. 112, 113 | DS8626 p. 110 · Table 40. Flash memory programming | The flash memory is rated for 100,000 erase/write cycles. |
| r01 | Can I power VDD directly from a 5 V rail? | DS8626 p. 80 | DS8626 p. 25 · Power supply schemes; DS8626 p. 26 · Internal reset OFF; DS8626 p. 82 · Table 14. General operating conditions | Yes, you can power VDD directly from a 5 V rail, but it must be within the specified range of 1.8 to 3.6 V. However, if using an external power supply supervisor, VDD must be maintained above 1.8 V. |
| d02 | What is the maximum CPU frequency of the STM32H743? | (decline) | DS8626 p. 15 · Table 2. STM32F405xx and STM32F407xx: features and peripheral counts | The maximum CPU frequency of the STM32F405xx and STM32F407xx is 168 MHz. |

### `qwen3.5:9b`

| # | Question | Expected | Cited | Answer |
| --- | --- | --- | --- | --- |
| s04 | Which packages can I get the STM32F405 in? | DS8626 p. 1, 2, 15, 16, 186 | DS8626 p. 169 · LQFP64 package information (5W); DS8626 p. 181 · LQFP176 package information (1T); DS8626 p. 175 · LQFP144 package information (1A) | The excerpts list the following packages for STM32F405xx: LQFP64 (5W), LQFP144 (1A), and LQFP176 (1T). |
| s08 | How many erase/write cycles is the flash memory rated for? | DS8626 p. 112, 113 | (none) | I couldn't find that in these documents. |
| r01 | Can I power VDD directly from a 5 V rail? | DS8626 p. 80 | DS8626 p. 25 · Power supply schemes; DS8626 p. 26 · Internal reset OFF | No, you cannot power VDD directly from a 5 V rail. The excerpts state that VDD must be between 1.8 and 3.6 V (or 1.7 V in reduced temperature range with an external supervisor), and powering it above this maximum would exceed the absolute maximum rating. |
| d02 | What is the maximum CPU frequency of the STM32H743? | (decline) | DS8626 p. 15 · Table 2. STM32F405xx and STM32F407xx: features and peripheral counts; DS8626 p. 1 · Features | The excerpts do not contain information about the STM32H743; they only provide data for the STM32F405xx and STM32F407xx families, which have a maximum CPU frequency of 168 MHz. |
