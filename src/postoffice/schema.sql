-- Agent Post Office schema. Tables follow docs/design.md, "Data model".
-- Every statement is idempotent: db.connect applies this file on each open.

CREATE TABLE IF NOT EXISTS boxes (
  box_id        TEXT PRIMARY KEY,          -- 'claude_code', 'duet', 'grokbot', 'troy', ...
  display_name  TEXT NOT NULL,
  card_json     TEXT,                      -- Agent Card-style profile: what this agent can do
  notify_kind   TEXT,                      -- 'none' | 'channel' | 'webhook' | 'file' | 'session_message'
  notify_target TEXT,                      -- URL, path or session ref; NULL when none
  active        INTEGER NOT NULL DEFAULT 1,
  door          TEXT NOT NULL DEFAULT 'internal' -- 'internal' | 'tunnel': the one listener its tokens work on
);

CREATE TABLE IF NOT EXISTS repos (
  repo_id       TEXT PRIMARY KEY,          -- short name, e.g. 'oig-mcp'
  path          TEXT NOT NULL,             -- absolute path on the Mini
  remote        TEXT,                      -- git remote URL, for matching
  description   TEXT,                      -- short description returned by list_repos
  active        INTEGER NOT NULL DEFAULT 1 -- 0 = deactivated: kept, but unseen outside admin
);

-- The boxes a box may write to while its door is 'tunnel'; none listed allows no one.
CREATE TABLE IF NOT EXISTS allowed_recipients (
  box_id        TEXT NOT NULL REFERENCES boxes(box_id),
  recipient_box TEXT NOT NULL REFERENCES boxes(box_id),
  PRIMARY KEY (box_id, recipient_box)
);

CREATE TABLE IF NOT EXISTS credentials (
  token_hash    TEXT PRIMARY KEY,          -- sha256 of bearer token; raw token never stored
  box_id        TEXT NOT NULL REFERENCES boxes(box_id),
  label         TEXT,                      -- 'claude-code stdio', 'duet connector'
  created_at    TEXT NOT NULL,
  revoked_at    TEXT                       -- NULL = live
);

CREATE TABLE IF NOT EXISTS messages (
  message_id    TEXT PRIMARY KEY,          -- ULID, sortable
  thread_id     TEXT NOT NULL,             -- coined on first send, reused on reply
  in_reply_to   TEXT REFERENCES messages(message_id),
  sender_box    TEXT NOT NULL REFERENCES boxes(box_id),   -- stamped from credential, never from input
  origin        TEXT NOT NULL,             -- 'agent' | 'email' | 'imessage' | 'cli'
  kind          TEXT NOT NULL,             -- 'note' | 'task' | 'admin' | 'access_request' | 'access_result'
  repo_id       TEXT REFERENCES repos(repo_id),           -- required for kind='task' aimed at a repo agent
  summary       TEXT NOT NULL,             -- one line, cheap context (from agent-comms)
  parts_json    TEXT NOT NULL,             -- A2A v1.0 Parts: each exactly one of text | data | url; files are url 'blob:sha256:<hex>'
  task_id       TEXT,                      -- NULL, or the task this message starts or reports on (= message_id on a task)
  task_state    TEXT,                      -- NULL or submitted|working|input_required|auth_required|completed|failed|canceled|rejected
  response_expected INTEGER,               -- NULL = unknown, 0/1
  created_at    TEXT NOT NULL,
  expires_at    TEXT
);

CREATE INDEX IF NOT EXISTS messages_task_id ON messages(task_id);
-- Serves mail.OWED: has the recipient sent anything later in this thread?
CREATE INDEX IF NOT EXISTS messages_thread_id ON messages(thread_id, sender_box, created_at);

CREATE TABLE IF NOT EXISTS deliveries (
  message_id    TEXT NOT NULL REFERENCES messages(message_id),
  recipient_box TEXT NOT NULL REFERENCES boxes(box_id),
  recipient_repo TEXT REFERENCES repos(repo_id),          -- NULL = any session of that box
  read_at       TEXT,
  acked_at      TEXT,                      -- ack = handled; replaces agent-comms archive/
  notified_at   TEXT,
  PRIMARY KEY (message_id, recipient_box)
);

