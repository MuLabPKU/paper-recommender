import sqlite3
import json
import os
from contextlib import contextmanager
from datetime import date, datetime
from config import DB_PATH


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    schema_path = os.path.join(os.path.dirname(__file__), "schema.sql")
    with get_db() as conn:
        with open(schema_path) as f:
            conn.executescript(f.read())


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# --- Local profile (primary source of truth for recommendations) ---

def get_local_profile() -> dict:
    """Return the local profile row, or defaults if not yet set."""
    with get_db() as conn:
        row = conn.execute("SELECT * FROM local_profile WHERE id = 1").fetchone()
        if row is None:
            return {
                "scholar_id": "",
                "display_name": "",
                "bio": "",
                "interests": [],
                "own_papers": [],
            }
        return {
            "scholar_id": row["scholar_id"],
            "display_name": row["display_name"],
            "bio": row["bio"],
            "interests": json.loads(row["interests_json"]),
            "own_papers": json.loads(row["own_papers_json"]),
        }


def save_local_profile(scholar_id: str, display_name: str, bio: str,
                        interests: list, own_papers: list):
    with get_db() as conn:
        conn.execute(
            """INSERT INTO local_profile (id, scholar_id, display_name, bio,
                   interests_json, own_papers_json, updated_at)
               VALUES (1, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(id) DO UPDATE SET
                   scholar_id = excluded.scholar_id,
                   display_name = excluded.display_name,
                   bio = excluded.bio,
                   interests_json = excluded.interests_json,
                   own_papers_json = excluded.own_papers_json,
                   updated_at = CURRENT_TIMESTAMP""",
            (scholar_id, display_name, bio,
             json.dumps(interests, ensure_ascii=False),
             json.dumps(own_papers, ensure_ascii=False))
        )


# --- Legacy Scholar cache (kept for backward compat; no longer used by pipeline) ---

def get_cached_profile(scholar_id: str, max_age_days: int = 7):
    with get_db() as conn:
        row = conn.execute(
            """SELECT * FROM user_profiles WHERE scholar_id = ?
               ORDER BY fetched_at DESC LIMIT 1""",
            (scholar_id,)
        ).fetchone()
        if row is None:
            return None
        fetched = datetime.fromisoformat(row["fetched_at"])
        age = (datetime.utcnow() - fetched).days
        if age > max_age_days:
            return None
        return {
            "interests": json.loads(row["interests_json"]),
            "top_papers": json.loads(row["top_papers_json"]),
        }


def save_profile(scholar_id: str, interests: list, top_papers: list):
    with get_db() as conn:
        conn.execute(
            """INSERT INTO user_profiles (scholar_id, interests_json, top_papers_json)
               VALUES (?, ?, ?)""",
            (scholar_id, json.dumps(interests), json.dumps(top_papers))
        )


# --- Papers ---

def upsert_paper(paper: dict):
    with get_db() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO papers
               (arxiv_id, title, abstract, authors_json, url, categories_json, submitted_date)
               VALUES (:arxiv_id, :title, :abstract, :authors_json, :url, :categories_json, :submitted_date)""",
            paper
        )


def get_latest_fetched_arxiv_id() -> str | None:
    """Return the arxiv_id of the most recently fetched paper (by fetched_at)."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT arxiv_id FROM papers ORDER BY fetched_at DESC LIMIT 1"
        ).fetchone()
        return row["arxiv_id"] if row else None


def get_existing_arxiv_ids(ids: list) -> set:
    if not ids:
        return set()
    with get_db() as conn:
        placeholders = ",".join("?" * len(ids))
        rows = conn.execute(
            f"SELECT arxiv_id FROM papers WHERE arxiv_id IN ({placeholders})", ids
        ).fetchall()
        return {r["arxiv_id"] for r in rows}


def save_summary(arxiv_id: str, summary: str):
    with get_db() as conn:
        conn.execute("UPDATE papers SET summary = ? WHERE arxiv_id = ?", (summary, arxiv_id))


def get_paper(arxiv_id: str) -> dict | None:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM papers WHERE arxiv_id = ?", (arxiv_id,)).fetchone()
        if row is None:
            return None
        return dict(row)


# --- Recommendations ---

