"""Feishu (Lark) bot — sends daily paper digest as interactive cards."""
import json
import logging
import time

import requests

logger = logging.getLogger(__name__)

FEISHU_BASE = "https://open.feishu.cn/open-apis"

# ── Token cache ───────────────────────────────────────────────────────────────

_token_cache: dict = {"token": None, "expires_at": 0}


def get_tenant_token(app_id: str, app_secret: str) -> str:
    if time.time() < _token_cache["expires_at"] - 60:
        return _token_cache["token"]
    resp = requests.post(
        f"{FEISHU_BASE}/auth/v3/tenant_access_token/internal",
        json={"app_id": app_id, "app_secret": app_secret},
        timeout=10,
    )
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"Feishu auth failed: {data}")
    _token_cache["token"] = data["tenant_access_token"]
    _token_cache["expires_at"] = time.time() + data.get("expire", 7200)
    return _token_cache["token"]


def _headers(app_id: str, app_secret: str) -> dict:
    return {
        "Authorization": f"Bearer {get_tenant_token(app_id, app_secret)}",
        "Content-Type": "application/json",
    }


# ── User lookup ───────────────────────────────────────────────────────────────

def get_open_id_by_phone(phone: str, app_id: str, app_secret: str) -> str:
    """Look up a user's open_id by phone number."""
    resp = requests.post(
        f"{FEISHU_BASE}/contact/v3/users/batch_get_id",
        params={"user_id_type": "open_id"},
        headers=_headers(app_id, app_secret),
        json={"phones": [phone]},
        timeout=10,
    )
    data = resp.json()
    logger.debug("batch_get_id response: %s", data)
    users = data.get("data", {}).get("user_list", [])
    if not users or not users[0].get("user_id"):
        raise ValueError(
            f"No Feishu user found for phone {phone}. "
            f"API response: {data}. "
            "Check: 1) app Contact permission enabled 2) app published 3) user in app availability scope."
        )
    return users[0]["user_id"]


# ── Card builder ──────────────────────────────────────────────────────────────

def _truncate(text: str) -> str:
    return (text or "").strip()


def build_paper_card(papers: list, digest: dict | None, date_str: str) -> dict:
    """Build a Feishu interactive card with top papers and vote buttons."""
    elements = []

    # ── Digest header ──
    if digest and digest.get("summary"):
        elements += [
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": f"**📊 今日速览**\n{digest['summary']}",
                },
            },
            {"tag": "hr"},
        ]

    # ── Papers ──
    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
    for i, paper in enumerate(papers):
        score    = paper.get("composite_score") or 0
        title    = paper.get("title", "未知标题")
        arxiv_id = paper.get("arxiv_id", "")
        summary  = _truncate(paper.get("summary") or paper.get("abstract") or "")
        url      = f"https://arxiv.org/abs/{arxiv_id}"
        medal    = medals[i] if i < len(medals) else f"{i+1}."

        elements.append({
            "tag": "div",
            "text": {
                "tag": "lark_md",
                "content": (
                    f"{medal} **[{title}]({url})**  `{score:.1f}分`\n"
                    f"{summary}"
                ),
            },
        })
        elements.append({
            "tag": "action",
            "actions": [
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "👍 有用"},
                    "type": "primary",
                    "behaviors": [{"type": "callback", "value": {"action": "vote_up", "arxiv_id": arxiv_id}}],
                },
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "👎 没用"},
                    "type": "danger",
                    "behaviors": [{"type": "callback", "value": {"action": "vote_down", "arxiv_id": arxiv_id}}],
                },
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "查看原文 ↗"},
                    "type": "default",
                    "multi_url": {
                        "url": url,
                        "pc_url": url,
                        "android_url": url,
                        "ios_url": url,
                    },
                },
            ],
        })
        if i < len(papers[:5]) - 1:
            elements.append({"tag": "hr"})

    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "title": {"tag": "plain_text", "content": f"📚 今日论文推荐 · {date_str}"},
            "template": "blue",
        },
        "elements": elements,
    }


def build_vote_ack_card(arxiv_id: str, vote: int, title: str, url: str) -> dict:
    """Minimal card returned after a vote to confirm receipt."""
    emoji = "👍" if vote == 1 else "👎"
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "title": {"tag": "plain_text", "content": "投票已记录"},
            "template": "green" if vote == 1 else "grey",
        },
        "elements": [
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": (
                        f"{emoji} 已将 **[{title}]({url})** 标记为"
                        f"{'有用' if vote == 1 else '没用'}，偏好模型将在下次运行时更新。"
                    ),
                },
            }
        ],
    }


# ── Send / update ─────────────────────────────────────────────────────────────

def send_daily_digest(
    papers: list,
    digest: dict | None,
    date_str: str,
    open_id: str,
    app_id: str,
    app_secret: str,
) -> str | None:
    """Send interactive daily digest card. Returns message_id on success."""
    card = build_paper_card(papers, digest, date_str)
    resp = requests.post(
        f"{FEISHU_BASE}/im/v1/messages",
        params={"receive_id_type": "open_id"},
        headers=_headers(app_id, app_secret),
        json={
            "receive_id": open_id,
            "msg_type": "interactive",
            "content": json.dumps(card),
        },
        timeout=15,
    )
    data = resp.json()
    if data.get("code") != 0:
        logger.error("Feishu send failed: %s", data)
        return None
    msg_id = data["data"]["message_id"]
    logger.info("Feishu digest sent, message_id=%s", msg_id)
    return msg_id


def send_text(message: str, open_id: str, app_id: str, app_secret: str) -> None:
    """Send a plain text message (for errors / notifications)."""
    requests.post(
        f"{FEISHU_BASE}/im/v1/messages",
        params={"receive_id_type": "open_id"},
        headers=_headers(app_id, app_secret),
        json={
            "receive_id": open_id,
            "msg_type": "text",
            "content": json.dumps({"text": message}),
        },
        timeout=10,
    )
