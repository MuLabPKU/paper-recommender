import json
import logging
from datetime import date

from config import (
    FEISHU_APP_ID, FEISHU_APP_SECRET, FEISHU_USER_PHONE, FEISHU_OPEN_ID,
    TOP_N_RECOMMENDATIONS,
)
from db.database import get_recommendations_for_date, get_digest
from services.recommender import run_pipeline

logger = logging.getLogger(__name__)


def _push_feishu(for_date: date) -> None:
    """Push today's digest to Feishu. Silently skips if not configured."""
    if not (FEISHU_APP_ID and FEISHU_APP_SECRET and FEISHU_USER_PHONE):
        logger.info("Feishu not configured — skipping push")
        return

    try:
        from feishu.bot import get_open_id_by_phone, send_daily_digest

        recs = get_recommendations_for_date(for_date)
        for r in recs:
            r["authors"]    = json.loads(r.get("authors_json") or "[]")
            r["categories"] = json.loads(r.get("categories_json") or "[]")

        digest  = get_digest(str(for_date))
        open_id = FEISHU_OPEN_ID or get_open_id_by_phone(FEISHU_USER_PHONE, FEISHU_APP_ID, FEISHU_APP_SECRET)
        msg_id   = send_daily_digest(
            recs[:TOP_N_RECOMMENDATIONS], digest, str(for_date),
            open_id, FEISHU_APP_ID, FEISHU_APP_SECRET,
        )
        if msg_id:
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