def save_recommendations(run_date: date, ranked_papers: list):
    with get_db() as conn:
        for p in ranked_papers:
            conn.execute(
                """INSERT OR REPLACE INTO recommendations
                   (arxiv_id, run_date, relevance_score, composite_score, rank_reason,
                    reputation_score, reputation_meta)
                   VALUES (?, ?, ?, ?, ?, 0, NULL)""",
                (p["arxiv_id"], str(run_date), p["relevance_score"], p["composite_score"],
                 p.get("reason"))
            )


def rerank_for_date(run_date: date):
    """Recalculate composite scores using all current vote signals (topics + authors + TF-IDF)."""
    from services.ml_ranker import build_and_predict
    from services.recommender import _author_vote_bonus, _topic_vote_bonus

    topic_signals = get_topic_signals()
    author_signals = get_author_signals()

    with get_db() as conn:
        rows = conn.execute(
            "SELECT arxiv_id, relevance_score FROM recommendations WHERE run_date = ?",
            (str(run_date),)
        ).fetchall()

    all_ids = [r["arxiv_id"] for r in rows]
    tfidf_scores = build_and_predict(all_ids)

    with get_db() as conn:
        for row in rows:
            arxiv_id = row["arxiv_id"]
            base = row["relevance_score"]

            paper = conn.execute("SELECT authors_json FROM papers WHERE arxiv_id = ?",
                                 (arxiv_id,)).fetchone()
            import json as _json
            authors = _json.loads(paper["authors_json"]) if paper else []

            tfidf = tfidf_scores.get(arxiv_id, 0.0)
            author_bonus = _author_vote_bonus(authors, author_signals)
            topic_bonus = _topic_vote_bonus(arxiv_id, topic_signals)

            composite = round(base + tfidf + author_bonus + topic_bonus, 3)
            conn.execute(
                "UPDATE recommendations SET composite_score = ? WHERE arxiv_id = ? AND run_date = ?",
                (composite, arxiv_id, str(run_date))
            )



def get_recommendations_for_date(run_date: date) -> list:
    with get_db() as conn:
        rows = conn.execute(
            """SELECT r.*, p.title, p.abstract, p.authors_json, p.url,
                      p.categories_json, p.submitted_date, p.summary,
                      v.vote
               FROM recommendations r
               JOIN papers p ON p.arxiv_id = r.arxiv_id
               LEFT JOIN votes v ON v.arxiv_id = r.arxiv_id
               WHERE r.run_date = ?
               ORDER BY r.composite_score DESC""",
            (str(run_date),)
        ).fetchall()
        return [dict(r) for r in rows]


def get_available_dates() -> list:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT DISTINCT run_date FROM recommendations ORDER BY run_date DESC LIMIT 30"
        ).fetchall()
        return [r["run_date"] for r in rows]


# --- Votes ---

def get_vote(arxiv_id: str) -> int | None:
    """Returns the current vote (+1/-1) for a paper, or None if not voted."""
    with get_db() as conn:
        row = conn.execute("SELECT vote FROM votes WHERE arxiv_id = ?", (arxiv_id,)).fetchone()
        return row["vote"] if row else None


def record_vote(arxiv_id: str, vote: int):
    """Vote is +1 or -1. Idempotent — overwrites previous vote."""
    with get_db() as conn:
        existing = conn.execute(
            "SELECT vote FROM votes WHERE arxiv_id = ?", (arxiv_id,)
        ).fetchone()

        if existing:
            old_vote = existing["vote"]
            conn.execute(
                "UPDATE votes SET vote = ?, voted_at = CURRENT_TIMESTAMP WHERE arxiv_id = ?",
                (vote, arxiv_id)
            )
            _adjust_topic_signals(conn, arxiv_id, old_vote * -1)
            _adjust_author_signals(conn, arxiv_id, old_vote * -1)
        else:
            conn.execute(
                "INSERT INTO votes (arxiv_id, vote) VALUES (?, ?)", (arxiv_id, vote)
            )

        _adjust_topic_signals(conn, arxiv_id, vote)
        _adjust_author_signals(conn, arxiv_id, vote)


