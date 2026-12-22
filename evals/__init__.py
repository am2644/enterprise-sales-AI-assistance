"""Repeatable evaluation suite for the Enterprise Sales AI Assistant.

Package layout:
- ``evals.scenarios``     36 repeatable end-to-end scenario definitions
- ``evals.checks``        pure, offline-testable check engine
- ``evals.reporting``     aggregation, CSV/Markdown output helpers
- ``evals.harness``       live runner helpers (FastAPI TestClient + real Postgres)
- ``evals.run_evals``     CLI: ``uv run python -m evals.run_evals``
- ``evals.run_ab_experiment`` CLI: before/after retrieval experiment
"""
