.PHONY: setup lint typecheck test check layers compare arms recheck results report demo

setup:
	uv sync

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy

test:
	uv run pytest

check: lint typecheck test

demo:  ## profile, fixed rules, checks and review page; no model, no network
	uv run semlayer demo

layers:  ## build the three layers; needs Ollama with qwen2.5-coder
	uv run semlayer build profile
	uv run semlayer build agent
	uv run semlayer build agent-defs

compare:  ## measure the built layers against the hand-made views; no model
	uv run semlayer compare

arms:  ## answer the 42 questions five times; about 40 minutes, continues where it stopped
	for arm in raw profile agent agent-defs handmade; do \
		uv run semlayer eval $$arm --minutes 60 || exit 1; done

recheck:  ## grade the stored SQL again, strictly and on corrected layers; no model
	uv run python scripts/recheck.py

report:  ## rebuild results/RESULTS.md and the README tables from stored rows; no model
	uv run python scripts/report.py

results: layers compare arms recheck report  ## regenerate every number; move results/arms away first
