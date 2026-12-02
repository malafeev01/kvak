CREATE TABLE companies (
  id                SERIAL PRIMARY KEY,
  name              TEXT NOT NULL,
  ats_type          TEXT NOT NULL,                       -- greenhouse | lever | ashby
  ats_region        TEXT NOT NULL DEFAULT 'global',      -- global | eu
  board_token       TEXT NOT NULL,
  careers_url       TEXT,
  domain            TEXT,
  city              TEXT,
  status            TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','degraded','disabled')),
  suspicious_streak INT NOT NULL DEFAULT 0,
  last_polled_at    TIMESTAMPTZ,
  last_ok_at        TIMESTAMPTZ,
  last_count        INT NOT NULL DEFAULT 0,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (ats_type, ats_region, board_token)
);

CREATE TABLE scan_runs (
  id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  started_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at             TIMESTAMPTZ,
  status                  TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running','completed','partial')),
  total                   INT NOT NULL,
  completion_published_at TIMESTAMPTZ,   -- run.completed message was sent to the broker
  notified_at             TIMESTAMPTZ    -- digest was sent
);

CREATE TABLE scan_run_items (
  run_id        UUID NOT NULL REFERENCES scan_runs(id) ON DELETE CASCADE,
  company_id    INT  NOT NULL REFERENCES companies(id),
  status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','done','failed')),
  attempts      INT  NOT NULL DEFAULT 0,
  error         TEXT,
  vacancies_seen INT,
  new_count     INT,
  closed_count  INT,
  started_at    TIMESTAMPTZ,
  finished_at   TIMESTAMPTZ,
  PRIMARY KEY (run_id, company_id)
);

CREATE TABLE vacancies (
  id              BIGSERIAL PRIMARY KEY,
  company_id      INT NOT NULL REFERENCES companies(id),
  external_id     TEXT NOT NULL,
  title           TEXT NOT NULL,
  location        TEXT,
  work_mode       TEXT,
  department      TEXT,
  url             TEXT NOT NULL,
  posted_at       TIMESTAMPTZ,
  first_seen_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  missed_runs     INT NOT NULL DEFAULT 0,
  first_missed_at TIMESTAMPTZ,
  closed_at       TIMESTAMPTZ,
  UNIQUE (company_id, external_id)
);
CREATE INDEX vacancies_open_idx ON vacancies (company_id) WHERE closed_at IS NULL;

CREATE TABLE vacancy_versions (
  id           BIGSERIAL PRIMARY KEY,
  vacancy_id   BIGINT NOT NULL REFERENCES vacancies(id),
  run_id       UUID REFERENCES scan_runs(id) ON DELETE SET NULL,
  content_hash TEXT NOT NULL,
  title        TEXT NOT NULL,
  location     TEXT,
  work_mode    TEXT,
  department   TEXT,
  description  TEXT,
  valid_from   TIMESTAMPTZ NOT NULL DEFAULT now(),
  valid_to     TIMESTAMPTZ                        -- NULL = current version
);
CREATE UNIQUE INDEX vacancy_versions_current_idx ON vacancy_versions (vacancy_id) WHERE valid_to IS NULL;
CREATE INDEX vacancy_versions_history_idx ON vacancy_versions (vacancy_id, valid_from);

CREATE TABLE vacancy_events (
  id          BIGSERIAL PRIMARY KEY,
  vacancy_id  BIGINT NOT NULL REFERENCES vacancies(id),
  company_id  INT NOT NULL REFERENCES companies(id),
  run_id      UUID REFERENCES scan_runs(id) ON DELETE SET NULL,
  type        TEXT NOT NULL CHECK (type IN ('new','changed','closed','reopened')),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  notified_at TIMESTAMPTZ
);
CREATE INDEX vacancy_events_run_idx ON vacancy_events (run_id);
CREATE INDEX vacancy_events_pending_idx ON vacancy_events (created_at) WHERE notified_at IS NULL;

CREATE TABLE company_daily_stats (
  company_id   INT  NOT NULL REFERENCES companies(id),
  day          DATE NOT NULL,
  open_count   INT  NOT NULL,
  new_count    INT  NOT NULL DEFAULT 0,
  closed_count INT  NOT NULL DEFAULT 0,
  PRIMARY KEY (company_id, day)
);
