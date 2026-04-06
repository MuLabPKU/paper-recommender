import os
from dotenv import load_dotenv

load_dotenv()

# --- LLM provider keys (fill whichever you have) ---
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
OPENAI_API_KEY    = os.getenv("OPENAI_API_KEY", "")
GEMINI_API_KEY    = os.getenv("GEMINI_API_KEY", "")
DEEPSEEK_API_KEY  = os.getenv("DEEPSEEK_API_KEY", "")
GROQ_API_KEY      = os.getenv("GROQ_API_KEY", "")

# Optional: override the default model for a provider
LLM_MODEL_OVERRIDE = os.getenv("LLM_MODEL", "")

# --- Detect active provider (first key that is set wins) ---
def _detect_provider():
    if ANTHROPIC_API_KEY: return "anthropic"
    if OPENAI_API_KEY:    return "openai"
    if GEMINI_API_KEY:    return "gemini"
    if DEEPSEEK_API_KEY:  return "deepseek"
    if GROQ_API_KEY:      return "groq"
    raise EnvironmentError(
        "No LLM API key found. Set one of: ANTHROPIC_API_KEY, OPENAI_API_KEY, "
        "GEMINI_API_KEY, DEEPSEEK_API_KEY, GROQ_API_KEY in your .env file."
    )

LLM_PROVIDER = _detect_provider()

# Default models per provider
_DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-4-6",
    "openai":    "gpt-4o",
    "gemini":    "gemini-2.0-flash",
    "deepseek":  "deepseek-chat",
    "groq":      "llama-3.3-70b-versatile",
}

LLM_MODEL = LLM_MODEL_OVERRIDE or _DEFAULT_MODELS[LLM_PROVIDER]

# --- Other config ---
SCHOLAR_USER_ID    = os.getenv("SCHOLAR_USER_ID", "")
DB_PATH            = os.getenv("DB_PATH", "data/papers.db")
SCHEDULE_HOUR      = int(os.getenv("SCHEDULE_HOUR", "8"))
ARXIV_MAX_RESULTS  = int(os.getenv("ARXIV_MAX_RESULTS", "100"))
ARXIV_CATEGORIES   = ["cs.AI", "cs.LG", "cs.CL", "cs.CV", "cs.IR"]
SCHOLAR_CACHE_DAYS = 7
ENABLE_RUN_NOW        = os.getenv("ENABLE_RUN_NOW", "false").lower() == "true"
TOP_N_RECOMMENDATIONS = 10
SUMMARIZE_TOP_N       = 20

# --- Feishu (Lark) bot ---
FEISHU_APP_ID      = os.getenv("FEISHU_APP_ID", "")
FEISHU_APP_SECRET  = os.getenv("FEISHU_APP_SECRET", "")
FEISHU_USER_PHONE  = os.getenv("FEISHU_USER_PHONE", "15354701024")
FEISHU_OPEN_ID     = os.getenv("FEISHU_OPEN_ID", "")
