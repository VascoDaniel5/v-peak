import os
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

load_dotenv()

APP_ENV = os.getenv("APP_ENV", "production").strip().lower()
IS_PRODUCTION = APP_ENV == "production"

SECRET_KEY = os.getenv("SECRET_KEY", "").strip()
if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY is missing in .env")

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin").strip()
ADMIN_PASSWORD_HASH = os.getenv("ADMIN_PASSWORD_HASH", "").strip()
if not ADMIN_PASSWORD_HASH:
    raise RuntimeError("ADMIN_PASSWORD_HASH is missing in .env")

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./workouts.db").strip()
HTTPS_ONLY = os.getenv("HTTPS_ONLY", "false").strip().lower() in ("1", "true", "yes")
LOCAL_TZ = ZoneInfo(os.getenv("APP_TIMEZONE", "Europe/Lisbon"))