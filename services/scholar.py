"""
User profile loading and (optional) Google Scholar sync.

The pipeline always reads from the local profile stored in data/papers.db.
Google Scholar is never called automatically — only when the user explicitly
clicks "Sync from Scholar" on the Profile page.
"""
import logging
from dataclasses import dataclass
from db.database import get_local_profile, save_local_profile, save_profile

logger = logging.getLogger(__name__)


@dataclass
class UserProfile:
    interests: list[str]
    top_papers: list[dict]  # [{title, abstract}]


def fetch_profile() -> UserProfile:
    """Load the user profile from local storage.  Never touches Scholar."""
    data = get_local_profile()
    interests = data["interests"]
    top_papers = data["own_papers"]

    if not interests:
        logger.warning(
            "Local profile has no interests set. "
            "Visit /profile to fill in your research interests for better recommendations."
        )

    return UserProfile(interests=interests, top_papers=top_papers)


def sync_from_scholar(scholar_id: str) -> dict:
    """
    Fetch data from Google Scholar for *scholar_id* and merge it into the
    local profile.  Called only on explicit user request from the Profile page.

    Returns a dict:
        {
          "interests": [...],       # merged list (local + Scholar)
          "own_papers": [...],      # merged list
          "scholar_interests": [...],
          "scholar_papers": [...],
          "error": None | "message"
        }
    """
    current = get_local_profile()

    try:
        from scholarly import scholarly as sc

        logger.info("Syncing Scholar profile for %s …", scholar_id)
        author = sc.search_author_id(scholar_id)
        author = sc.fill(author, sections=["basics", "interests", "publications"])

        scholar_interests: list[str] = [i for i in (author.get("interests") or [])]

        # Collect all paper titles without filling each pub individually (much faster)
        pubs = author.get("publications", [])
        scholar_papers: list[dict] = []
        for pub in pubs:
            bib = pub.get("bib", {})
            title = bib.get("title", "").strip()
            if title:
                scholar_papers.append({"title": title, "abstract": ""})

        logger.info("Scholar returned %d interests, %d papers",
                    len(scholar_interests), len(scholar_papers))

        # Cache in legacy table too (for any external tooling that reads it)
        save_profile(scholar_id, scholar_interests, scholar_papers)

        # Merge into local profile — preserve anything the user already typed
        existing_interests = current["interests"]
        existing_titles = {p["title"].lower() for p in current["own_papers"]}

        merged_interests = _merge_unique(existing_interests, scholar_interests)
        merged_papers = list(current["own_papers"]) + [
            p for p in scholar_papers
            if p["title"].lower() not in existing_titles
        ]

        save_local_profile(
            scholar_id=scholar_id,
            display_name=current["display_name"],
            bio=current["bio"],
            interests=merged_interests,
            own_papers=merged_papers,
        )

        return {
            "interests": merged_interests,
            "own_papers": merged_papers,
            "scholar_interests": scholar_interests,
            "scholar_papers": scholar_papers,
            "error": None,
        }

    except Exception as e:
        logger.error("Scholar sync failed for %s: %s", scholar_id, e)
        return {
            "interests": current["interests"],
            "own_papers": current["own_papers"],
            "scholar_interests": [],
            "scholar_papers": [],
            "error": str(e),
        }


def _merge_unique(base: list[str], additions: list[str]) -> list[str]:
    seen = {s.lower() for s in base}
    result = list(base)
    for s in additions:
        if s.lower() not in seen:
            result.append(s)
            seen.add(s.lower())
    return result