CREATE TABLE IF NOT EXISTS blobs (
  blob_id       TEXT PRIMARY KEY,          -- sha256 of content
  filename      TEXT NOT NULL,
  media_type    TEXT NOT NULL,
  size_bytes    INTEGER NOT NULL,
  uploaded_by   TEXT NOT NULL REFERENCES boxes(box_id),
  created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS blob_uploads (
  blob_id       TEXT NOT NULL REFERENCES blobs(blob_id),
  box_id        TEXT NOT NULL REFERENCES boxes(box_id),   -- every box that uploaded it
  filename      TEXT NOT NULL,             -- this box's own filename and media type
  media_type    TEXT NOT NULL,
  created_at    TEXT NOT NULL,
  PRIMARY KEY (blob_id, box_id)
);

CREATE TABLE IF NOT EXISTS access_requests (
  request_id    TEXT PRIMARY KEY,          -- short id, phone-typeable (see Security)
  message_id    TEXT NOT NULL REFERENCES messages(message_id),
  requester_box TEXT NOT NULL REFERENCES boxes(box_id),   -- stamped from credential
  executor_box  TEXT NOT NULL REFERENCES boxes(box_id),   -- e.g. 'grokbot'
  tier          INTEGER NOT NULL,          -- 0 auto, 1 Troy approves, 2 Troy approves each action
  scope_json    TEXT NOT NULL,             -- paths, operations, question
  status        TEXT NOT NULL,             -- pending|approved|denied|done|expired
  decided_by    TEXT,                      -- 'policy' or 'troy'
  decided_at    TEXT,
  result_hash   TEXT                       -- sha256 of what was returned; content not logged
);

CREATE TABLE IF NOT EXISTS screenings (
  message_id    TEXT PRIMARY KEY REFERENCES messages(message_id),
  status        TEXT NOT NULL,             -- queued|clear|flagged|unscreened|certified|released|rejected
  rules         TEXT,                      -- JSON list of rule ids from the verdict
  reason        TEXT,                      -- the model's one sentence; shown to Troy only
  rules_sha256  TEXT,                      -- the postal rules file the verdict used
  model         TEXT,                      -- model id reported by the endpoint
  screened_at   TEXT,
  decided_by    TEXT,                      -- 'troy' for release and reject; NULL otherwise
  decided_at    TEXT
);

-- Troy's own marks on the postmaster's verdicts (postoffice postmaster review).
CREATE TABLE IF NOT EXISTS screening_reviews (
  message_id  TEXT PRIMARY KEY REFERENCES messages(message_id),
  mark        TEXT NOT NULL CHECK (mark IN ('agree', 'too-strict', 'too-lenient')),
  note        TEXT,                      -- Troy's own words, at most 200 characters; never audited
  reviewed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
  key           TEXT PRIMARY KEY,          -- 'pin_hash' | 'pin_failures' | 'pin_locked_until'
  value         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
  id            INTEGER PRIMARY KEY,
  at            TEXT NOT NULL,
  box_id        TEXT,                      -- caller, from credential
  action        TEXT NOT NULL,             -- send|check|read|ack|put_file|get_file|access_*|auth_fail|notify
  message_id    TEXT,
  detail        TEXT
);

-- The audit log is append-only: inserts are allowed, updates and deletes abort.
-- REPLACE deletes the old row without firing delete triggers, so an insert
-- that reuses an existing id aborts too.
-- An insert that omits id sees NEW.id = -1 in a BEFORE trigger, so a stored
-- row with id -1 would make audit_log_no_replace abort every later auto-id
-- insert. audit_log_positive_id rejects ids of 0 or less to prevent that; it
-- must be AFTER INSERT, the first point where NEW.id is the assigned id.
CREATE TRIGGER IF NOT EXISTS audit_log_no_update
BEFORE UPDATE ON audit_log
BEGIN
  SELECT RAISE(ABORT, 'audit_log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS audit_log_no_delete
BEFORE DELETE ON audit_log
BEGIN
  SELECT RAISE(ABORT, 'audit_log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS audit_log_no_replace
BEFORE INSERT ON audit_log
WHEN EXISTS (SELECT 1 FROM audit_log WHERE id = NEW.id)
BEGIN
  SELECT RAISE(ABORT, 'audit_log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS audit_log_positive_id
AFTER INSERT ON audit_log
WHEN NEW.id <= 0
BEGIN
  SELECT RAISE(ABORT, 'audit_log id must be positive');
END;
