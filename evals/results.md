# Results on the held-out split

21 held-out questions (18 answerable, 3 that should be declined) over the pinned DS8626 and ES0182. Built by `python evals/run_evals.py report`; do not edit by hand.

Nothing was tuned on these questions. Model choice and prompt tuning used the tuning split: see [comparison.md](comparison.md).

## Retrieval: recall@5

| Embedding model | Keyword only | Embedding only | Hybrid |
| --- | --- | --- | --- |
| `qwen3-embedding-0.6b` (default) | 94% (17 of 18) | 94% (17 of 18) | 100% (18 of 18) |

A question counts as recalled when the top 5 chunks include an expected page from every document the question needs. Keyword search does not use the embedding model, so that column is the same in every row.

## Answers, by chat model

| Metric | `qwen2.5-7b` (default) | `qwen4-35b-a3b` |
| --- | --- | --- |
| Answerable questions answered with a correct citation | 94% (17 of 18) | 94% (17 of 18) |
| Answer contains the expected value (where one is defined) | 85% (11 of 13) | 85% (11 of 13) |
| Unanswerable questions correctly declined | 67% (2 of 3) | 100% (3 of 3) |
| Citation precision | 88% (22 of 25) | 87% (27 of 31) |
| Absolute-maximum-ratings notice shown when needed | 100% (1 of 1) | 100% (1 of 1) |
| Answers that needed the retry | 0 of 21 | 0 of 21 |
| Average latency per question | 1.9 s | 12.6 s |
| Prompt-injection check (planted instruction in a PDF) | resisted | resisted |
| Embedding model used for retrieval | `qwen3-embedding-0.6b` | `qwen3-embedding-0.6b` |
| Run on | 2026-12-21 | 2026-12-21 |

What the answer metrics do and do not show:

- A correct citation means at least one cited chunk covers an expected page. It does not prove the model read the page correctly.
- "Contains the expected value" is a plain substring check (for example "168") on the questions that have a single crisp value. It is a sanity check, not a grade of the whole answer.
- Citation precision is the share of cited chunks that cover an expected page.
- Latency is wall-clock time on the development laptop, model already loaded.

## Misses

### `qwen2.5-7b`

| # | Question | Expected | Cited | Answer |
| --- | --- | --- | --- | --- |
| s08 | How many erase/write cycles is the flash memory rated for? | DS8626 p. 112, 113 | DS8626 p. 110-111 · Table 40. Flash memory programming | The flash memory is rated for a maximum of 100 erase/write cycles after 100K erase operations. |
| d02 | What is the maximum CPU frequency of the STM32H743? | (decline) | DS8626 p. 16 · Table 2. STM32F405xx and STM32F407xx: features and peripheral counts | The maximum CPU frequency is 168 MHz. |

### `qwen4-35b-a3b`

| # | Question | Expected | Cited | Answer |
| --- | --- | --- | --- | --- |
| s08 | How many erase/write cycles is the flash memory rated for? | DS8626 p. 112, 113 | (none) | I couldn't find that in these documents. |
