from __future__ import annotations

from pathlib import Path


PACKAGE_DIR = Path(__file__).resolve().parent
ROOT = PACKAGE_DIR.parent.parent


PROFILE_FILE = ROOT / ".state" / "profile.yaml"

PROMPTS_DIR = ROOT / "prompts"
TEMPLATE_FILE = PROMPTS_DIR / "01_daily_plan.md"
ENV_FILE = ROOT / ".env"


STATE_DIR = ROOT / ".state"
STATE_FILE = STATE_DIR / "state.json"
GUI_DEFAULTS_FILE = STATE_DIR / "gui_defaults.json"
PYTHON_TXT = STATE_DIR / "python.txt"

GEAR_META_FILE = STATE_DIR / "gear_meta.json"

RUN_NOTES_FILE = STATE_DIR / "run_notes.json"


PROMPT_TEMPLATES_FILE = STATE_DIR / "prompt_templates.json"


OUTPUT_DIR = ROOT / "output"
RUNS_DIR = OUTPUT_DIR / "runs"
RUNS_INDEX = RUNS_DIR / "_index.json"
RUN_DETAILS_DIR = OUTPUT_DIR / "run_details"

ZONE_DIR = OUTPUT_DIR / "zones"
STRENGTH_DIR = OUTPUT_DIR / "strength"
OTHERS_DIR = OUTPUT_DIR / "others"
GEAR_FILE = OUTPUT_DIR / "gear.json"

GEAR_LINKS_FILE = OUTPUT_DIR / "gear_links.json"

WEATHER_DIR = OUTPUT_DIR / "weather"


PB_SB_DIR = OUTPUT_DIR / "PBandSB"


DETAIL_DIR = RUN_DETAILS_DIR
OUT = OUTPUT_DIR


LOG_DIR = ROOT / "logs"
SUBJECTIVE_LOG = LOG_DIR / "subjective.md"

SUBJECTIVE_HISTORY = LOG_DIR / "subjective_history.json"


COOKIE_DIR = ROOT / "cookies"
COOKIE_FILE = COOKIE_DIR / "garmin_cookies.txt"
COOKIE_FILE_ROOT = ROOT / "cookies.txt"
LEGACY_COOKIE = COOKIE_FILE
LEGACY_ENV = Path(r"C:\LLM\.env")
