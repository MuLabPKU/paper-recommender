"""
Unified LLM client — routes to the active provider transparently.
All callers just use:  llm_client.complete(system, user, max_tokens)
"""
import logging
import time
from config import LLM_PROVIDER, LLM_MODEL

logger = logging.getLogger(__name__)


def complete(system: str, user: str, max_tokens: int = 2000) -> str:
    """Send a system + user message; return the assistant text."""
    logger.debug("LLM call [%s/%s] ~%d chars", LLM_PROVIDER, LLM_MODEL, len(user))
    for attempt in range(3):
        try:
            return _PROVIDERS[LLM_PROVIDER](system, user, max_tokens)
        except Exception as e:
            if attempt == 2:
                raise
            wait = 2 ** attempt * 2
            logger.warning("LLM error (attempt %d): %s — retrying in %ds", attempt + 1, e, wait)
            time.sleep(wait)


# ── Provider implementations ────────────────────────────────────────────────

def _anthropic(system, user, max_tokens):
    from anthropic import Anthropic
    from config import ANTHROPIC_API_KEY
    client = Anthropic(api_key=ANTHROPIC_API_KEY)
    resp = client.messages.create(
        model=LLM_MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    return resp.content[0].text.strip()


def _openai(system, user, max_tokens):
    from openai import OpenAI
    from config import OPENAI_API_KEY
    client = OpenAI(api_key=OPENAI_API_KEY)
    resp = client.chat.completions.create(
        model=LLM_MODEL,
        max_tokens=max_tokens,
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
    )
    return resp.choices[0].message.content.strip()


def _gemini(system, user, max_tokens):
    import google.generativeai as genai
    from config import GEMINI_API_KEY
    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel(
        model_name=LLM_MODEL,
        system_instruction=system,
    )
    resp = model.generate_content(
        user,
        generation_config={"max_output_tokens": max_tokens},
    )
    return resp.text.strip()


def _deepseek(system, user, max_tokens):
    # DeepSeek uses an OpenAI-compatible API
    from openai import OpenAI
    from config import DEEPSEEK_API_KEY
    client = OpenAI(api_key=DEEPSEEK_API_KEY, base_url="https://api.deepseek.com")
    resp = client.chat.completions.create(
        model=LLM_MODEL,
        max_tokens=max_tokens,
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
    )
    return resp.choices[0].message.content.strip()


def _groq(system, user, max_tokens):
    from groq import Groq
    from config import GROQ_API_KEY
    client = Groq(api_key=GROQ_API_KEY)
    resp = client.chat.completions.create(
        model=LLM_MODEL,
        max_tokens=max_tokens,
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
    )
    return resp.choices[0].message.content.strip()


_PROVIDERS = {
    "anthropic": _anthropic,
    "openai":    _openai,
    "gemini":    _gemini,
    "deepseek":  _deepseek,
    "groq":      _groq,
}