def _adjust_topic_signals(conn, arxiv_id: str, vote: int):
    paper = conn.execute(
        "SELECT title, abstract FROM papers WHERE arxiv_id = ?", (arxiv_id,)
    ).fetchone()
    if not paper:
        return
    topics = _extract_topics(paper["title"] + " " + paper["abstract"])
    for topic in topics:
        if vote > 0:
            conn.execute(
                """INSERT INTO topic_signals (topic, upvote_count, downvote_count, last_updated)
                   VALUES (?, 1, 0, CURRENT_TIMESTAMP)
                   ON CONFLICT(topic) DO UPDATE SET
                     upvote_count = upvote_count + 1,
                     last_updated = CURRENT_TIMESTAMP""",
                (topic,)
            )
        else:
            conn.execute(
                """INSERT INTO topic_signals (topic, upvote_count, downvote_count, last_updated)
                   VALUES (?, 0, 1, CURRENT_TIMESTAMP)
                   ON CONFLICT(topic) DO UPDATE SET
                     downvote_count = downvote_count + 1,
                     last_updated = CURRENT_TIMESTAMP""",
                (topic,)
            )


def get_topic_signals() -> dict:
    """Returns {topic: preference_weight} where weight is in [-1, 1]."""
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM topic_signals").fetchall()
        signals = {}
        for r in rows:
            u, d = r["upvote_count"], r["downvote_count"]
            signals[r["topic"]] = (u - d) / (u + d + 1)
        return signals


def _adjust_author_signals(conn, arxiv_id: str, vote: int):
    paper = conn.execute("SELECT authors_json FROM papers WHERE arxiv_id = ?", (arxiv_id,)).fetchone()
    if not paper:
        return
    authors = json.loads(paper["authors_json"] or "[]")
    # Track first and last author only
    key = []
    if authors:
        key.append(authors[0])
    if len(authors) > 1:
        key.append(authors[-1])
    for author in key:
        _upsert_signal(conn, "author_signals", "author_name", author, vote)



def _upsert_signal(conn, table: str, key_col: str, key_val: str, vote: int):
    if vote > 0:
        conn.execute(
            f"""INSERT INTO {table} ({key_col}, upvote_count, downvote_count, last_updated)
               VALUES (?, 1, 0, CURRENT_TIMESTAMP)
               ON CONFLICT({key_col}) DO UPDATE SET
                 upvote_count = upvote_count + 1, last_updated = CURRENT_TIMESTAMP""",
            (key_val,)
        )
    else:
        conn.execute(
            f"""INSERT INTO {table} ({key_col}, upvote_count, downvote_count, last_updated)
               VALUES (?, 0, 1, CURRENT_TIMESTAMP)
               ON CONFLICT({key_col}) DO UPDATE SET
                 downvote_count = downvote_count + 1, last_updated = CURRENT_TIMESTAMP""",
            (key_val,)
        )


def get_author_signals() -> dict:
    """Returns {author_name: preference_weight} in [-1, 1]."""
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM author_signals").fetchall()
        return {r["author_name"]: (r["upvote_count"] - r["downvote_count"]) / (r["upvote_count"] + r["downvote_count"] + 1)
                for r in rows}



def get_voted_papers() -> tuple[list[str], list[str]]:
    """Returns (liked_arxiv_ids, disliked_arxiv_ids)."""
    with get_db() as conn:
        rows = conn.execute("SELECT arxiv_id, vote FROM votes").fetchall()
        liked = [r["arxiv_id"] for r in rows if r["vote"] == 1]
        disliked = [r["arxiv_id"] for r in rows if r["vote"] == -1]
        return liked, disliked


# --- Multi-dimensional ratings ---

def save_rating(arxiv_id: str, relevance: int | None, quality: int | None, novelty: int | None):
    """Upsert a multi-dimensional rating. None means dimension not rated (preserved if already set)."""
    with get_db() as conn:
        existing = conn.execute(
            "SELECT relevance, quality, novelty FROM ratings WHERE arxiv_id = ?", (arxiv_id,)
        ).fetchone()
        if existing:
            # Merge: only overwrite dimensions that are explicitly provided
            r = relevance if relevance is not None else existing["relevance"]
            q = quality if quality is not None else existing["quality"]
            n = novelty if novelty is not None else existing["novelty"]
            conn.execute(
                "UPDATE ratings SET relevance=?, quality=?, novelty=?, rated_at=CURRENT_TIMESTAMP WHERE arxiv_id=?",
                (r, q, n, arxiv_id)
            )
        else:
            conn.execute(
                "INSERT INTO ratings (arxiv_id, relevance, quality, novelty) VALUES (?, ?, ?, ?)",
                (arxiv_id, relevance, quality, novelty)
            )


