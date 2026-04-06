import json
import logging
import time
from services.llm_client import complete

logger = logging.getLogger(__name__)


def generate_pipeline_greeting() -> tuple[str, str]:
    """Return (emoji, one-sentence greeting) from the LLM, in a playful first-person AI voice."""
    import random
    system = (
        "You are an AI assistant with a warm, witty personality. "
        "You genuinely enjoy helping researchers find good papers. "
        "Reply only with a single JSON object: {\"emoji\": \"<one emoji>\", \"msg\": \"<message>\"}. "
        "No markdown, no explanation."
    )
    # Vary the tone so repeated runs feel different
    tones = [
        "enthusiastic and energetic",
        "warmly encouraging",
        "gently humorous",
        "slightly dramatic and theatrical",
        "calm and philosophical",
        "cheerfully nerdy",
    ]
    tone = random.choice(tones)
    user = (
        f"Write a {tone} one-sentence greeting (in Chinese) to a researcher who just triggered "
        "the daily paper-fetching pipeline. "
        "Speak as the AI model itself — thank them for running you, and wish them productive reading. "
        "Keep it under 50 characters. Be creative and don't repeat common phrases."
    )
    try:
        text = complete(system, user, max_tokens=80)
        text = text.strip()
        if text.startswith("```"):
            text = text.split("```")[1].lstrip("json").strip()
        data = json.loads(text)
        return data.get("emoji", "✨"), data.get("msg", "")
    except Exception:
        return "✨", "感谢召唤！让我们去找好论文吧。"


def generate_digest(papers: list[dict], for_date: str) -> dict:
    """Generate a daily digest from the top papers.

    Returns a dict with keys: summary, hot_topics, trends, highlights.
    """
    # Use top 40 papers for the digest to keep the prompt manageable
    sample = papers[:40]
    paper_list = "\n".join(
        f"- {p['title']}" for p in sample
    )
    system = (
        "You are a research analyst. Write an extremely concise daily digest of arxiv preprints."
    )
    user = (
        f"Date: {for_date}\n\n"
        f"Today's papers ({len(sample)} shown):\n{paper_list}\n\n"
        "Write a digest as JSON with these exact keys:\n"
        '{\n'
        '  "summary": "ONE sentence (max 25 words) capturing today\'s dominant research theme",\n'
        '  "hot_topics": ["topic1", "topic2", "topic3"],\n'
        '  "highlights": ["Most notable finding #1", "Most notable finding #2"]\n'
        '}\n\n'
        "Return ONLY valid JSON, no markdown fences."
    )

    for attempt in range(3):
        try:
            text = complete(system, user, max_tokens=250)
            if text.startswith("```"):
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
            return json.loads(text.strip())
        except json.JSONDecodeError as e:
            logger.warning("Digest JSON parse error attempt %d: %s", attempt + 1, e)
            time.sleep(2 ** attempt)
        except Exception as e:
            logger.error("Digest LLM error attempt %d: %s", attempt + 1, e)
            time.sleep(2 ** attempt)

    logger.error("Could not generate digest for %s", for_date)
    return {}


def summarize_paper(title: str, abstract: str) -> str:
    system = (
        "You are a research paper summarizer. Write concise, plain-English summaries "
        "for researchers. Focus on: (1) what problem it solves, (2) the key method, "
        "(3) the main result. Be concise and avoid jargon where possible."
    )
    user = (
        f"Paper title: {title}\n\nAbstract: {abstract}\n\n"
        "Write a 3-sentence summary."
    )
    return complete(system, user, max_tokens=300)


def rank_papers(papers: list[dict], interests: list[str], top_papers: list[dict],
                topic_signals: dict, author_signals: dict = None,
                liked_titles: list[str] = None, disliked_titles: list[str] = None,
                batch_size: int = 25) -> list[dict]:
    """Returns list of {arxiv_id, relevance_score, reason} sorted by relevance_score desc."""
    system = _build_system_prompt(
        interests, top_papers,
        topic_signals, author_signals or {},
        liked_titles or [], disliked_titles or []
    )

    all_scores = []
    for i in range(0, len(papers), batch_size):
        batch = papers[i:i + batch_size]
        scores = _rank_batch(batch, system)
        all_scores.extend(scores)
        if i + batch_size < len(papers):
            time.sleep(0.5)

    return sorted(all_scores, key=lambda x: -x["relevance_score"])


def _build_system_prompt(interests, top_papers, topic_signals, author_signals,
                          liked_titles, disliked_titles) -> str:
    parts = [
        "You are a research paper recommendation engine. Rate arxiv papers by relevance to a specific researcher.",
        "",
        f"Researcher's declared interests: {', '.join(interests) if interests else 'machine learning, NLP, AI'}",
    ]

    if top_papers:
        titles = [p["title"] for p in top_papers[:5] if p.get("title")]
        if titles:
            parts += ["", "Their own published papers (research style context):",
                      *[f"- {t}" for t in titles]]

    if liked_titles:
        parts += ["", "Papers they rated highly (upvoted/high relevance):",
                  *[f"+ {t}" for t in liked_titles[-12:]]]

    if disliked_titles:
        parts += ["", "Papers they rated low (not relevant):",
                  *[f"- {t}" for t in disliked_titles[-8:]]]

    liked_authors = [a for a, w in sorted(author_signals.items(), key=lambda x: -x[1]) if w > 0.3][:6]
    disliked_authors = [a for a, w in sorted(author_signals.items(), key=lambda x: x[1]) if w < -0.3][:4]
    if liked_authors:
        parts += ["", f"Authors whose papers they tend to rate highly: {', '.join(liked_authors)}"]
    if disliked_authors:
        parts += [f"Authors whose papers they tend to rate low: {', '.join(disliked_authors)}"]

    parts += [
        "",
        "Rate each paper 0.0-10.0 for relevance. Use the rated examples as the strongest signal.",
        "Score calibration: most papers (60-70%) should fall between 3.0 and 7.0.",
        "Reserve 8.0+ only for papers that directly address the researcher's core topics.",
        "Papers with no meaningful overlap should score below 3.0.",
        "Avoid clustering all scores in a narrow high range — use the full scale.",
        "Return ONLY a valid JSON array, no markdown:",
        '[{"arxiv_id": "...", "relevance_score": 7.5, "reason": "one sentence"}, ...]',
    ]
    return "\n".join(parts)


def _rank_batch(papers: list[dict], system: str) -> list[dict]:
    paper_list = "\n\n".join(
        f"[{i+1}] ID: {p['arxiv_id']}\nTitle: {p['title']}\nAbstract: {p['abstract'][:400]}"
        for i, p in enumerate(papers)
    )
    user = (
        f"Rate these {len(papers)} papers.\n\n{paper_list}\n\n"
        'Return JSON array: [{"arxiv_id":"...","relevance_score":7.5,"reason":"..."}]'
    )

    for attempt in range(3):
        try:
            text = complete(system, user, max_tokens=2000)
            if text.startswith("```"):
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
            return json.loads(text)
        except json.JSONDecodeError as e:
            logger.warning("JSON parse error attempt %d: %s", attempt + 1, e)
            time.sleep(2 ** attempt)
        except Exception as e:
            logger.error("LLM error attempt %d: %s", attempt + 1, e)
            time.sleep(2 ** attempt)

    logger.error("All attempts failed for batch of %d, using fallback", len(papers))
    return [{"arxiv_id": p["arxiv_id"], "relevance_score": 5.0, "reason": "scoring unavailable"} for p in papers]
