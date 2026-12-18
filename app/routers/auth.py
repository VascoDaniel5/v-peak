from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.auth import (
    clear_failed_logins,
    get_client_ip,
    is_rate_limited,
    record_failed_login,
    verify_credentials,
)
from app.config import ADMIN_USERNAME
from app.templating import templates
from app.utils import safe_redirect

router = APIRouter()


@router.get("/health")
def health_check():
    return {"status": "ok"}


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/"):
    if request.session.get("authenticated"):
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"error": None, "next_url": safe_redirect(next)},
    )


@router.post("/login", response_class=HTMLResponse)
async def login_submit(request: Request):
    ip = get_client_ip(request)
    form = await request.form()
    username = str(form.get("username", ""))
    password = str(form.get("password", ""))
    next_url = safe_redirect(str(form.get("next", "/")))

    if is_rate_limited(ip):
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={
                "error": "Too many failed attempts. Try again in 15 minutes.",
                "next_url": next_url,
            },
            status_code=429,
        )

    if verify_credentials(username, password):
        clear_failed_logins(ip)
        request.session["authenticated"] = True
        request.session["user"] = ADMIN_USERNAME
        return RedirectResponse(url=next_url, status_code=303)

    record_failed_login(ip)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"error": "Invalid username or password.", "next_url": next_url},
        status_code=401,
    )


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)
