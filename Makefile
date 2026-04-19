.PHONY: up up-detached down reset-dev seed test test-backend test-frontend test-e2e fmt types openapi logs shell-backend shell-frontend audit

# ---- Dev lifecycle ----

up:
	docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build

up-detached:
	docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build

down:
	docker compose down

reset-dev:
	docker compose down -v
	docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
	./infra/scripts/wait_for_falkor.sh
	$(MAKE) seed

seed:
	docker compose exec backend python -m infra.scripts.seed_hub

logs:
	docker compose logs -f --tail=200

shell-backend:
	docker compose exec backend bash

shell-frontend:
	docker compose exec frontend sh

# ---- Tests ----

test: test-backend test-frontend test-e2e

test-backend:
	docker compose exec -T backend poetry run pytest -xvs

test-frontend:
	docker compose exec -T frontend npm test

test-e2e:
	docker compose exec -T frontend npm run test:e2e

# ---- Formatting / typing ----

fmt:
	docker compose exec -T backend poetry run ruff check --fix .
	docker compose exec -T backend poetry run ruff format .
	docker compose exec -T frontend npm run format

types:
	docker compose exec -T backend poetry run mypy app
	docker compose exec -T frontend npm run typecheck

openapi:
	docker compose exec -T backend poetry run python -m app.scripts.export_openapi > shared/openapi.yaml
	docker compose exec -T frontend npm run openapi

audit:
	docker compose exec -T frontend npm audit --omit=dev
	docker compose exec -T backend poetry check
