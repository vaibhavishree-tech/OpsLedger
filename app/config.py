"""Settings shared by the whole app."""
import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# The fixed "today" for the demo. All refund windows are measured from this date.
BUSINESS_DATE = date.fromisoformat(os.getenv("BUSINESS_DATE", "2026-12-31"))

DB_PATH = Path(os.getenv("DB_PATH", ROOT / "opsledger.db"))
