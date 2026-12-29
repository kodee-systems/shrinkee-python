# Contributing

Issues and pull requests are welcome.

```bash
python -m pip install -e ".[dev]"
ruff check .
ruff format --check .
mypy
python -m unittest discover -s tests -v
```

Python 3.9 to 3.15 are the supported versions. The real-key smoke is separate: set `SHRINKEE_API_KEY`, then run `python scripts/smoke.py`.
