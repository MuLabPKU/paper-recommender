import logging
import sys
from datetime import date
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from config import SCHEDULE_HOUR
from db.database import init_db, get_recommendations_for_date
from jobs.daily_job import run_daily_job

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("scheduler.log"),
    ]
)
logger = logging.getLogger(__name__)


def main():
    init_db()

    # Run immediately if no recommendations exist for today
    today_recs = get_recommendations_for_date(date.today())
    if not today_recs:
        logger.info("No recommendations for today — running pipeline now")
        run_daily_job()

    scheduler = BlockingScheduler()
    scheduler.add_job(
        run_daily_job,
        CronTrigger(hour=SCHEDULE_HOUR, minute=0),
        id="daily_paper_fetch",
        replace_existing=True,
    )
    logger.info("Scheduler started. Daily job at %02d:00", SCHEDULE_HOUR)
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped")


if __name__ == "__main__":
    main()
