"""Feishu long-connection (WebSocket) handler for card button callbacks.

Replaces the Cloudflare Tunnel + webhook approach.
Starts a persistent WebSocket to Feishu servers — no public URL needed.
"""
import json
import logging
import os
import ssl
import threading

import certifi
import lark_oapi as lark

# Fix macOS SSL certificate issue
os.environ.setdefault("SSL_CERT_FILE", certifi.where())
os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())
ssl._create_default_https_context = lambda: ssl.create_default_context(cafile=certifi.where())

logger = logging.getLogger(__name__)

_ws_thread: threading.Thread | None = None


def _make_card_handler(app_id: str, app_secret: str):
    """Return a card-action callback that records votes and acks the card."""

    def on_card_action(data) -> dict:
        try:
            # data.event.action.value is the dict from the button's behaviors callback value
            action_val = {}
            if data.event and data.event.action and data.event.action.value:
                action_val = data.event.action.value

            action   = action_val.get("action", "")
            arxiv_id = action_val.get("arxiv_id", "")

            logger.info("Feishu card action: action=%s arxiv_id=%s", action, arxiv_id)

            if arxiv_id and action in ("vote_up", "vote_down"):
                # Import here to avoid circular imports at module load time
                from db.database import record_vote, get_paper
                from feishu.bot import build_vote_ack_card

                vote = 1 if action == "vote_up" else -1
                record_vote(arxiv_id, vote)
                logger.info("Vote recorded: %s → %+d", arxiv_id, vote)

                paper = get_paper(arxiv_id)
                title = paper["title"] if paper else arxiv_id
                url   = f"https://arxiv.org/abs/{arxiv_id}"
                ack   = build_vote_ack_card(arxiv_id, vote, title, url)
                return ack  # returning a card dict updates the card in-place

        except Exception as e:
            logger.exception("Card action handler error: %s", e)

        return {}

    return on_card_action


def start_longconn(app_id: str, app_secret: str) -> None:
    """Start the Feishu WebSocket long-connection in a background daemon thread."""
    global _ws_thread

    if not app_id or not app_secret:
        logger.info("Feishu long-connection skipped: app_id/secret not configured")
        return

    handler = (
        lark.EventDispatcherHandler.builder("", "")
        .register_p2_card_action_trigger(_make_card_handler(app_id, app_secret))
        .build()
    )

    ws_client = lark.ws.Client(
        app_id,
        app_secret,
        event_handler=handler,
        log_level=lark.LogLevel.ERROR,
    )

    def _run():
        logger.info("Feishu long-connection starting…")
        try:
            ws_client.start()
        except Exception as e:
            logger.exception("Feishu long-connection crashed: %s", e)

    _ws_thread = threading.Thread(target=_run, daemon=True, name="feishu-ws")
    _ws_thread.start()
    logger.info("Feishu long-connection thread started")
