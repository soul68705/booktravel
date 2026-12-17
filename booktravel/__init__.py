import os
import secrets
from datetime import datetime
from flask import Flask, g, session, request, redirect, url_for, render_template, send_from_directory

from . import db as dbm
from .i18n import LANGS, LANG_NAMES, translate
from .security import csrf_token


def _secret_key(instance_path):
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    path = os.path.join(instance_path, "secret_key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
        os.chmod(path, 0o600)
    with open(path) as f:
        return f.read().strip()


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)
    app.config.update(
        DATABASE=os.environ.get("BOOKTRAVEL_DATABASE", os.path.join(app.instance_path, "booktravel.sqlite")),
        DB_BACKEND="mysql" if os.environ.get("MYSQL_HOST") else "sqlite",
        MYSQL_HOST=os.environ.get("MYSQL_HOST", ""),
        MYSQL_PORT=int(os.environ.get("MYSQL_PORT", "3306")),
        MYSQL_DATABASE=os.environ.get("MYSQL_DATABASE", ""),
        MYSQL_USER=os.environ.get("MYSQL_USER", ""),
        MYSQL_PASSWORD=os.environ.get("MYSQL_PASSWORD", ""),
        MYSQL_SSL_CA=os.environ.get("MYSQL_SSL_CA", ""),
        SECRET_KEY=_secret_key(app.instance_path),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",  # set 1 behind HTTPS
        MAX_CONTENT_LENGTH=1024 * 1024,
        DEFAULT_LANG="fr",
    )
    if test_config:
        app.config.update(test_config)
    if app.config["DB_BACKEND"] == "mysql":
        missing = [key for key in ("MYSQL_HOST", "MYSQL_DATABASE", "MYSQL_USER") if not app.config[key]]
        if missing:
            raise RuntimeError("Missing MySQL configuration: " + ", ".join(missing))

    app.teardown_appcontext(dbm.close_db)

    with app.app_context():
        dbm.init_db()
        from .seed import seed_base
        seed_base()

    @app.before_request
    def load_user():
        uid = session.get("uid")
        g.user = None
        if uid:
            u = dbm.query("SELECT * FROM users WHERE id=?", (uid,), one=True)
            if u and u["status"] != "disabled":
                g.user = u
            else:
                session.pop("uid", None)
        lang = session.get("lang") or request.cookies.get("lang")
        g.lang = lang if lang in LANGS else app.config["DEFAULT_LANG"]

    @app.before_request
    def csrf_protect():
        if request.method == "POST":
            from .security import check_csrf
            check_csrf()

    @app.context_processor
    def inject():
        return dict(
            t=lambda k, **kw: translate(k, g.lang, **kw),
            lang=g.lang, LANGS=LANGS, LANG_NAMES=LANG_NAMES,
            csrf_token=csrf_token, current_user=g.user,
            fmt_money=lambda v: f"{int(v):,}".replace(",", " ") + " FBu",
            fmt_dt=_fmt_dt,
        )

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return resp

    @app.route("/lang/<code>")
    def set_lang(code):
        from .security import safe_next
        if code in LANGS:
            session["lang"] = code
        resp = redirect(safe_next(request.args.get("next")) or url_for("main.index"))
        if code in LANGS:
            resp.set_cookie("lang", code, max_age=31536000, samesite="Lax")
        return resp

    @app.route("/service-worker.js")
    def service_worker():
        response = send_from_directory(app.static_folder, "service-worker.js")
        response.headers["Service-Worker-Allowed"] = "/"
        response.headers["Cache-Control"] = "no-cache"
        return response

    for code in (400, 403, 404, 500):
        app.register_error_handler(code, lambda e, c=code: (render_template("error.html", code=c), c))

    from . import main, auth, agency, gov, admin, driver
    for bp in (main.bp, auth.bp, agency.bp, gov.bp, admin.bp, driver.bp):
        app.register_blueprint(bp)

    from .seed import register_cli
    register_cli(app)
    return app


def _fmt_dt(s):
    try:
        d = datetime.strptime(s, "%Y-%m-%d %H:%M")
        return d.strftime("%d/%m/%Y %H:%M")
    except (TypeError, ValueError):
        return s
