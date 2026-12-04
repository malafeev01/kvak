-- Where a subscriber came from: the payload of t.me/<bot>?start=<source> (threads, site, site-linkedin, ...),
-- kept from the first /start. NULL = no payload (found the bot by name, a forwarded link without a tag).
ALTER TABLE subscribers ADD COLUMN source TEXT;
