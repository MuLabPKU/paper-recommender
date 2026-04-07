import json
import logging
from datetime import date
from pathlib import Path

from config import (
    FEISHU_APP_ID, FEISHU_APP_SECRET, FEISHU_USER_PHONE, FEISHU_OPEN_ID,
    TOP_N_RECOMMENDATIONS, DB_PATH,
)
from db.database import get_recommendations_for_date, get_digest
from services.recommender import run_pipeline

logger = logging.getLogger(__name__)

_LAST_PUSH_FILE = Path(DB_PATH).parent / "feishu_last_push.txt"


def _get_last_pushed_date() -> str:
    try:
        return _LAST_PUSH_FILE.read_text().strip()
    except FileNotFoundError:
        return ""


def _set_last_pushed_date(date_str: str) -> None:
    _LAST_PUSH_FILE.parent.mkdir(parents=True, exist_ok=True)
    _LAST_PUSH_FILE.write_text(date_str)


def _push_feishu(for_date: date) -> None:
    """Push today's digest to Feishu. Silently skips if not configured."""
    if not (FEISHU_APP_ID and FEISHU_APP_SECRET and (FEISHU_USER_PHONE or FEISHU_OPEN_ID)):
        logger.info("Feishu not configured — skipping push")
        return

    try:
        from feishu.bot import get_open_id_by_phone, send_daily_digest
        from db.database import get_available_dates

        recs = get_recommendations_for_date(for_date)

        # Fall back to the most recent date that has data
        push_date = for_date
        if not recs:
            dates = get_available_dates()
            if not dates:
                logger.warning("No recommendations in DB at all — skipping Feishu push")
                return
            push_date = dates[0]
            recs = get_recommendations_for_date(push_date)
            logger.info("No recs for %s, pushing latest available: %s", for_date, push_date)

        # Skip if we already pushed this exact date's data
        if _get_last_pushed_date() == str(push_date):
            logger.info("Already pushed %s — skipping duplicate Feishu push", push_date)
            return

        for r in recs:
            r["authors"]    = json.loads(r.get("authors_json") or "[]")
            r["categories"] = json.loads(r.get("categories_json") or "[]")

        digest  = get_digest(str(push_date))
        open_id = FEISHU_OPEN_ID or get_open_id_by_phone(FEISHU_USER_PHONE, FEISHU_APP_ID, FEISHU_APP_SECRET)
        msg_id  = send_daily_digest(
            recs[:TOP_N_RECOMMENDATIONS], digest, str(push_date),
            open_id, FEISHU_APP_ID, FEISHU_APP_SECRET,
        )
        if msg_id:
            _set_last_pushed_date(str(push_date))
            logger.info("Feishu push OK — message_id=%s", msg_id)
        else:
            logger.warning("Feishu push returned no message_id")

    except Exception as e:
        logger.exception("Feishu push failed (non-fatal): %s", e)


def run_daily_job(for_date: date | None = None) -> None:
    target = for_date or date.today()
    try:
        run_pipeline(for_date=target)
    except Exception as e:
        logger.exception("Daily pipeline failed: %s", e)
        return
    _push_feishu(target)
