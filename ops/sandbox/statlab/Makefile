export PYTHONPATH := src

.PHONY: lint test props report check

lint:
	ruff check .

test:
	pytest -q tests/unit

props:
	pytest -q tests/properties --hypothesis-seed=$${STATLAB_SEED:-0}

report:
	python -m statlab.report

check: lint test props
