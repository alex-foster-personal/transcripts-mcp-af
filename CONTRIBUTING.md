# Contributing

Issues and pull requests are welcome.

1. `uv sync --locked`
2. Make the change and add a test for it.
3. `uv run --locked pytest && uv run --locked ruff check . && uv run --locked mypy`

Test data must be made up. Never commit real transcripts.
