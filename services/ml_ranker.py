"""
ML-based preference model using TF-IDF features + Ridge Regression.

Trained on the user's up/down votes (useful / not useful).
Positive vote (+1) → label 1.0, negative vote (-1) → label 0.0.
Predictions are normalized to [0, ML_SCALE].
"""

import json
import logging
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import Ridge
from db.database import get_votes_with_titles, get_paper, get_seeded_papers

logger = logging.getLogger(__name__)

MIN_SAMPLES = 3
MAX_TFIDF_FEATURES = 20000
ML_SCALE = 2.0           # ML score contribution scaled to [0, ML_SCALE]


def _paper_text(paper: dict) -> str:
    authors = json.loads(paper.get("authors_json") or "[]")
    return f"{paper['title']} {paper['title']} {paper['abstract']} {' '.join(authors[:5])}"


def build_and_predict(all_paper_ids: list[str]) -> dict[str, float]:
    """
    Train a Ridge model on voted papers, predict scores for all papers.
    Returns {arxiv_id: ml_score} where ml_score is in [0, ML_SCALE].
    Returns all zeros if not enough votes yet.
    """
    votes = get_votes_with_titles()
    if len(votes) < MIN_SAMPLES:
        logger.info("ML ranker: only %d votes, need %d — skipping", len(votes), MIN_SAMPLES)
        return {}

    voted_ids = [v["arxiv_id"] for v in votes]
    all_ids = list(set(all_paper_ids + voted_ids))

    papers = {}
    for arxiv_id in all_ids:
        p = get_paper(arxiv_id)
        if p:
            papers[arxiv_id] = _paper_text(p)

    if not papers:
        return {}

    corpus_ids = list(papers.keys())
    corpus_texts = [papers[cid] for cid in corpus_ids]

    vectorizer = TfidfVectorizer(
        max_features=MAX_TFIDF_FEATURES,
        ngram_range=(1, 2),
        min_df=1,
        sublinear_tf=True,
        strip_accents="unicode",
    )
    tfidf_matrix = vectorizer.fit_transform(corpus_texts)
    id_to_idx = {cid: i for i, cid in enumerate(corpus_ids)}

    predict_ids = [pid for pid in all_paper_ids if pid in id_to_idx]
    if not predict_ids:
        return {}

    X_pred = tfidf_matrix[[id_to_idx[pid] for pid in predict_ids]]

    # Build training set: +1 vote → 1.0, -1 vote → 0.0
    X_train_rows, y_train = [], []
    for v in votes:
        if v["arxiv_id"] not in id_to_idx:
            continue
        X_train_rows.append(id_to_idx[v["arxiv_id"]])
        y_train.append(1.0 if v["vote"] == 1 else 0.0)

    if len(y_train) < MIN_SAMPLES:
        return {}

    X_train = tfidf_matrix[X_train_rows]
    y_arr = np.array(y_train)

    model = Ridge(alpha=1.0)
    model.fit(X_train, y_arr)
    preds = model.predict(X_pred)

    # Normalize to [0, 1] then scale to [0, ML_SCALE]
    lo, hi = y_arr.min(), y_arr.max()
    if hi > lo:
        preds_norm = np.clip((preds - lo) / (hi - lo), 0, 1)
    else:
        preds_norm = np.full_like(preds, 0.5)

    final_scores = preds_norm * ML_SCALE
    result = {pid: round(float(s), 3) for pid, s in zip(predict_ids, final_scores)}

    top3 = sorted(result.items(), key=lambda x: -x[1])[:3]
    logger.info("ML ranker done. Top scores: %s", [(pid[:12], s) for pid, s in top3])
    return result


def get_rated_examples(n: int = 12) -> tuple[list[str], list[str]]:
    """Returns (liked_titles, disliked_titles) for the LLM ranking prompt."""
    votes = get_votes_with_titles()
    liked    = [v["title"] for v in votes if v["vote"] == 1][:n]
    disliked = [v["title"] for v in votes if v["vote"] == -1][:n // 2]
    return liked, disliked
