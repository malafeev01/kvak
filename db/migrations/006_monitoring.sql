-- Monitoring (watchdog/health.py): the open alerts, so each problem is reported once when it starts and once when
-- it is over; and how many chats a run's digest could not reach (set by the notifier, NULL = nothing was sent).
CREATE TABLE alerts (
  key       TEXT PRIMARY KEY,          -- e.g. scan:stale, company:12
  message   TEXT NOT NULL,             -- HTML, as sent to the admin chat
  opened_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE scan_runs ADD COLUMN digest_failed INT;
