import secrets
from functools import wraps
from flask import session, request, abort, redirect, url_for, g, flash

HOME_BY_ROLE = {
    "traveler": "main.index",
    "agency": "agency.dashboard",
    "driver": "driver.dashboard",
    "government": "gov.dashboard",
    "admin": "admin.users",
}


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def check_csrf():
    sent = request.form.get("_csrf", "") or request.headers.get("X-CSRF-Token", "")
    good = session.get("_csrf", "")
    if not good or not secrets.compare_digest(sent, good):
        abort(400, "Invalid CSRF token")


def login_required(*roles):
    """@login_required() -> any logged-in user; @login_required('agency','admin') -> those roles."""
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if g.user is None:
                flash("flash.login_first", "warn")
                return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
            if roles and g.user["role"] not in roles:
                abort(403)
            return fn(*a, **kw)
        return wrapper
    return deco


def safe_next(url):
    """Only allow redirects to local paths."""
    if url and url.startswith("/") and not url.startswith("//") and "\\" not in url:
        return url
    return None
