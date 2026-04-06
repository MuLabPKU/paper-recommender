import logging
import json
from datetime import date, datetime, timedelta, timezone
from dataclasses import dataclass, asdict
import arxiv
from config import ARXIV_CATEGORIES, ARXIV_MAX_RESULTS
from db.database import get_existing_arxiv_ids, upsert_paper, get_latest_fetched_arxiv_id

logger = logging.getLogger(__name__)


@dataclass
class ArxivPaper:
    arxiv_id: str
    title: str
    abstract: str
    authors: list[str]
    url: str
    categories: list[str]
    submitted_date: str  # ISO date string


def fetch_latest_papers(for_date: date | None = None,
                        max_results: int = ARXIV_MAX_RESULTS) -> list[ArxivPaper]:
    """Fetch arxiv papers.

    If *for_date* is None, fetches the latest max_results papers with no date
    filter — arXiv naturally returns the most recently released papers first.
    If *for_date* is given, fetches enough results to cover that date and
    returns only papers whose submitted_date matches for_date.
    """
    cat_query = " OR ".join(f"cat:{c}" for c in ARXIV_CATEGORIES)

    if for_date is None:
        cutoff = None          # no date filter — just take the latest N papers
        target_date_str = None
        effective_max = max_results
        category_query = cat_query
    else:
        # Use arXiv date-range syntax to search directly for that day ± 1 day
        # (±1 day handles timezone boundary edge cases).
        date_from = (for_date - timedelta(days=1)).strftime("%Y%m%d")
        date_to   = (for_date + timedelta(days=1)).strftime("%Y%m%d")
        category_query = f"({cat_query}) AND submittedDate:[{date_from} TO {date_to}]"
        cutoff = None
        target_date_str = for_date.isoformat()
        effective_max = max(max_results, 1000)

    logger.info("Fetching arxiv papers: query=%s, max=%d, target_date=%s",
                category_query, effective_max, target_date_str or "latest")

    client = arxiv.Client(page_size=100, num_retries=3)
    search = arxiv.Search(
        query=category_query,
        max_results=effective_max,
        sort_by=arxiv.SortCriterion.SubmittedDate,
        sort_order=arxiv.SortOrder.Descending,
    )

    # Watermark: stop fetching once we hit a paper already in the DB
    watermark_id = get_latest_fetched_arxiv_id() if for_date is None else None
    if watermark_id:
        logger.info("Fetch watermark: will stop at %s", watermark_id)

    papers = []
    try:
        for result in client.results(search):
            arxiv_id = result.entry_id.split("/abs/")[-1]

            # Stop when we reach a paper we've already processed
            if watermark_id and arxiv_id == watermark_id:
                logger.info("Reached watermark %s — stopping fetch", watermark_id)
                break

            submitted = result.published
            if submitted.tzinfo is None:
                submitted = submitted.replace(tzinfo=timezone.utc)
            if cutoff is not None and submitted < cutoff:
                break

            paper = ArxivPaper(
                arxiv_id=arxiv_id,
                title=result.title.strip(),
                abstract=result.summary.strip(),
                authors=[a.name for a in result.authors[:10]],
                url=result.entry_id,
                categories=result.categories,
                submitted_date=result.published.date().isoformat(),
            )
            papers.append(paper)
    except Exception as e:
        logger.error("Error fetching arxiv papers: %s", e)

    # When targeting a specific date, keep only papers from that day.
    # If none found, widen to ±1 day (arXiv processing dates don't always match
    # the calendar date the user expects due to timezone and submission schedule).
    if target_date_str is not None:
        exact = [p for p in papers if p.submitted_date == target_date_str]
        if exact:
            papers = exact
            logger.info("Filtered to %d papers for date %s", len(papers), target_date_str)
        else:
            # Try ±1 day
            prev_day = (for_date - timedelta(days=1)).isoformat()
            next_day = (for_date + timedelta(days=1)).isoformat()
            nearby = [p for p in papers if p.submitted_date in (prev_day, next_day)]
            if nearby:
                dates_found = sorted({p.submitted_date for p in nearby})
                logger.info("No papers on %s; using nearby dates %s (%d papers)",
                            target_date_str, dates_found, len(nearby))
                papers = nearby
            else:
                logger.warning("No papers found for %s or adjacent days", target_date_str)
                papers = []

    if not papers:
        logger.warning("No papers fetched from arxiv")
        return []

    # Deduplicate against DB
    all_ids = [p.arxiv_id for p in papers]
    existing = get_existing_arxiv_ids(all_ids)

    new_papers = [p for p in papers if p.arxiv_id not in existing]
    logger.info("Fetched %d papers, %d are new", len(papers), len(new_papers))

    # Persist new papers
    for paper in new_papers:
        upsert_paper({
            "arxiv_id": paper.arxiv_id,
            "title": paper.title,
            "abstract": paper.abstract,
            "authors_json": json.dumps(paper.authors),
            "url": paper.url,
            "categories_json": json.dumps(paper.categories),
            "submitted_date": paper.submitted_date,
        })

    return papers  # Return all (including existing) for ranking
