# Kvak 🐸

*Ribbit! New jobs on the pond.* · [kvak.me](https://kvak.me)

IT job monitoring: scans company career pages through their ATS APIs, keeps the history of every vacancy and
sends a digest of new vacancies to everyone subscribed to the Telegram bot. The mascot is a frog that hops from lily pad to lily pad (company to
company) and croaks when something new shows up.

This is the **stage 2** skeleton: separate services + RabbitMQ + scan run tracking.
Parsers (13 ATS): Greenhouse, Lever, Ashby, Workable, Recruitee, Teamtailor, BambooHR, SmartRecruiters, Comeet, Pinpoint,
Rippling, HiBob, Zoho Recruit,
plus scrapers for companies' own career pages (`ats_type=custom`, see below).

## Architecture

```
scheduler ──(1 message per company)──▶ [scan.company] ──▶ scan_worker ×N ──▶ PostgreSQL
                                                                │ the last worker closes the run
                                                                ▼
 notifier ◀────────────────────────── [scan.run.completed] ◀────┘      watchdog (safety net)
    │
    ▼ Telegram: every subscriber (or stdout if no token is set)        api (FastAPI): companies, vacancies, stats, start a run
    ▲
   bot ── /start, /stop ──▶ subscribers (PostgreSQL)
```

| Service | What it does |
|---|---|
| `scheduler` | on a timer, creates a run (`scan_runs` + `scan_run_items`) and publishes the messages; takes no further part |
| `scan_worker` | downloads a company's vacancies (ATS adapter), reconciles them with the DB, writes versions/events, closes its item; the last worker moves the run to `completed`/`partial` and publishes `scan.run.completed` |
| `notifier` | on `run.completed`, picks the relevant new vacancies (see below), builds the digest and sends it to every active subscriber |
| `bot` | Telegram bot (long polling, one replica): `/start` subscribes a chat, `/stop` unsubscribes, `/status`, `/help`, search by text or `/search`, `/companies` (monitored companies with their open relevant vacancies); blocking the bot or removing it from a group also unsubscribes |
| `watchdog` | closes stuck runs after a timeout and re-sends lost `run.completed` messages |
| `api` | FastAPI: `/companies`, `/vacancies`, `/runs`, `/companies/{id}/stats`, `POST /runs`, `/public/stats` (landing page) |

Shared code: `libs/common/kvak_common` (models, reconciliation, messages, broker, migrations). Pure logic with no
external dependencies (tested without Docker): `models`, `reconcile`, `text`, `messages`, `digest`, `relevance`,
adapters (`parse`).

## Telegram bot and the digest filter

1. Create a bot with [@BotFather](https://t.me/BotFather) and put its token into `.env` as `TELEGRAM_BOT_TOKEN`.
2. `make up`. Anyone who sends `/start` to the bot (or adds it to a group and sends `/start` there) gets the digest
   after every run that found something new. Subscribers live in the `subscribers` table.

**Feedback.** `/feedback <text>` (or `/feedback` and then a reply to the bot's prompt, which also works in groups)
stores the message in the `feedback` table and sends a copy to the admin chat `FEEDBACK_CHAT_ID` (SSM parameter
`/kvak/prod/FEEDBACK_CHAT_ID`; send `/myid` to the bot to learn a chat's id). Reply to a copy (it carries `#fb<id>`)
and the bot delivers the reply to the author in their language and stores it as the answer. `/feedbacks` in the admin
chat re-sends the latest unanswered ones. At most 5 messages per chat per hour, 2000 characters each. Without
`FEEDBACK_CHAT_ID` the messages are only stored: `SELECT * FROM feedback WHERE answered_at IS NULL`.

**Admin stats.** `/stats` in the admin chat (`FEEDBACK_CHAT_ID`): active subscribers (people / groups, ru / en),
subscribed and unsubscribed in 7 and 30 days, clicks on vacancy links today / 7 / 30 days with the top companies,
unanswered feedback.

**Where subscribers come from.** Links of the form `https://t.me/kvakcyprusbot?start=<tag>` (A-Z a-z 0-9 _ -, up
to 64) make Telegram send `/start <tag>`; the bot keeps the tag of a chat's first `/start` in `subscribers.source`
and `/stats` shows the active subscribers and the arrivals of the last 30 days per tag. The site's buttons use
`site`, or `site-<from>` when the page was opened as `kvak.me/?from=<from>`. Suggested tags: `threads`, `linkedin`,
`facebook`, `chat-<name>` for a group chat, `site-threads` for a post that links the site.

**Click counting.** Vacancy links in the digest, in search results and in the landing page's "latest" list are
`https://kvak.me/j/<vacancy id>?u=<url>&s=<signature>` (`kvak_common/links.py`; HMAC with the SSM SecureString
`/kvak/prod/LINK_SECRET`). CloudFront sends `/j/*` to the `kvak-redirect` Lambda (`infra/lambda/redirect.py`,
`infra/clicks.tf`): it checks the signature (a forged link goes to the home page, so the domain is no open redirect),
adds 1 to a per-day, per-vacancy counter in the `kvak-clicks` DynamoDB table and redirects. No IP, user agent or
cookie is stored; known crawlers are not counted. `deploy/sync_clicks.sh` (run by the stats timer every 5 minutes)
copies today's and yesterday's counters into `vacancy_clicks`. Without `LINK_SECRET` links stay plain.

**Privacy.** The policy is at https://kvak.me/privacy (`privacy.html` in kvak-frontend): update it when the bot
starts storing something new. `/privacy` replies with a summary and the link (Telegram clients send it from the bot's
profile). `/deletedata` explains what it deletes and asks for `/deletedata_confirm`, which deletes the chat's
`subscribers` row and `digest_deliveries`, and the person's `feedback` (in a private chat also everything sent from
it; in a group only their own messages) with the copies in the admin chat. Bots may delete their messages only within
48 hours, so for an older copy the bot replies to it asking the admin to delete it by hand. Backups expire after 30
days. Click counters are anonymous and stay.

**Bot profile.** The description (shown in an empty chat before `/start`) and the short description (the profile
page, shared links) come from `DESCRIPTIONS` / `SHORT_DESCRIPTIONS` in `services/bot/bot/commands.py`: English is the
default, Russian for `ru` apps. The bot sets them at startup when they differ. The name and the avatar are set by
hand in @BotFather (the avatar: `brand/avatar.png` in kvak-frontend).

**Languages.** The bot speaks Russian to people whose Telegram app language is `ru*` (Telegram sends it as
`from.language_code` with every message) and English to everyone else (`kvak_common/i18n.py`). The language is stored
per chat (`subscribers.language`): in a private chat it follows the owner's latest message, in a group it is set by
whoever sends `/start`. The notifier sends each chat the digest in its language; the command menu is registered in
English by default and in Russian for `ru`. Bot texts live in `bot/commands.py` (`TEXTS`, `COMMANDS`).

Only relevant vacancies go into the digest (`kvak_common/relevance.py`):
- the location mentions Cyprus (`Cyprus`, `CY`, Limassol, Nicosia, Larnaca, Paphos and other towns), or
- the vacancy is remote and the region does not exclude Cyprus: no region, Worldwide/Anywhere/Global, EMEA, Europe, EU.
  Remote tied to another country (`Remote USA`, `Home Based - Americas`, `work_mode=remote` + `Poland`) is dropped,
  because it means "you have to live there";
- with no location at all: remote vacancies, or the company's own city is in Cyprus.

The other vacancies are still stored and visible in the API, they are just not sent.

**Search.** In a private chat any text is a search query (`python`, `devops limassol`, `c++`); in groups use
`/search python`. It looks through open relevant vacancies: every word must be found in the title, company,
department, location or description. Matches outside the description rank higher, and rarer words weigh more
(for "senior python" a Python Developer beats a Senior Analyst who only mentions Python). Up to 15 results. Delivery is tracked per chat
(`digest_deliveries`), so a crash mid-broadcast resends only to the chats that did not get the digest yet.

## Running

Requires Docker.

```bash
cp .env.example .env          # Telegram is optional: without a bot token the digest is printed to the notifier logs
make up                       # postgres, rabbitmq, migrations, api, scheduler, 2x scan_worker, notifier, watchdog, bot
make seed                     # Cyprus companies (every token confirmed by a successful scan)
make scan                     # start a run now (the scheduler also does this on startup)
make logs
```

- API and docs: http://localhost:8000/docs
- RabbitMQ UI: http://localhost:15672 (guest / guest)
- Runs: `curl localhost:8000/runs` and `curl localhost:8000/runs/<id>`
- Vacancies: `curl 'localhost:8000/vacancies?q=angular&work_mode=remote'`

**The first run for a company is a baseline**: vacancies are stored but not included in the digest, so you don't get
hundreds of "new" ones. New vacancies appear in the digest from the second run on. To see a digest quickly, delete
some vacancies from the DB and run `make scan` twice, or wait for real changes.

## Tests

```bash
make test                     # unit tests: parsers on fixtures, reconciliation, messages, digest, filter, bot commands (stdlib only)
make test-integration         # SQL logic on a throw-away Postgres container (the tests truncate every table)
```

What the unit tests cover: parsing for every adapter and custom site, HTML cleanup, EU/global hosts and the 404
fallback, the content hash (whitespace does not create a version), reconciliation (new / changed / reopened / missed /
closed with a two-miss threshold), protection against "empty answers", message contracts, splitting the digest at the
Telegram limit, the Cyprus/remote filter on real location strings, bot command parsing. Integration tests: the vacancy lifecycle in the DB (versions, events, closing after the first miss,
reopening) and that run completion is detected **exactly once** when workers finish at the same time.

## Production (AWS)

```
git push main ──▶ GitHub Actions: unit + integration tests ──▶ docker build ──▶ ECR
                                                          └──▶ SSM Run Command ──▶ EC2: deploy/deploy.sh <sha>
```

- **Infrastructure** is Terraform in `infra/` (region `eu-north-1`: the AWS organization's policy allows EC2 only
  there): one EC2 t3.small (Amazon Linux 2023, Docker, no inbound ports at all), an ECR repository, an S3 bucket for
  deploy bundles and backups, IAM roles. GitHub Actions gets into AWS through OIDC (no access keys stored anywhere),
  and only from the `main` branch of this repository. State is local (`infra/terraform.tfstate`, git-ignored).
- **Pipeline** (`.github/workflows/ci.yml`): every push and pull request runs the tests; a push to `main` that passes
  them builds the image (tag = git sha), pushes it to ECR, uploads `deploy/` to S3 and runs `deploy.sh` on the server.
  The deploy log shows up in the Actions run. Rollback: re-run the workflow of an older commit.
- **Server**: `/opt/kvak` holds `deploy/compose.prod.yml` and a `.env` that `deploy.sh` writes from SSM Parameter
  Store (`/kvak/prod/POSTGRES_PASSWORD`, `RABBITMQ_PASSWORD`, `TELEGRAM_BOT_TOKEN`). Every deploy also runs the seed
  script, so a company added to `scripts/seed_companies.py` appears in production with the next push.
- **Backups**: `pg_dump` to `s3://<bucket>/backups/` every night at 03:00 UTC (systemd timer), kept 30 days.
- **Monitoring**, all of it into the admin chat (`FEEDBACK_CHAT_ID`), no e-mail:
  - *From inside* (`services/watchdog/watchdog/health.py`, every 5 minutes): no finished scan for 2 h, half of the
    companies failing in the last run, a company `degraded` or without a successful scan for 6 h (not `disabled`
    ones), a digest that has not gone out for 15 minutes or did not reach some chats (`scan_runs.digest_failed`),
    `stats.json` on the site older than 30 minutes (`STATS_CHECK_URL`). Open problems live in the `alerts` table:
    each one is reported once when it starts and once when it is over, all changes of a check in one message.
  - *From outside* (`infra/monitoring.tf`): `deploy/heartbeat.sh` sends `Kvak/ScanAgeMinutes` to CloudWatch every
    5 minutes (from `kvak-stats.timer`); an alarm fires when it is over 150 or missing for 15 minutes (server, Docker,
    the DB or the timer down). EC2 status check alarms recover or reboot the instance. Alarms go through SNS to the
    `kvak-alarm-telegram` Lambda (`infra/lambda/alarm_telegram.py`), which posts them to the same chat.
- **Landing page** (kvak.me, repository `kvak-frontend`): a private S3 bucket behind CloudFront (`infra/site.tf`).
  Every 5 minutes `kvak-stats.timer` runs `deploy/publish_stats.sh`: `python -m api.export_stats` inside the api
  container builds the stats (`kvak_common/public_stats.py`, relevant vacancies only, nothing about subscribers) and
  uploads them to `s3://<site bucket>/stats/stats.json`. The page reads that file from its own origin, so the API
  stays closed to the internet. The server may write only `stats/*` in that bucket; the bucket name reaches it as the
  SSM parameter `/kvak/prod/SITE_BUCKET` (created by Terraform). The domain (`site_domain`, default `kvak.me`) gets a
  Route 53 zone, an ACM certificate in `us-east-1` and A/AAAA records from Terraform, in two steps: `terraform apply`,
  put `terraform output site_name_servers` at the registrar, then `terraform apply -var site_dns_ready=true` (validates
  the certificate and attaches the domain to CloudFront). The page is uploaded by the kvak-frontend repository's
  GitHub Actions through the `kvak-github-site-deploy` role, which cannot touch `stats/`. Locally the same data is
  served by `GET /public/stats` (CORS: `PUBLIC_CORS_ORIGINS`).
- **Access** (no SSH): `aws ssm start-session --target <instance-id> --region eu-north-1`, then
  `cd /opt/kvak && sudo docker compose -f compose.prod.yml ps`. API: `aws ssm start-session --target <instance-id>
  --document-name AWS-StartPortForwardingSession --parameters portNumber=8000,localPortNumber=8000`, then
  http://localhost:8000/docs (needs the Session Manager plugin).
- **Do not run the local stack with the production bot token**: two bots on one token conflict, and two notifiers
  send every digest twice. Use a separate test bot for local runs, or leave `TELEGRAM_BOT_TOKEN` empty.

From scratch: `cd infra && terraform apply`, put the three parameters into SSM (`aws ssm put-parameter --type
SecureString ...`), set the repository variables `AWS_REGION`, `AWS_DEPLOY_ROLE_ARN`, `ECR_REPOSITORY_URL`,
`DEPLOY_BUCKET`, `PROD_INSTANCE_ID` from `terraform output`, push.

## Supported ATS

| ATS | `board_token` | Requests per scan | Notes |
|---|---|---|---|
| greenhouse | board token | 1 | `ats_region=eu` tries `boards-api.eu.greenhouse.io` first, but that host currently has no DNS record, so the scan fails on a network error instead of falling back; EU boards are also served by the global host, so use `global` |
| lever | slug | 1 | `ats_region=eu` for `jobs.eu.lever.co` |
| ashby | board name | 1 | the location is the primary one plus `secondaryLocations` (Kraken and Payward list Cyprus only there); the digest shortens a long list to the first places, Cyprus first |
| workable | subdomain `apply.workable.com/<token>` | 1 | duplicates across locations are merged; Cloudflare may answer 429 (retried later) |
| recruitee | subdomain or career page domain | 1 | **from 2027-02-10 requires `X-Careers-Sites-Token`** (otherwise 401, the adapter fails with a clear message); fallback: the XML feed |
| teamtailor | subdomain or custom domain (`career.example.com`) | 1 per page | JSON Feed `/jobs.json`, paginated via `next_url`; remote/hybrid only in `/jobs.rss` |
| bamboohr | subdomain | 1 + **1 per vacancy** | undocumented widget endpoint; the list has no descriptions |
| smartrecruiters | company identifier (case-sensitive) | 1 per 100 vacancies + **1 per vacancy** | robots.txt on `api.smartrecruiters.com` disallows everyone except LinkedInBot (see below) |
| comeet | `<uid>_<token>`, e.g. `A1.00F_1AF6BCA1AF27A1A35E86B6BC50D0` | 1 | Careers API with `details=true` (descriptions in the same answer). The uid and token are public: the company's career page sends them to the browser (look for `comeet_uid`/`comeet_token`, `COMEET.init({"company-uid": ...})` or a `careers-api` URL in the HTML and scripts). A wrong pair answers 400, which is a permanent error; internal postings (`is_internal`) are skipped |
| pinpoint | subdomain `<token>.pinpointhq.com` or custom domain | 1 | public `/postings.json` with every open posting and its full text (robots.txt allows it); no publication date, so `posted_at` stays empty |
| rippling | slug in `ats.rippling.com/<token>/jobs` | 1 per 100 vacancies + **1 per vacancy** | `/api/v2/board/<token>/jobs` has no descriptions and repeats a job once per location (merged by id); the description and date come from the job page's `__NEXT_DATA__` |
| hibob | subdomain in `<token>.careers.hibob.com` | 1 | `GET /api/job-ad` on the careers host with the header `companyIdentifier: <token>` (what the careers app sends): full texts, department, workspace type, `postingLocations` (the top-level site/country when empty); the job page is `/jobs/<id>` |
| zohorecruit | subdomain in `<token>.zohorecruit.eu` (`ats_region=eu`) or `.zohorecruit.com` (`global`) | 1 + **1 per vacancy** | public `/recruit/v2/public/Job_Openings?pagename=Careers&source=CareerSite` (what the `embed_jobs.js` widget on a company site reads: no texts; `Publish=false` = position filled, skipped) and `/Job_Openings/<id>` with the same query (description, `Date_Opened`, `Job_Location_Options`; a vanished job answers 204). The wrong data centre answers 403 `ORG_NOT_FOUND`. To find the token, look for `rec_embed_js.load({site: "https://<token>.zohorecruit.eu"})` on the career page |

Common safeguards: tokens are validated with regexes (no `/`, `@`, `:` can be injected into a host name), `next_url`
is only followed to the same host over https, the number of pages is capped, vacancy details are fetched with capped
concurrency (5), a vacancy that disappears between the list and its details (404) is skipped, and any other detail
error retries the scan (so no "versions" without descriptions are created).

**Kill switch:** `DISABLED_ATS=smartrecruiters,workable` in `.env` stops scanning the listed platforms
(their run items get `failed` with an explanation).

**SmartRecruiters and robots.txt.** The Posting API is documented as public, but robots.txt on `api.smartrecruiters.com`
disallows crawling for everyone except LinkedInBot. Whether to use it is your call; if you don't want to, add
`smartrecruiters` to `DISABLED_ATS`. For BambooHR and SmartRecruiters, one scan of a large board means hundreds of
requests: optimisation (caching descriptions by id, polling less often) is planned.

To try the adapters on real data: `make seed-smoke` adds small public Workable, Recruitee and Teamtailor boards.

## Adding a new ATS

1. `services/scan_worker/scan_worker/adapters/<ats>.py`: a class with `candidate_urls()` and a pure `parse()`.
2. Register it in `adapters/__init__.py` and add the name to `SUPPORTED_ATS` (`kvak_common/models.py`);
   the API takes the allowed values from there (the `test_registry_matches_supported_ats` test reminds you if you forget).
   If you need pagination or a request per vacancy, override `fetch()` (example: `smartrecruiters.py`).
3. Record real traffic: `PYTHONPATH=libs/common:services/scan_worker python3 scripts/record_fixture.py <ats> <token>`
   (records every request the adapter makes, including pages and details) and replay it in a test with `load_recording(...)`.

## Good to know

- **Fixtures for the original ATS adapters in `tests/fixtures` were written by hand** from format descriptions
  (documentation and third-party write-ups), not recorded from live services. Record real ones with
  `scripts/record_fixture.py` and compare the fields, especially for BambooHR (the `/careers/{id}/detail` answer format
  was reconstructed from third-party descriptions) and Teamtailor. The fixtures for custom sites (`site_*.json`,
  `bolt_positions.html`) Comeet (`comeet_positions.json`) and Pinpoint (`pinpoint_postings.json`) and Rippling (`rippling_nexcess.json`) and HiBob (`hibob_altery.json`) and Zoho Recruit (`zohorecruit_p9dt.json`) are trimmed real traffic.
- `scripts/seed_companies.py` mirrors the companies table of the running instance, so every token in it has been
  confirmed by a successful scan.
- Reliability: ack after commit; redelivering a message is safe (an item is only taken while `pending`);
  a network failure → retry through the `scan.company.retry` queue (TTL 30 s) up to `MAX_ATTEMPTS`, then the item is
  `failed`; a vacancy is closed after **two** successful runs without it, and on an empty answer or a drop of more than
  50% in the vacancy count the result is not applied (the company becomes `degraded`).
- `RETRY_DELAY_MS` sets the queue TTL; if you change it on a running broker, delete the `scan.company.retry` queue
  (RabbitMQ does not allow redeclaring a queue with different arguments).
- Next steps: Extractor (skills/seniority), Matcher, per-subscriber filters in the bot, Alembic instead of the simple migration runner.

## Companies' own career pages (`ats_type=custom`)

For companies without an ATS whose job list can be fetched with a plain GET. Here `board_token` is the key of a scraper
in `services/scan_worker/scan_worker/adapters/sites/` (e.g. `bolt`). The site URL is fixed in code, not in the DB, so
`board_token` cannot point the worker at an arbitrary address.

| Site | `board_token` | Requests per scan | Where the data comes from |
|---|---|---|---|
| Bolt | `bolt` | 1 | Next.js flight data (`"parsedJobs"`): every role, although the HTML links only 20; short description (the full text is only on each role's page) |
| Playrix | `playrix` | 2 | The site's JSON API (`/api/v1/index.php`, `job/getList` + `job/getSectionList`). Needs **POST**: a GET on the same URL returns empty descriptions. Hidden postings are skipped |
| Nexters (GDEV) | `nexters` | 1 + 1 per vacancy | JSON:API `/back/api/vacancies` (list without descriptions) and `/back/api/vacancies/{slug}`; the API has no locations |
| WiseBits | `wisebits` | 1 + 1 per vacancy | `__NEXT_DATA__` of the home page (list) and of `/vacancies/{id}-{slug}` (description); `/api/*` is disallowed in robots.txt, so the pages are read |
| Spotware (cTrader) | `spotware` | 1 + 1 per vacancy | HTML: `<article wire:key="vacancy-N">` cards on `/jobs`, description in `div.prose` |
| FXBO | `fxbo` | 1 + 1 per vacancy | HTML: `a.vacancy-item` (locations in `data-division`), description in `div.text-content` |
| G5 Games | `g5` | 1 + 1 per location | HTML: one page per location; a vacancy open in several locations is merged by id; short description (from the list) |
| Fanzino | `fanzino` | 1 + 1 per vacancy | Tilda site: on `/careers` a record (`<div id="rec…">`) with one internal link, a title and a place is a vacancy (the slug is its id); description from the Tilda cards (t846) of the vacancy page |
| Albourne Partners | `albourne` | 1 | HTML: `div.job-container-box` on `/albourne/workwithus` (title, office from the flag image, department tag, `vacancyNo` of the Salesforce application page = id); the description is the tooltip summary, the full text is only on Salesforce |
| Nekki | `nekki` | 1 + 1 per vacancy | WordPress: `li.vacations-tab__item` on the home page (title in `b.link__accent`, then the place; the `/vacancy/<slug>/` slug is the id; a job repeats in each department tab); description from `section.requirements` of the vacancy page |
| MY.GAMES | `mygames` | 1 + 1 per vacancy | Nuxt: the `__NUXT_DATA__` state of `/all` lists `{id, job_title, town_id}`, the vacancy page `/<id>` has `header`, `body`, `requirements`, `conditions` (HTML). Town names are not in the page: town 398 is mapped to Remote, an unknown town gets no location |
| FunCorp | `funcorp` | 1 | Nuxt: the home page's `__NUXT_DATA__` holds the teams (`{title, path, vacancies}`) and each vacancy with its full text (`{title, url, location, content}`, `published_at` in the CMS copy); the `url` slug is the id, the team is the department |
| Axlebolt | `axlebolt` | 1 + 1 per vacancy | HostCMS: `div.vacancy__content__el` on `/vacancies/` (the Russian page: the English one misses jobs), link `/vacancies/<category>/<slug>/` = id, "<department> / Удаленно\|В офисе"; an on-site job names no office (Limassol or Almaty), so it gets no location; description from `div.vacancy__content__description` |
| Eurobank Cyprus | `eurobank-cyprus` | 2 + 1 per vacancy | Sitecore + Vue: the page `/en/group/open-vacancies` is requested first only for its session cookie (without it the API answers 500), then **POST** `/api/Vacancies/VacanciesListFetchData` `{page, pageSize, departments: [], locations: []}` gives id, title, department (`tag`), town and the job page link; description from `article.b-article` of the job page. The date on the job page is the closing date, so `posted_at` stays empty |
| Amdocs | `amdocs-cyprus` | 1 per 10 vacancies + 1 per vacancy | Eightfold `/api/pcsx/search?location=Cyprus` and `/api/pcsx/position_details` (both paths allowed in robots.txt); Cyprus only, otherwise it is thousands of vacancies |

Not connected: **Revolut** and **CFI** (both answer with a Cloudflare challenge), **Mitrade** (no job list of its own,
only LinkedIn/Seek), **3CX** (vacancies on Odoo, `ops.3cx.com/jobs`, currently empty: no markup to check against),
**Equiti** (SAP SuccessFactors career portal: no adapter yet).

Adding a site:
1. Download the page (`curl -A ... <url>`) and find where the data lives. Helpers in `adapters/pages.py`:
   `json_ld(html, "JobPosting")` (schema.org, the most stable option), `next_data(html)` (Next.js pages router),
   `next_flight_text(html)` + `json_values(text, key)` (Next.js app router and inline JSON state).
   For server-rendered markup without data: `elements(html, cls)` (every element with a CSS class, e.g. job cards) and
   `inner_html(html, cls)` (the description block). A SPA often has a JSON API behind it: look for `fetch(`/`/api/` in the JS bundle.
2. `adapters/sites/<site>.py`: a `SiteScraper` subclass with `key`, `url` and a pure `parse(html)`; for pagination or
   detail pages override `fetch()` and request details through `self.details(...)` (concurrency 3, a 404 is skipped,
   other errors fail the scan). Register it in `sites/__init__.py`.
3. If the data is missing from the page, raise `AdapterError` instead of returning an empty list: an empty answer
   would close all of the company's vacancies.
4. Fixture: trimmed real traffic in `tests/fixtures/site_<key>.json` (`load_recording` format, HTML in the `text` field,
   POST requests keyed as `"POST <url>"`), test in `tests/unit/test_custom_sites.py`.
   To record the full traffic: `scripts/record_fixture.py custom <key>` (HTML is stored in the `text` field).

**Bot protection.** If a site answers with a JS challenge (Cloudflare: the `cf-mitigated: challenge` header or a
`/cdn-cgi/challenge-platform/` page), `get_html()` raises `BlockedByBotProtection`: a permanent error, no retries.
Such sites (e.g. revolut.com/careers) cannot be scanned with a plain GET, and we do not try to bypass the protection.
First check whether one of the supported ATS is behind the career page ("Apply" links often lead to
greenhouse/lever/ashby/workable) and connect the company through it.
