.PHONY: up down logs test lint migrate demo eval loadtest

up:
	docker compose -f deploy/docker-compose.yml up -d --build

down:
	docker compose -f deploy/docker-compose.yml down

logs:
	docker compose -f deploy/docker-compose.yml logs -f

migrate:
	cd backend && uv run alembic upgrade head

test:
	cd backend && uv run python -m pytest -p no:hypothesispytest

eval:
	cd backend && uv run python -m eval.run_eval --seeds 5

loadtest:
	k6 run deploy/loadtest.js

lint:
	cd backend && uv run ruff check driftgate eval tests && uv run python -m importlinter.cli

demo:
	curl -s -X POST http://localhost:8001/control/emit | python -m json.tool
