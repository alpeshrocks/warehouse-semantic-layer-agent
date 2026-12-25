# warehouse-semantic-layer-agent

Profiles a messy warehouse, lets a small local model propose the cleaning rules as a filled-in form, compiles them into DuckDB views, checks the views, and writes a review page a person can approve line by line.

## What I found

A 7B model answers 4 of 42 business questions on raw tables and 31 on views I wrote by hand. I wanted to know how much of that gap an automatically built layer could close.

It closed about 60% of it, and the best automatic layer had no model in it. Fixed rules acting on the profile reached 21 of 42. Letting the 7B model make the decisions reached 11 without the company's written definitions and 9 with them. The agent was the idea I set out to test, and the simple baseline beat it.

<!-- results:begin -->
| What the analyst was given | Correct | 95% interval | Gap closed | Rules recovered |
| --- | --- | --- | --- | --- |
| Raw tables | 4 of 42 | 2% to 19% |  |  |
| Built from the profile, no model | 21 of 42 | 36% to 64% | 63% (40% to 90%) | 14 of 18 |
| Built by the agent, no definitions | 11 of 42 | 14% to 40% | 26% (7% to 46%) | 10 of 18 |
| Built by the agent, with definitions | 9 of 42 | 10% to 36% | 19% (0% to 39%) | 9 of 18 |
| Hand-made views | 31 of 42 | 60% to 86% |  | all 18, by definition |
<!-- results:end -->

Four things explain those numbers:

- One wrong yes-or-no answer cost 13 questions. Asked whether the orders and tickets of dropped test customers should go too, the model said no, even with a definition in front of it that says "including their orders and tickets". Every count of orders was then slightly off. With that one answer corrected and the same SQL run again, the two agent layers score 24 and 22, or 20 and 18 under stricter grading, against 20 for the fixed rules. I worked this out after seeing the results, so it explains the loss and is not a result of its own.
- Written definitions did not help the builder: 9 against 11 is within noise (p = 0.63). With "the month of the order" in its instructions, it converted money at the loading date. A check caught that one row had no rate, and the model gave the same answer in all three repairs.
- The model added one thing fixed rules cannot. It knew that DE means Germany, which nothing in the tables says. Without being told, it also counted only completed orders in its revenue, but it built that revenue from list prices instead of the prices charged, so the figure is still wrong.
- The fixed rules stop where meaning starts. They define no revenue, so the analyst had to pick between three columns of amounts. It usually picked the list-price one and rarely left out cancelled orders.

Conditions: Qwen 2.5 Coder 7B through Ollama on an Apple M3 with 16 GB, shared with other jobs. One build per layer at temperature 0, and one attempt per question at temperature 0.2 with up to two repairs. Intervals are bootstrapped over questions. "Gap closed" is the share of the distance from raw tables to hand-made views. I reran the raw and hand-made setups here, and they gave the same result as before on every question. Raw answers are in [results/arms](results/arms), and all tables are in [results/RESULTS.md](results/RESULTS.md).

### Rule by rule

Forty-two questions is a small sample, and it mixes the quality of the layer with the quality of the analyst. This table compares the data in the views directly.

<!-- rules:begin -->
| Rule in the hand-made views | How it can be known | Built from the profile, no model | Built by the agent, no definitions | Built by the agent, with definitions |
| --- | --- | --- | --- | --- |
| Each order appears once | measured | yes | yes | yes |
| The latest load of an order wins | measured | yes | yes | yes |
| Test customers are left out | convention | yes | yes | yes |
| Test customers are left out of orders | convention | yes | missed | missed |
| Test customers are left out of tickets | convention | yes | missed | missed |
| DE means Germany | outside knowledge | missed | yes | yes |
| JP means Japan | outside knowledge | yes | yes | yes |
| UK means United Kingdom | outside knowledge | yes | yes | yes |
| US means United States | outside knowledge | yes | yes | yes |
| USA means United States | outside knowledge | yes | yes | yes |
| Line revenue in dollars, at the order month's rate | convention | yes | WRONG | WRONG |
| Line cost is in dollars already | policy | yes | yes | missed |
| Order totals of revenue | convention | yes | missed | missed |
| Order totals of cost | policy | yes | missed | missed |
| Hours to close a ticket | measured | yes | yes | yes |
| Revenue counts completed orders only | policy | missed | WRONG | WRONG |
| Profit is revenue minus cost on completed orders | policy | missed | WRONG | missed |
| Average order value is per completed order | policy | missed | missed | WRONG |
| **Recovered** |  | **14 of 18** | **10 of 18** | **9 of 18** |
<!-- rules:end -->

"Measured" can be counted in the tables. "Convention" follows from a name or a habit, such as a flag called `is_test`. "Outside knowledge" is not in the tables, though letters can hint at it. "Policy" cannot be inferred from data at all: two companies could hold exactly these tables and disagree about whether refunded orders count, what an average order is an average of, and which currency `cost_cents` is in. The fixed rules got the cost right only by assuming dollars, and the review page says so.

## Quick start

