-- language of the bot's replies and of the digest for a chat: 'ru' when the Telegram app language is ru*, else 'en'.
-- Existing chats keep Russian: they subscribed when the bot spoke only Russian.
ALTER TABLE subscribers ADD COLUMN language TEXT NOT NULL DEFAULT 'ru' CHECK (language IN ('ru', 'en'));
