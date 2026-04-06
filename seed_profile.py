"""
Run this once to manually set your research interests and top papers.
Edit the lists below, then: python seed_profile.py
"""
from db.database import init_db, save_profile
from config import SCHOLAR_USER_ID

# ── Edit these ─────────────────────────────────────────────────────────────

INTERESTS = [
    "graph neural networks",
    "graph machine learning",
    "link prediction",
    "knowledge graph reasoning",
    "large language models",
    "LLM reasoning",
    "chain-of-thought",
    "autonomous agents",
    "multimodal LLM",
    "drug discovery",
    "molecular graphs",
    # add your own...
]

TOP_PAPERS = [
    {"title": "Your most cited paper title here", "abstract": ""},
    {"title": "Another paper you wrote", "abstract": ""},
    # add more...
]

# ───────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    init_db()
    save_profile(SCHOLAR_USER_ID, INTERESTS, TOP_PAPERS)
    print(f"Profile seeded: {len(INTERESTS)} interests, {len(TOP_PAPERS)} papers")
    print("Run 'python scheduler.py' to start the daily pipeline.")
