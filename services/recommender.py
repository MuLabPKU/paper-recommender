"""
Composite scoring formula:
    composite = llm_score       (0-10,  semantic relevance from configured LLM)
              + tfidf_score     (0-2,   TF-IDF + Ridge Regression on voted papers)
              + author_bonus    (±1.0,  learned from votes on specific authors)
              + topic_boost     (±1.0,  keyword-level vote signals)

LLM score dominates. TF-IDF adds a learned preference layer that improves with votes.
"""

import logging
from datetime import date
from config import TOP_N_RECOMMENDATIONS, SUMMARIZE_TOP_N
from services.scholar import fetch_profile
from services.arxiv_fetcher import fetch_latest_papers
from services.claude_service import rank_papers, summarize_paper, generate_digest
from services.ml_ranker import build_and_predict, get_rated_examples
from db.database import (
    get_topic_signals, get_author_signals,
    save_recommendations, save_summary, save_digest, get_paper, get_voted_papers,
)

logger = logging.getLogger(__name__)


def run_pipeline(for_date: date | None = None):
    logger.info("=== Starting daily recommendation pipeline ===")
    today = for_date or date.today()

    # 1. Fetch user profile
    profile = fetch_profile()
    logger.info("Profile: %d interests, %d top papers", len(profile.interests), len(profile.top_papers))

    # 2. Fetch arxiv papers (for a specific date if requested)
    papers = fetch_latest_papers(for_date=for_date)
    if not papers:
        logger.warning("No papers fetched, aborting pipeline")
        return

    paper_lookup = {p.arxiv_id: p for p in papers}
    all_ids = list(paper_lookup.keys())

    # 3. Load all vote signals
    topic_signals = get_topic_signals()
    author_signals = get_author_signals()
    logger.info("Signals: %d topics, %d authors", len(topic_signals), len(author_signals))

    # 4. Train ML models on rated papers, predict scores for today's papers
    ml_scores = build_and_predict(all_ids)
    logger.info("ML scores computed for %d papers", len(ml_scores))

    # 5. Rated examples for LLM prompt (papers with high/low relevance ratings)
    liked_titles, disliked_titles = get_rated_examples(n=12)

    # 6. LLM relevance scoring
    paper_dicts = [
        {"arxiv_id": p.arxiv_id, "title": p.title, "abstract": p.abstract}
        for p in papers
    ]
    scored = rank_papers(
        paper_dicts, profile.interests, profile.top_papers,
        topic_signals, author_signals,
        liked_titles, disliked_titles
    )
    scored_map = {s["arxiv_id"]: s for s in scored}

    # 7. Compute composite scores
    ranked = []
    for arxiv_id in all_ids:
        p = paper_lookup[arxiv_id]
        s = scored_map.get(arxiv_id, {"relevance_score": 5.0, "reason": ""})
        base = s["relevance_score"]

        ml = ml_scores.get(arxiv_id, 0.0)
        author_bonus = _author_vote_bonus(p.authors, author_signals)
        topic_bonus = _topic_vote_bonus(arxiv_id, topic_signals)

        composite = round(min(base + ml + author_bonus + topic_bonus, 10.0), 1)

        ranked.append({
            "arxiv_id": arxiv_id,
            "relevance_score": base,
            "composite_score": composite,
            "reason": s.get("reason", ""),
        })

    ranked.sort(key=lambda x: -x["composite_score"])

    # 7. Persist
    save_recommendations(today, ranked)
    logger.info("Saved %d recommendations for %s (top: %.1f)",
                len(ranked), today, ranked[0]["composite_score"] if ranked else 0)

    # 8. Generate daily digest from all fetched papers
    try:
        logger.info("Generating daily digest…")
        paper_dicts_for_digest = [
            {"title": p.title, "abstract": p.abstract}
            for p in papers
        ]
        digest = generate_digest(paper_dicts_for_digest, str(today))
        if digest:
            save_digest(today, digest)
            logger.info("Daily digest saved")
    except Exception as e:
        logger.warning("Could not generate digest: %s", e)

    # 10. Generate summaries for top N
    for item in ranked[:SUMMARIZE_TOP_N]:
        paper = get_paper(item["arxiv_id"])
        if paper and not paper.get("summary"):
            try:
                summary = summarize_paper(paper["title"], paper["abstract"])
                save_summary(item["arxiv_id"], summary)
                logger.info("Summarized: %s", paper["title"][:60])
            except Exception as e:
                logger.warning("Could not summarize %s: %s", item["arxiv_id"], e)

    logger.info("=== Pipeline complete ===")


# ---------------------------------------------------------------------------
# Vote signal helpers
# ---------------------------------------------------------------------------

def _author_vote_bonus(authors: list[str], author_signals: dict) -> float:
    """±1.0 based on vote history for first/last author."""
    if not author_signals or not authors:
        return 0.0
    key = []
    if authors: key.append(authors[0])
    if len(authors) > 1: key.append(authors[-1])
    weights = [author_signals.get(a, 0.0) for a in key]
    bonus = sum(w for w in weights if w > 0.2)
    penalty = sum(abs(w) for w in weights if w < -0.2)
    return round(min(bonus, 1.0) - min(penalty, 1.0), 3)



def _topic_vote_bonus(arxiv_id: str, topic_signals: dict) -> float:
    """±2.0 keyword-level topic vote signals."""
    if not topic_signals:
        return 0.0
    paper = get_paper(arxiv_id)
    if not paper:
        return 0.0
    from db.database import _extract_topics
    topics = _extract_topics(paper["title"] + " " + paper["abstract"])
    boost = min(sum(w for t in topics if (w := topic_signals.get(t, 0.0)) > 0.3), 1.0)
    penalty = min(sum(abs(w) for t in topics if (w := topic_signals.get(t, 0.0)) < -0.3), 1.0)
    return round(boost - penalty, 3)
