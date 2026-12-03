-- /feedback in the bot: problems, requests to add a company. A copy goes to the admin chat (FEEDBACK_CHAT_ID);
-- a reply to that copy is delivered to the author and stored as the answer.
CREATE TABLE feedback (
  id               BIGSERIAL PRIMARY KEY,
  chat_id          BIGINT NOT NULL,
  chat_type        TEXT NOT NULL,
  user_id          BIGINT,
  username         TEXT,
  name             TEXT,
  language         TEXT NOT NULL,
  text             TEXT NOT NULL,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  admin_message_id BIGINT,            -- the copy in the admin chat
  answer           TEXT,
  answered_at      TIMESTAMPTZ
);
CREATE INDEX feedback_chat_idx ON feedback (chat_id, created_at);
CREATE INDEX feedback_open_idx ON feedback (created_at) WHERE answered_at IS NULL;
