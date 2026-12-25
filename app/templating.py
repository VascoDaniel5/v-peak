from datetime import datetime
from pathlib import Path

from fastapi.templating import Jinja2Templates

from app.utils import to_local_dt

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
ASSET_VERSION = "10"


def format_local_dt(dt: datetime, fmt: str = "%b %d, %Y") -> str:
    if dt is None:
        return ""
    return to_local_dt(dt).strftime(fmt)


templates.env.filters["local_dt"] = format_local_dt
templates.env.globals["asset_v"] = ASSET_VERSION