def get_rating(arxiv_id: str) -> dict | None:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM ratings WHERE arxiv_id = ?", (arxiv_id,)).fetchone()
        return dict(row) if row else None


def get_votes_with_titles() -> list[dict]:
    """Returns all votes joined with paper text for ML training."""
    with get_db() as conn:
        rows = conn.execute(
            """SELECT v.arxiv_id, v.vote, p.title, p.abstract, p.authors_json
               FROM votes v JOIN papers p ON p.arxiv_id = v.arxiv_id
               ORDER BY v.voted_at DESC"""
        ).fetchall()
        return [dict(r) for r in rows]


def get_all_ratings() -> list[dict]:
    """Returns all ratings with paper text for ML training."""
    with get_db() as conn:
        rows = conn.execute(
            """SELECT r.*, p.title, p.abstract, p.authors_json
               FROM ratings r JOIN papers p ON p.arxiv_id = r.arxiv_id
               WHERE r.relevance IS NOT NULL OR r.quality IS NOT NULL OR r.novelty IS NOT NULL
               ORDER BY r.rated_at DESC"""
        ).fetchall()
        return [dict(r) for r in rows]


def get_ratings_history(limit: int = 100) -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            """SELECT r.*, p.title, p.url, p.submitted_date
               FROM ratings r JOIN papers p ON p.arxiv_id = r.arxiv_id
               ORDER BY r.rated_at DESC LIMIT ?""",
            (limit,)
        ).fetchall()
        return [dict(r) for r in rows]



# --- Seeded papers (user-uploaded favorites) ---

def add_seeded_paper(title: str, abstract: str, authors: list[str],
                     source: str, source_id: str | None = None) -> int:
    with get_db() as conn:
        cur = conn.execute(
            """INSERT INTO seeded_papers (title, abstract, authors_json, source, source_id)
               VALUES (?, ?, ?, ?, ?)""",
            (title.strip(), abstract.strip(),
             json.dumps(authors, ensure_ascii=False), source, source_id)
        )
        return cur.lastrowid


def get_seeded_papers() -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM seeded_papers ORDER BY added_at DESC"
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["authors"] = json.loads(d["authors_json"])
            result.append(d)
        return result


def delete_seeded_paper(paper_id: int):
    with get_db() as conn:
        conn.execute("DELETE FROM seeded_papers WHERE id = ?", (paper_id,))



def save_digest(run_date: date, digest: dict):
    with get_db() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO daily_digests (run_date, digest_json)
               VALUES (?, ?)""",
            (str(run_date), json.dumps(digest, ensure_ascii=False))
        )


def get_digest(run_date) -> dict | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT digest_json FROM daily_digests WHERE run_date = ?", (str(run_date),)
        ).fetchone()
        if row is None:
            return None
        try:
            return json.loads(row["digest_json"])
        except Exception:
            return None


def get_vote_history(limit: int = 50) -> list:
    with get_db() as conn:
        rows = conn.execute(
            """SELECT v.*, p.title, p.url, p.submitted_date
               FROM votes v JOIN papers p ON p.arxiv_id = v.arxiv_id
               ORDER BY v.voted_at DESC LIMIT ?""",
            (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


# --- Helpers ---

_STOP_WORDS = {
    "the", "a", "an", "and", "or", "of", "in", "to", "for", "with",
    "on", "is", "are", "we", "our", "this", "that", "by", "from",
    "via", "using", "based", "show", "propose", "paper", "model",
    "method", "approach", "results", "performance", "new", "large",
}

def _extract_topics(text: str) -> list:
    words = text.lower().split()
    cleaned = []
    for w in words:
        w = w.strip(".,;:()[]\"'")
        if len(w) >= 4 and w not in _STOP_WORDS and w.isalpha():
            cleaned.append(w)
    # Bigrams
    bigrams = [f"{cleaned[i]} {cleaned[i+1]}" for i in range(len(cleaned) - 1)]
    return list(set(cleaned[:50] + bigrams[:30]))
