"""Intraday paper account: a separate Rs 1 lakh book, every position closed the same day.

Kept fully apart from S1: its own store (`data/dev/intraday.duckdb`, tables `id_*`), its own
CLI (`uv run python -m alphaprint.intraday.cli`) and its own nightly timer. The approved rule
set is `research/intraday/RULES.md`.
"""
