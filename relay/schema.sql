-- Elakku relay queue (Cloudflare D1). Times are Unix seconds.
CREATE TABLE IF NOT EXISTS inbox (
  update_id INTEGER PRIMARY KEY,   -- Telegram update_id; negative = Mini App swipe
  body TEXT NOT NULL,              -- the update as JSON
  at INTEGER NOT NULL,             -- when the relay received it
  taken_at INTEGER,                -- last time Elakku pulled it (lease 120 s)
  done INTEGER NOT NULL DEFAULT 0  -- 1 once Elakku acked it
);
CREATE INDEX IF NOT EXISTS inbox_done_id ON inbox (done, update_id);
CREATE TABLE IF NOT EXISTS deck (
  id INTEGER PRIMARY KEY,          -- always 1: the current swipe deck
  body TEXT NOT NULL,              -- the deck as JSON
  at INTEGER NOT NULL
);
