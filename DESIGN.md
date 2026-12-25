# Design notes

## The question

In [data-analyst-agent](https://github.com/alpeshrocks/data-analyst-agent) the same 7B model answered 4 of 42 questions on raw tables and 31 on clean views that I wrote by hand. Somebody has to write those views. This repository asks how much of that work a program can do, and how much of what is left a small model can do.

## Why the model writes data and not SQL

A model that writes `CREATE VIEW` can be wrong in unlimited ways, and a person has to read SQL to find out. Here it fills in a form: which duplicate to keep, which rows to drop, what a code means, which amounts to convert and at which date. A compiler I can test turns the form into SQL. Three things follow.

- Every decision is one line in a review page, with its evidence and the number of rows it changes.
- A person can refuse one rule and rebuild, without editing SQL.
- Text from the model only ever reaches the database as a quoted value. A test tries to break out of it.

The price is reach. The form can express latest-row rules, exclusions, spellings, durations, currency conversion, quantity times price, totals on a parent, and simple measures. A rule outside that list cannot be proposed at all.

## Why choices are lists

Columns, values, conversions and formulas are offered as closed lists made from the profile. With lists the model can still choose wrongly, but a wrong choice is something a check or a reader can catch. Free text is left for names. The price is that a full spelling must already occur somewhere in the column.

## Why the work is split into small steps

One call per table that has something to decide, then money, then amounts, then measures. Each step sees only what it needs. When a check fails, only the step that caused it is asked again, with the failure in its conversation.

## What the checks can and cannot do

They compare each view with numbers worked out separately from the raw tables: one row per key, the right number of rows, converted totals inside the range the exchange rates allow, and totals that agree between lines and orders. They are deliberately silent about policy. A layer that counts refunded orders as revenue passes every check. That is why the review page has a section called "Questions the data cannot settle".

## Rules that no profiler can find

Two companies could have exactly these tables and different rules. Anything that differs between them cannot be read off the data:

- **Which orders count as revenue.** The data shows three final states. It does not say that refunded orders earn nothing.
- **What an average order is an average of.** All orders, or completed ones only.
- **The currency of `cost_cents`.** No column says. Treating it as dollars is an assumption, and the review page calls it one. For `price_cents` there is evidence: it equals the line price on every dollar order.
- **Which date sets the exchange rate.** Order date is a convention. Payment or loading date would fit the same tables.
- **Whether flagged test accounts should be left out, and their orders with them.** The flag is visible. The decision is not.
- **That DE means Germany.** Nothing in the tables says so. This is knowledge about the world, which is what a language model has and a string rule does not.

## Keeping the answers away from the builder

The views and the questions existed before the builder did, and I had read both. The controls stop the program from seeing them, and they cannot make me forget.

- The builder opens a database file that holds raw tables only. The hand-made views are in a different file, made by a module the build path cannot import.
- Prompts are saved. A test searches them for any five words in a row that also occur in the questions, the reference SQL or the hand-made views.
- Prompts and repair messages were developed on a second warehouse from another business, with other tables and another base currency.

The search earned its place. It failed on its first run because I had written "divided by the number of" in the measures prompt, a phrase from the definition of average order value. I reworded it before any build.

## The redesign after the practice run

The first builder gave the model open lists: drop any rows where any column has any value, map any value to any text. I ran it once, without definitions, on the practice warehouse. That run is saved in `results/practice/first-design.agent.calls.jsonl`. In it the model

- dropped all three currencies from the exchange-rate table as "not real business", and every visit whose reason was a complaint;
- mapped the job title "Boiler check" to "service_id = 1";
- defined "Total Revenue" as billings minus cost;
- gave the same rejected answer in all three repair rounds.

The forms were then narrowed. The model is asked only where the profiler found something, every answer except a name is a closed list, a measure is picked as a whole formula, and repairs run at a higher temperature.

A second practice run (`results/practice/second-design.agent.calls.jsonl`) showed one more fault. The model did not ask for totals on the invoice, and then the measures form could not offer the invoice's state as a condition, so "paid only" could not be said. The form now offers the conditions of parent tables too. The builder was frozen after that change, before any built layer was scored.

**What influenced the redesign.** Only those two practice transcripts, both made without written definitions. None of the 42 questions, their reference answers or the hand-made views were used. The second design had already built two shop layers in the same queue job. I threw them away without opening them. I did see one log line from that job: the build with definitions had one failed check left after three repairs, without saying which. While rewriting, I took two sentences out of the prompts because I had written them knowing the shop: one told the model to use its knowledge of common codes, which is what DE needs, and one told it to think about which rows are money really earned, which points at completed orders. Both were gone before the first build on the shop.

**What I cannot remove.** I had read the questions and the hand-made views before I designed anything. So the forms can express the rules I knew were needed: latest load, linked exclusions, a monthly rate, total, difference and average. A builder designed by someone who had never seen the shop might lack one of them.

## The baseline came first

The fixed-rule layer was finished and frozen before the agent ran. It acts on every finding, and it is meant to be hard to beat. It is also flattered: I wrote the profiler knowing what kinds of mess the warehouse has. On someone else's warehouse I expect it to find less.

## Why the agent lost

Both builds share two bad choices. The agent kept the orders and tickets of dropped test customers, and it built revenue from the list price. Neither is an odd reply from a confused model. Both are plausible, both load without errors, and no check objected to either. The fixed rules avoid the first because I decided once, in code, that linked rows go too.

The first choice can be undone without a model, because it changes rows and not one character of what the analyst is told. `scripts/recheck.py` does that and runs the stored SQL again: 11 becomes 24 and 9 becomes 22. This was worked out after seeing the results, so it explains the loss and is not a sixth result.

What I take from it: use rules for what can be counted, ask the model only for names and codes, and ask a person about policy. I have not measured that combination.

## Changes made after scoring

The builder, the compiler and the checks were not touched. On the measuring side I changed how two misses are labelled ("wrong" when the layer offers a different figure, "missed" when it offers none), which moves no rule in or out of "recovered". The review page gained two questions that would have exposed the agent's two mistakes. The strict and corrected gradings were added.

## What I would do next

- Add a check for rows that point at something a rule removed. It would have caught the costliest mistake.
- Measure the combination above, and several builds per layer.

- Run it on a warehouse I have not seen, with questions somebody else wrote.
- Let the reviewer's refusals feed back into the next proposal.
- Ask the open questions to a person directly and turn the answers into definitions.
- Find links between tables from values alone, for warehouses where names do not match.
