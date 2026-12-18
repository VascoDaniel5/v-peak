import hmac
import time
from collections import defaultdict
from urllib.parse import quote

import bcrypt
from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.config import ADMIN_PASSWORD_HASH, ADMIN_USERNAME

# In-memory login rate limiting (5 failed attempts per 15 minutes per IP)
MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 900
_failed_login_attempts: dict[str, list[float]] = defaultdict(list)

PUBLIC_EXACT_PATHS = {"/login", "/health", "/offline", "/sw.js", "/manifest.json"}


def get_client_ip(request: Request) -> str:
    cf_ip = request.headers.get("cf-connecting-ip")
    if cf_ip:
        return cf_ip.strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def is_rate_limited(ip: str) -> bool:
    now = time.time()
    recent = [t for t in _failed_login_attempts[ip] if now - t < LOGIN_WINDOW_SECONDS]
    _failed_login_attempts[ip] = recent
    return len(recent) >= MAX_LOGIN_ATTEMPTS


def record_failed_login(ip: str) -> None:
    _failed_login_attempts[ip].append(time.time())


def clear_failed_logins(ip: str) -> None:
    _failed_login_attempts.pop(ip, None)


def verify_credentials(username: str, password: str) -> bool:
    user_ok = hmac.compare_digest(username.strip(), ADMIN_USERNAME)
    try:
        pass_ok = bcrypt.checkpw(password.encode("utf-8"), ADMIN_PASSWORD_HASH.encode("utf-8"))
    except ValueError:
        pass_ok = False
    return user_ok and pass_ok


async def auth_guard_middleware(request: Request, call_next):
    path = request.url.path
    if path in PUBLIC_EXACT_PATHS or path.startswith("/static/"):
        return await call_next(request)

    if not request.session.get("authenticated"):
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Authentication required"}, status_code=401)
        next_url = path
        if request.url.query:
            next_url += f"?{request.url.query}"
        return RedirectResponse(url=f"/login?next={quote(next_url, safe='')}", status_code=303)

    return await call_next(request)
