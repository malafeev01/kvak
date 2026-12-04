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
	PYTHONPATH=libs/common:services/scan_worker:services/bot:services/watchdog python3 -m unittest discover -s tests/unit -v

test-integration:   ## SQL logic on a throw-away Postgres container (the tests TRUNCATE every table)
	docker network create kvak-it >/dev/null
	docker run -d --rm --name kvak-it-pg --network kvak-it -e POSTGRES_USER=kvak -e POSTGRES_PASSWORD=kvak \
		-e POSTGRES_DB=kvak postgres:16 >/dev/null
	until docker exec kvak-it-pg pg_isready -U kvak -q; do sleep 1; done
	docker compose build -q migrate
	docker run --rm --network kvak-it -v "$(CURDIR)/tests:/srv/tests:ro" -e RUN_INTEGRATION=1 \
		-e DATABASE_URL=postgresql://kvak:kvak@kvak-it-pg:5432/kvak -w /srv kvak-migrate \
		python -m unittest discover -s tests/integration -v; \
		status=$$?; docker stop kvak-it-pg >/dev/null; docker network rm kvak-it >/dev/null; exit $$status
