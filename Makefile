.PHONY: up down logs seed seed-smoke scan test test-integration

up:            ## build and start everything
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f scan_worker notifier scheduler watchdog

seed:          ## insert example companies
	docker compose run --rm api python scripts/seed_companies.py

seed-smoke:    ## also add small public boards (Workable, Recruitee, Teamtailor) to try the adapters
	docker compose run --rm api python scripts/seed_companies.py --smoke

scan:          ## start one scan run right now
	docker compose run --rm scheduler python -m scheduler.main --once

test:          ## unit tests (stdlib only, no Docker needed)
	PYTHONPATH=libs/common:services/scan_worker:services/bot python3 -m unittest discover -s tests/unit -v

test-integration:   ## needs Postgres: docker compose up -d postgres
	RUN_INTEGRATION=1 DATABASE_URL=postgresql://kvak:kvak@localhost:5432/kvak \
	PYTHONPATH=libs/common:services/scan_worker python3 -m unittest discover -s tests/integration -v
