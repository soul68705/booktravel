import re
from flask import Blueprint, render_template, request, redirect, url_for, flash, session, g
from werkzeug.security import generate_password_hash, check_password_hash

from .db import query, execute
from .security import HOME_BY_ROLE, safe_next

bp = Blueprint("auth", __name__)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DUMMY_HASH = generate_password_hash("not-a-real-password")  # equalises timing for unknown emails


@bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form
        name = f.get("name", "").strip()[:80]
        email = f.get("email", "").strip().lower()[:120]
        phone = f.get("phone", "").strip()[:30]
        pw = f.get("password", "")
        role = f.get("role", "traveler")
        agency_name = f.get("agency_name", "").strip()[:80]
        err = None
        if role not in ("traveler", "agency"):
            role = "traveler"
        if not name or not EMAIL_RE.match(email):
            err = "flash.invalid_input"
        elif len(pw) < 8:
            err = "flash.password_short"
        elif role == "agency" and not agency_name:
            err = "flash.invalid_input"
        elif query("SELECT 1 FROM users WHERE email=?", (email,), one=True):
            err = "flash.email_taken"
        if err:
            flash(err, "error")
            return render_template("register.html", form=f), 400
        status = "pending" if role == "agency" else "active"      # agencies are approved by the admin
        uid = execute("INSERT INTO users(name,email,phone,password_hash,role,status,agency_name) VALUES(?,?,?,?,?,?,?)",
                      (name, email, phone, generate_password_hash(pw), role, status, agency_name or None))
        session.clear()
        session["uid"] = uid
        flash("flash.agency_pending" if role == "agency" else "flash.welcome", "ok")
        return redirect(url_for(HOME_BY_ROLE[role]))
    return render_template("register.html", form={"role": request.args.get("role", "traveler")})


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        pw = request.form.get("password", "")
        u = query("SELECT * FROM users WHERE email=?", (email,), one=True)
        ok = check_password_hash(u["password_hash"] if u else DUMMY_HASH, pw)
        if not (u and ok) or u["status"] == "disabled":
            flash("flash.bad_login", "error")
            return render_template("login.html", email=email), 401
        lang = session.get("lang")
        session.clear()
        if lang:
            session["lang"] = lang
        session["uid"] = u["id"]
        return redirect(safe_next(request.args.get("next")) or url_for(HOME_BY_ROLE[u["role"]]))
    return render_template("login.html", email="")


@bp.route("/logout", methods=["POST"])
def logout():
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang
    return redirect(url_for("main.index"))


@bp.route("/account/password", methods=["GET", "POST"])
def change_password():
    if g.user is None:
        flash("flash.login_first", "warn")
        return redirect(url_for("auth.login", next=request.path))
    if request.method == "POST":
        cur, new, new2 = (request.form.get(k, "") for k in ("current", "new", "new2"))
        if not check_password_hash(g.user["password_hash"], cur):
            flash("flash.bad_current", "error")
        elif len(new) < 8:
            flash("flash.password_short", "error")
        elif new != new2:
            flash("flash.password_mismatch", "error")
        else:
            execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(new), g.user["id"]))
            flash("flash.password_changed", "ok")
            return redirect(url_for(HOME_BY_ROLE[g.user["role"]]))
        return render_template("password.html"), 400
    return render_template("password.html")
