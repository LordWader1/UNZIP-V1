import os
from dotenv import load_dotenv

load_dotenv()


def _get_bool(key: str, default: bool = False) -> bool:
    val = os.environ.get(key)
    if val is None or val == "":
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


_CONFIG_ERRORS: list[str] = []


def _get_int(key: str, default: int) -> int:
    val = os.environ.get(key)
    if val is None or val.strip() == "":
        return default
    try:
        return int(val.strip())
    except ValueError:
        _CONFIG_ERRORS.append(f"{key} must be an integer (got {val!r}).")
        return default


def _normalize_username(val: str) -> str:
    val = val.strip().lstrip("@")
    return f"@{val}" if val else ""


API_ID = _get_int("API_ID", 0)
API_HASH = os.environ.get("API_HASH", "").strip()
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
MONGO_URI = os.environ.get("MONGO_URI", "").strip()
DATABASE_NAME = os.environ.get("DATABASE_NAME", "zipextractor")

# Owner & Official Channel Details
OWNER_USERNAME = _normalize_username(os.environ.get("OWNER_USERNAME", "@Im_MrDoom"))
CHANNEL_USERNAME = _normalize_username(os.environ.get("CHANNEL_USERNAME", "@Doom_bots"))
OWNER_URL = f"https://t.me/{OWNER_USERNAME.lstrip('@')}" if OWNER_USERNAME else ""
CHANNEL_URL = f"https://t.me/{CHANNEL_USERNAME.lstrip('@')}" if CHANNEL_USERNAME else ""

# Comma-separated admin IDs
ADMIN_IDS = [int(x.strip()) for x in os.environ.get("ADMIN_IDS", "").split(",") if x.strip().isdigit()]

MAX_FILE_SIZE_MB = _get_int("MAX_FILE_SIZE_MB", 2000)
FREE_DAILY_LIMIT = _get_int("FREE_DAILY_LIMIT", -1)  # -1 = Unlimited
FREE_COOLDOWN_SECONDS = _get_int("FREE_COOLDOWN_SECONDS", 0)
PREMIUM_DAILY_LIMIT = _get_int("PREMIUM_DAILY_LIMIT", 0)  # 0 = Unlimited
PREMIUM_DEFAULT_DAYS = _get_int("PREMIUM_DEFAULT_DAYS", 30)
TIMEZONE = os.environ.get("TIMEZONE", "Asia/Kolkata")

# Force Subscribe Defaults (can be managed dynamically via Admin Panel)
FORCE_SUB_ENABLED = _get_bool("FORCE_SUB_ENABLED", False)
_raw_fsub_channel = os.environ.get("FORCE_SUB_CHANNEL")
FORCE_SUB_CHANNEL = (_raw_fsub_channel.strip() if _raw_fsub_channel is not None else CHANNEL_USERNAME) or None
_raw_fsub_link = os.environ.get("FORCE_SUB_INVITE_LINK")
if _raw_fsub_link is not None:
    FORCE_SUB_INVITE_LINK = _raw_fsub_link.strip() or None
elif FORCE_SUB_CHANNEL == CHANNEL_USERNAME:
    FORCE_SUB_INVITE_LINK = CHANNEL_URL
else:
    FORCE_SUB_INVITE_LINK = None

# Auto-Delete Files Defaults (can be managed dynamically via Admin Panel)
AUTO_DELETE_ENABLED = _get_bool("AUTO_DELETE_ENABLED", True)
AUTO_DELETE_TIME = _get_int("AUTO_DELETE_TIME", 43200)  # Default 12 hours for extracted files
USER_AUTO_DELETE_ENABLED = _get_bool("USER_AUTO_DELETE_ENABLED", True)
USER_AUTO_DELETE_TIME = _get_int("USER_AUTO_DELETE_TIME", 300)  # Default 5 minutes for user-sent files

# URL Shortener Verification Defaults (can be managed dynamically via Admin Panel)
SHORTENER_ENABLED = _get_bool("SHORTENER_ENABLED", False)
SHORTENER_URL = os.environ.get("SHORTENER_URL", "").strip() or None
SHORTENER_API = os.environ.get("SHORTENER_API", "").strip() or None
VERIFY_DURATION_SECONDS = _get_int("VERIFY_DURATION_SECONDS", 43200)  # Default 12 hours
VERIFY_TUTORIAL_URL = os.environ.get("VERIFY_TUTORIAL_URL", "").strip() or None

# Anti-Bypass Settings (can be managed dynamically via Admin Panel)
ANTI_BYPASS_ENABLED = _get_bool("ANTI_BYPASS_ENABLED", True)
MIN_VERIFY_SECONDS = _get_int("MIN_VERIFY_SECONDS", 25)
MAX_BYPASS_STRIKES = _get_int("MAX_BYPASS_STRIKES", 5)


def get_config_errors() -> list[str]:
    """Return human-readable validation errors for required startup settings."""
    errors = list(_CONFIG_ERRORS)
    if API_ID <= 0 and not any(e.startswith("API_ID ") for e in errors):
        errors.append("API_ID is missing or invalid (must be a positive integer).")
    if not API_HASH:
        errors.append("API_HASH is missing.")
    if not BOT_TOKEN:
        errors.append("BOT_TOKEN is missing.")
    if not MONGO_URI:
        errors.append("MONGO_URI is missing.")
    elif not MONGO_URI.startswith(("mongodb://", "mongodb+srv://")):
        errors.append("MONGO_URI must start with 'mongodb://' or 'mongodb+srv://'.")
    try:
        import pytz
        pytz.timezone(TIMEZONE)
    except Exception:
        errors.append(f"TIMEZONE is invalid: {TIMEZONE!r}.")
    return errors
