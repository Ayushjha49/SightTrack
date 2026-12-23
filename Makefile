.PHONY: setup backend frontend test lint format

setup:
	uv sync
	cd frontend && npm install
	uv run pre-commit install

backend:
	uv run spyderweb serve --reload

frontend:
	cd frontend && npm run dev

test:
	uv run pytest
	cd frontend && npm run build

lint:
	uv run ruff check .
	uv run ruff format --check .
	cd frontend && npm run lint

format:
	uv run ruff check --fix .
	uv run ruff format .
