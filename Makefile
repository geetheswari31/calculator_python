.PHONY: install dev test lint format typecheck check run docker-build docker-run clean

PYTHON ?= python3
PORT ?= 8000

install:
	$(PYTHON) -m pip install .

dev:
	$(PYTHON) -m pip install -e ".[dev]"

lint:
	ruff check src tests
	ruff format --check src tests

format:
	ruff check --fix src tests
	ruff format src tests

typecheck:
	mypy

test:
	pytest --cov --cov-report=term-missing

check: lint typecheck test

run:
	uvicorn --factory pycalc.api:create_app --host 0.0.0.0 --port $(PORT) --reload

docker-build:
	docker build -t pycalc-service:1.0.0 .

docker-run:
	docker compose up --build

clean:
	rm -rf dist build .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov coverage.xml
