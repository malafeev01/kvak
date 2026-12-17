# kvak

Monitors Cyprus IT companies' job boards and sends a Telegram digest of new vacancies. Architecture, adapter
table and deployment are in README.md: read the relevant section there instead of re-deriving it from code.

## Commands
- `make test`: unit tests, stdlib only (no Docker, no httpx needed). Run before every commit.
- Live check of an adapter needs httpx, which is not installed system-wide: use a throw-away venv, then
  `PYTHONPATH=libs/common:services/scan_worker <venv>/bin/python <script>` calling `get_adapter(ats).fetch(client, Company(...))`.
- Docker is often not running locally; `make seed` / `make up` need it.

## Adding a company
1. Find the job source: look for a known ATS in the career page HTML/scripts first (Greenhouse, Lever, Ashby,
   Workable, Recruitee, Teamtailor, BambooHR, SmartRecruiters, Comeet, Pinpoint, Rippling, HiBob, Zoho Recruit);
   custom domains of an ATS (e.g. Teamtailor/Recruitee) are passed as the board token.
2. New ATS -> adapter in `services/scan_worker/scan_worker/adapters/`, register in `adapters/__init__.py` and
   `SUPPORTED_ATS` (`libs/common/kvak_common/models.py`). Own career page -> `adapters/sites/<key>.py`, register in
   `sites/__init__.py` and in `test_all_registered_sites_have_a_recording`.
3. Fixture = trimmed real traffic in `tests/fixtures/` (`load_recording` format), plus a unit test.
4. Add the row to `scripts/seed_companies.py`, update README (adapter/site table, ATS count).
5. Missing data on a page must raise `AdapterError`, never return `[]` (an empty answer closes all vacancies).

## Rules
- Do not bypass bot protection (Cloudflare challenges, robots.txt disallow, 403 for non-browsers): no headless
  browsers, spoofed browser User-Agents or proxies. Such companies go to "Not connected" in README and to the
  "not added" comment in the seed list. A company in prod is switched off with `companies.status = 'disabled'`.
- Commit straight to `main`; no Co-Authored-By / Claude attribution lines in commits or PRs. Commit and push only
  when asked.
- A push to `main` runs CI (`.github/workflows/ci.yml`): tests, image build, deploy; `deploy/deploy.sh` re-runs the
  seed, which only inserts missing companies (it never updates or deletes).

## Production
- EC2 in `eu-north-1`, instance id from `cd infra && terraform output instance_id`; access only through SSM
  (`aws ssm send-command ... AWS-RunShellScript`), stack in `/opt/kvak`, `docker compose -f compose.prod.yml`.
- DB: `docker compose -f compose.prod.yml exec -T postgres psql -U kvak -d kvak`. Read-only queries by default;
  any write needs the user's go-ahead. Scan results: `scan_runs` + `scan_run_items` (status, error).
- The server has an AWS IP: some sites that work locally block it (check scan_run_items after adding a company).