You need [uv](https://docs.astral.sh/uv/). The demo needs no model and no network.

```bash
make setup
make demo
```

To build layers with the model you also need [Ollama](https://ollama.com) with `qwen2.5-coder`.

```bash
uv run semlayer build agent-defs --out mine                 # profile, propose, check, repair
uv run semlayer review agent-defs --out mine --reject R03   # rebuild without one rule
uv run semlayer eval agent-defs --out mine --rows mine/arms # 42 questions; can be resumed
make check
```

Without `--out`, `build` replaces the measured layers in `results/`.

## How it works

```mermaid
flowchart LR
    W[(Raw tables)] --> P[Profiler, no model]
    P --> F[Fixed rules]
    P --> A[7B model fills in forms]
    D[Written definitions, optional] --> A
    F --> T[Typed proposal]
    A --> T
    T --> C[Compiler]
    C --> V[(Views)]
    V --> K{Checks}
    K -->|what failed and where| A
    K --> R[Review page for a person]
```

The profiler counts things: types, empty and distinct values, records loaded twice, keys, links between tables, spelling variants, mixed currencies, test accounts, and time columns that always follow each other.

The model never writes SQL. It fills in one short form for each table where the profiler found something, then one each for money, amounts and measures. Everything except a name is chosen from a closed list made from the profile. A compiler then writes the views, and the same proposal always gives the same SQL (see [agent-defs.sql](results/layers/agent-defs.sql)).

Checks run as separate SQL: one row per key, expected row counts, converted totals inside the range the rates allow, and order totals that match their lines. A failure names the form to fill in again, for at most three rounds.

A person makes the final call. The [review page](results/layers/agent-defs.review.md) lists every rule with its evidence and the rows it changes, then the questions the data cannot settle, and any rule can be refused by its number.

## How it was tested

- All five setups ran here with the same model, prompt, settings and grader as data-analyst-agent, whose warehouse, questions, analyst and grader are copied. I ran the raw and hand-made setups again instead of reusing old numbers.
- The 42 questions are byte for byte those of the sibling repository, and no layer was changed after its questions were asked.
- The builder could not see the answers. It opens a file with raw tables only, its code cannot import the hand-made views, and a test searches its saved prompts for any five words in a row from the questions, the reference SQL or the hand-made views.
- I redesigned the builder after practice runs, then froze it. Practice used a second invented warehouse, a field-service firm that reports in euros, with no written definitions. In the first run the model dropped every exchange rate and repeated rejected answers, so I narrowed the forms. A second run showed that one form could not express "paid only", and I fixed that. None of the 42 questions, their answers or the hand-made views were used in these changes, and no built layer was scored before the freeze. I had read them earlier, though, and that shaped what the forms can express. [DESIGN.md](DESIGN.md) has the details, and the [practice transcripts](results/practice) are saved. The second design had already built two layers for the shop. They were thrown away unopened and unscored, apart from one log line, which [DESIGN.md](DESIGN.md) describes.
- Forty-two questions is a small sample, so the layers are also compared directly: 18 rules and 25 columns are checked against the hand-made views row by row.

## Limits and failures seen

- I knew the answers. I wrote the profiler and the forms after reading the hand-made views. The builder program never saw them, but my knowing what kinds of mess to look for flatters the 21 of 42. On an unknown warehouse I expect less.
- There is one build per layer. Another seed could give the model a better or worse layer, and the question comparison does not cover that.
- It is one small invented shop, with about 3,000 orders and tidy column names. Links between tables are found by name.
- The checks miss a real fault. They said nothing about layers in which 79 orders belong to customers who had been removed. I left the builder alone after scoring, so the review page now asks about it instead. It also asks when an amount is converted and then not used, which is how the list-price mistake shows.
- The grader accepts answers within 0.1%. List-price revenue for 2026 is within 0.006% of the true figure, so a wrong column can pass. Under strict grading the five setups score 4, 20, 10, 9 and 31, in the order of the table.
- The analyst still invents answers. On every layer it answered most of the six questions the data cannot answer.
- The forms are narrow, so a cleaning rule they do not list cannot be proposed.

## Credits

- The warehouse, questions, analyst agent, SQL guard and grader are copied from my own [data-analyst-agent](https://github.com/alpeshrocks/data-analyst-agent) (MIT).
- [Towards Agentic Schema Refinement](https://arxiv.org/abs/2412.07786) (Rissaki, Fountalis, Vasiloglou, Gatterbauer, 2024) proposed a semantic layer of small views found by several cooperating model agents.
- [Cocoon](https://arxiv.org/abs/2410.15547) (Zhang, Huang, Wu, 2024) splits data cleaning into small steps that combine statistics with a model's understanding of values.
- [AutoDCWorkflow](https://arxiv.org/abs/2412.06724) (Findings of EMNLP 2025) has a model choose from a fixed set of cleaning operations, guided by a quality report.
- [A paired benchmark by Rumiantsau and Fokeev](https://arxiv.org/abs/2604.25149) (2026) measured gains of 17 to 23 points for three large hosted models given a hand-written document about the data.

This project measures how much of a hand-made layer comes back automatically, against a baseline with no model. MIT licence.
