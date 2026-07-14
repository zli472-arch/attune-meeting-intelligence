.PHONY: install dev test lint eval check docker

install:
	python3 -m venv .venv
	.venv/bin/pip install -r requirements-dev.txt

dev:
	.venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

test:
	.venv/bin/pytest

lint:
	.venv/bin/ruff check .

eval:
	.venv/bin/python -m scripts.evaluate

check: lint test eval

docker:
	docker compose up --build
