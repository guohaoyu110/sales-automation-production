.PHONY: help install dev test eval lint format clean run

help:
	@echo "Sales Automation Agent PoC - Development Commands"
	@echo ""
	@echo "install    Install dependencies"
	@echo "dev        Install development dependencies"
	@echo "test       Run tests"
	@echo "eval       Run offline evaluation (calls the LLM)"
	@echo "lint       Run linting checks"
	@echo "format     Format code"
	@echo "run        Run Streamlit app"
	@echo "clean      Clean build artifacts"
	@echo ""

install:
	venv/bin/python -m pip install -r requirements.txt

dev: install
	venv/bin/python -m pip install -e ".[dev]"

test:
	venv/bin/python -m pytest

lint:
	venv/bin/python -m ruff check src/ tests/

format:
	venv/bin/python -m ruff check --fix src/ tests/

eval:
	venv/bin/python eval_agent.py
run:
	venv/bin/python -m streamlit run app.py

clean:
	rm -rf build/ dist/ *.egg-info .pytest_cache/ .coverage htmlcov/
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
