-- Telegram chats subscribed to the digest (people via /start in the bot, or groups the bot was added to)
CREATE TABLE subscribers (
  chat_id         BIGINT PRIMARY KEY,
  chat_type       TEXT NOT NULL,                 -- private | group | supergroup | channel | legacy (TELEGRAM_CHAT_ID)
  username        TEXT,
  title           TEXT,                          -- first name for people, title for groups
  active          BOOLEAN NOT NULL DEFAULT true,
  subscribed_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  unsubscribed_at TIMESTAMPTZ
);
CREATE INDEX subscribers_active_idx ON subscribers (chat_id) WHERE active;

-- which chat already got the digest of which run: a crash mid-broadcast does not resend to everyone
CREATE TABLE digest_deliveries (
  run_id  UUID   NOT NULL REFERENCES scan_runs(id) ON DELETE CASCADE,
  chat_id BIGINT NOT NULL,
  sent_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (run_id, chat_id)
);
