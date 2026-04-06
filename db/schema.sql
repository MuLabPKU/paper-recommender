CREATE TABLE IF NOT EXISTS user_profiles (
    id              INTEGER PRIMARY KEY,
    scholar_id      TEXT NOT NULL,
    interests_json  TEXT NOT NULL,
    top_papers_json TEXT NOT NULL,
    fetched_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS papers (
    arxiv_id        TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    abstract        TEXT NOT NULL,
    authors_json    TEXT NOT NULL,
    url             TEXT NOT NULL,
    categories_json TEXT NOT NULL,
    submitted_date  DATE NOT NULL,
    summary         TEXT,
    fetched_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS recommendations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    arxiv_id        TEXT NOT NULL REFERENCES papers(arxiv_id),
    run_date        DATE NOT NULL,
    relevance_score REAL NOT NULL,
    composite_score REAL NOT NULL,
    rank_reason     TEXT,
    reputation_score REAL NOT NULL DEFAULT 0,
    reputation_meta  TEXT,
    UNIQUE(arxiv_id, run_date)
);

CREATE TABLE IF NOT EXISTS votes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    arxiv_id        TEXT NOT NULL REFERENCES papers(arxiv_id),
    vote            INTEGER NOT NULL CHECK(vote IN (-1, 1)),
    voted_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(arxiv_id)
);

-- Multi-dimensional ratings (1-5, 0 = not rated for that dimension)
-- Used to train ML preference model for next-day recommendations
CREATE TABLE IF NOT EXISTS ratings (
    arxiv_id        TEXT PRIMARY KEY REFERENCES papers(arxiv_id),
    relevance       INTEGER CHECK(relevance BETWEEN 1 AND 5),
    quality         INTEGER CHECK(quality BETWEEN 1 AND 5),
    novelty         INTEGER CHECK(novelty BETWEEN 1 AND 5),
    rated_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS topic_signals (
    topic           TEXT PRIMARY KEY,
    upvote_count    INTEGER NOT NULL DEFAULT 0,
    downvote_count  INTEGER NOT NULL DEFAULT 0,
    last_updated    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS author_signals (
    author_name     TEXT PRIMARY KEY,
    upvote_count    INTEGER NOT NULL DEFAULT 0,
    downvote_count  INTEGER NOT NULL DEFAULT 0,
    last_updated    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Single-row table holding the user's local profile.
-- All fields are optional; the pipeline uses whatever is filled in.
-- Nothing is sent anywhere — data stays in data/papers.db on this machine.
CREATE TABLE IF NOT EXISTS local_profile (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    scholar_id      TEXT    NOT NULL DEFAULT '',
    display_name    TEXT    NOT NULL DEFAULT '',
    bio             TEXT    NOT NULL DEFAULT '',
    interests_json  TEXT    NOT NULL DEFAULT '[]',
    own_papers_json TEXT    NOT NULL DEFAULT '[]',
    updated_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);


CREATE TABLE IF NOT EXISTS daily_digests (
    run_date    DATE PRIMARY KEY,
    digest_json TEXT NOT NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_recommendations_run_date
    ON recommendations(run_date, composite_score DESC);

CREATE INDEX IF NOT EXISTS idx_votes_voted_at
    ON votes(voted_at DESC);

-- Papers the user has manually seeded as positive examples.
-- Used as strong positive signal in both ML training and LLM prompt.
-- Source: 'arxiv' (fetched by ID/URL), 'pdf' (uploaded file), 'manual' (typed in)
CREATE TABLE IF NOT EXISTS seeded_papers (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title        TEXT NOT NULL,
    abstract     TEXT NOT NULL DEFAULT '',
    authors_json TEXT NOT NULL DEFAULT '[]',
    source       TEXT NOT NULL DEFAULT 'manual',
    source_id    TEXT,   -- arXiv ID if source='arxiv'
    added_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
