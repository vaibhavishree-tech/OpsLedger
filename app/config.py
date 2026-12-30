"""Settings shared by the whole app."""
import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# The fixed "today" for the demo. All refund windows are measured from this date.
BUSINESS_DATE = date.fromisoformat(os.getenv("BUSINESS_DATE", "2026-12-31"))

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_URL = os.getenv("OPENROUTER_URL", "https://openrouter.ai/api/v1/chat/completions")

# Tried in this order. The next one is used only when the one before it fails.
MODELS = [
    os.getenv("PRIMARY_MODEL", "deepseek/deepseek-v4.1-flash-1214"),
    os.getenv("FALLBACK_MODEL_1", "openai/gpt-6-luna"),
    os.getenv("FALLBACK_MODEL_2", "z-ai/glm-5.3-flash"),
]

DB_PATH = Path(os.getenv("DB_PATH", ROOT / "opsledger.db"))
