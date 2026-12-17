import re
from flask import Blueprint, render_template, request, redirect, url_for, flash, g, abort
from werkzeug.security import generate_password_hash

from .db import query, execute
from .security import login_required

bp = Blueprint("admin", __name__, url_prefix="/admin")
ROLE = "admin"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@bp.route("/", methods=["GET", "POST"])
@login_required(ROLE)
def users():
    if request.method == "POST":           # create a government or admin account
        f = request.form
        name, email, pw, role = f.get("name", "").strip(), f.get("email", "").strip().lower(), f.get("password", ""), f.get("role")
        if role not in ("government", "admin") or not name or not EMAIL_RE.match(email) or len(pw) < 8:
            flash("flash.invalid_input", "error")
        elif query("SELECT 1 FROM users WHERE email=?", (email,), one=True):
            flash("flash.email_taken", "error")
        else:
            execute("INSERT INTO users(name,email,password_hash,role,status) VALUES(?,?,?,?,'active')",
                    (name[:80], email[:120], generate_password_hash(pw), role))
            flash("flash.saved", "ok")
        return redirect(url_for("admin.users"))
    role = request.args.get("role", "")
    rows = query("SELECT * FROM users" + (" WHERE role=?" if role in ("traveler", "agency", "driver", "government", "admin") else "")
                 + " ORDER BY (status='pending') DESC, created_at DESC",
                 (role,) if role in ("traveler", "agency", "driver", "government", "admin") else ())
    counts = query("SELECT role, COUNT(*) AS n FROM users GROUP BY role")
    return render_template("admin/users.html", rows=rows, role=role, counts={c["role"]: c["n"] for c in counts})


@bp.route("/users/<int:uid>/status", methods=["POST"])
@login_required(ROLE)
def set_status(uid):
    status = request.form.get("status")
    if status not in ("active", "disabled", "pending") or uid == g.user["id"]:
        abort(400)
    execute("UPDATE users SET status=? WHERE id=?", (status, uid))
    flash("flash.saved", "ok")
    return redirect(request.referrer or url_for("admin.users"))


@bp.route("/cities", methods=["GET", "POST"])
@login_required(ROLE)
def cities():
    if request.method == "POST":
        f = request.form
        try:
            name = f.get("name", "").strip()[:60]
            lat, lng = float(f.get("lat")), float(f.get("lng"))
            if not name or not (-90 <= lat <= 90 and -180 <= lng <= 180):
                raise ValueError
            if query("SELECT 1 FROM cities WHERE name=?", (name,), one=True):
                flash("flash.exists", "error")
            else:
                execute("INSERT INTO cities(name,lat,lng) VALUES(?,?,?)", (name, lat, lng))
                flash("flash.saved", "ok")
        except (TypeError, ValueError):
            flash("flash.invalid_input", "error")
        return redirect(url_for("admin.cities"))
    rows = query("""SELECT c.*, (SELECT COUNT(*) FROM trips t WHERE t.origin_id=c.id OR t.dest_id=c.id) AS used
                    FROM cities c ORDER BY name""")
    return render_template("admin/cities.html", rows=rows)


@bp.route("/cities/<int:cid>/delete", methods=["POST"])
@login_required(ROLE)
def delete_city(cid):
    if query("SELECT 1 FROM trips WHERE origin_id=? OR dest_id=?", (cid, cid), one=True):
        flash("flash.city_in_use", "error")
    else:
        execute("DELETE FROM cities WHERE id=?", (cid,))
        flash("flash.saved", "ok")
    return redirect(url_for("admin.cities"))


@bp.route("/overview")
@login_required(ROLE)
def overview():
    rows = query("""SELECT bk.code, bk.passenger, bk.seats, bk.total, bk.status, bk.created_at, t.depart_at,
                           o.name AS origin, d.name AS dest, u.agency_name AS agency
                    FROM bookings bk JOIN trips t ON t.id=bk.trip_id JOIN cities o ON o.id=t.origin_id
                    JOIN cities d ON d.id=t.dest_id JOIN users u ON u.id=t.agency_id
                    ORDER BY bk.created_at DESC LIMIT 200""")
    return render_template("admin/overview.html", rows=rows)
