from datetime import datetime, timedelta
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, g, current_app
from werkzeug.security import generate_password_hash

from .db import query, execute, get_db, begin_write, SEATS_LEFT
from .security import login_required
from .main import cities, now_str, NOW_FMT
from .auth import EMAIL_RE

bp = Blueprint("agency", __name__, url_prefix="/agency")
ROLE = "agency"


def active_required(fn):
    """Agencies must be approved by the admin before they can publish trips."""
    from functools import wraps

    @wraps(fn)
    def w(*a, **kw):
        if g.user["status"] != "active":
            flash("flash.agency_pending", "warn")
            return redirect(url_for("agency.dashboard"))
        return fn(*a, **kw)
    return w


@bp.route("/")
@login_required(ROLE)
def dashboard():
    aid = g.user["id"]
    stats = query(f"""
        SELECT COUNT(*) AS trips,
               COALESCE(SUM(t.seats_total),0) AS capacity,
               COALESCE(SUM(t.seats_total - {SEATS_LEFT}),0) AS sold,
               COALESCE(SUM((SELECT COALESCE(SUM(b.total),0) FROM bookings b
                             WHERE b.trip_id=t.id AND b.status IN ('confirmed','boarded'))),0) AS revenue
        FROM trips t WHERE t.agency_id=? AND t.status='open'""", (aid,), one=True)
    upcoming = query(f"""SELECT t.*, o.name AS origin, d.name AS dest, {SEATS_LEFT} AS seats_left, b.plate
        FROM trips t JOIN cities o ON o.id=t.origin_id JOIN cities d ON d.id=t.dest_id JOIN buses b ON b.id=t.bus_id
        WHERE t.agency_id=? AND t.depart_at>=? ORDER BY t.depart_at LIMIT 50""", (aid, now_str()))
    return render_template("agency/dashboard.html", stats=stats, trips=upcoming)


@bp.route("/buses", methods=["GET", "POST"])
@login_required(ROLE)
@active_required
def buses():
    if request.method == "POST":
        plate = request.form.get("plate", "").strip().upper()[:20]
        cap = request.form.get("capacity", type=int)
        if not plate or not cap or not 1 <= cap <= 100:
            flash("flash.invalid_input", "error")
        elif query("SELECT 1 FROM buses WHERE plate=?", (plate,), one=True):
            flash("flash.plate_taken", "error")
        else:
            execute("INSERT INTO buses(agency_id,plate,capacity) VALUES(?,?,?)", (g.user["id"], plate, cap))
            flash("flash.saved", "ok")
        return redirect(url_for("agency.buses"))
    rows = query("SELECT * FROM buses WHERE agency_id=? ORDER BY plate", (g.user["id"],))
    return render_template("agency/buses.html", buses=rows)


@bp.route("/drivers", methods=["GET", "POST"])
@login_required(ROLE)
@active_required
def drivers():
    if request.method == "POST":
        name = request.form.get("name", "").strip()[:80]
        email = request.form.get("email", "").strip().lower()[:120]
        phone = request.form.get("phone", "").strip()[:30]
        password = request.form.get("password", "")
        if not name or not EMAIL_RE.match(email) or len(password) < 8:
            flash("flash.invalid_input", "error")
        elif query("SELECT 1 FROM users WHERE email=?", (email,), one=True):
            flash("flash.email_taken", "error")
        else:
            execute(
                "INSERT INTO users(name,email,phone,password_hash,role,status,agency_name,agency_id) "
                "VALUES(?,?,?,?, 'driver','active',?,?)",
                (name, email, phone, generate_password_hash(password), g.user["agency_name"], g.user["id"]),
            )
            flash("flash.driver_created", "ok")
        return redirect(url_for("agency.drivers"))

    rows = query("SELECT * FROM users WHERE role='driver' AND agency_id=? ORDER BY name", (g.user["id"],))
    return render_template("agency/drivers.html", drivers=rows)


@bp.route("/buses/<int:bid>/toggle", methods=["POST"])
@login_required(ROLE)
def toggle_bus(bid):
    execute("UPDATE buses SET active = 1 - active WHERE id=? AND agency_id=?", (bid, g.user["id"]))
    return redirect(url_for("agency.buses"))


@bp.route("/trips/new", methods=["GET", "POST"])
@login_required(ROLE)
@active_required
def new_trip():
    my_buses = query("SELECT * FROM buses WHERE agency_id=? AND active=1 ORDER BY plate", (g.user["id"],))
    if request.method == "POST":
        f = request.form
        try:
            bus = query("SELECT * FROM buses WHERE id=? AND agency_id=? AND active=1",
                        (f.get("bus_id", type=int), g.user["id"]), one=True)
            o, d = f.get("origin", type=int), f.get("dest", type=int)
            when = datetime.strptime(f"{f.get('date')} {f.get('time')}", NOW_FMT)
            price = int(f.get("price", ""))
            seats = int(f.get("seats") or (bus["capacity"] if bus else 0))
            if not bus or not o or not d or o == d or price < 0 or not 1 <= seats <= bus["capacity"]:
                raise ValueError
            if when.strftime(NOW_FMT) < now_str():
                raise ValueError
        except (ValueError, TypeError):
            flash("flash.invalid_input", "error")
            return render_template("agency/trip_form.html", buses=my_buses, cities=cities(), form=f,
                                   today=datetime.now().strftime("%Y-%m-%d")), 400
        # a bus cannot be in two trips within 3 hours of each other
        lo = (when - timedelta(hours=3)).strftime(NOW_FMT)
        hi = (when + timedelta(hours=3)).strftime(NOW_FMT)
        if query("SELECT 1 FROM trips WHERE bus_id=? AND status='open' AND depart_at>? AND depart_at<?",
                 (bus["id"], lo, hi), one=True):
            flash("flash.bus_busy", "error")
            return render_template("agency/trip_form.html", buses=my_buses, cities=cities(), form=f,
                                   today=datetime.now().strftime("%Y-%m-%d")), 409
        execute("INSERT INTO trips(agency_id,bus_id,origin_id,dest_id,depart_at,price,seats_total) VALUES(?,?,?,?,?,?,?)",
                (g.user["id"], bus["id"], o, d, when.strftime(NOW_FMT), price, seats))
        flash("flash.saved", "ok")
        return redirect(url_for("agency.dashboard"))
    return render_template("agency/trip_form.html", buses=my_buses, cities=cities(), form={},
                           today=datetime.now().strftime("%Y-%m-%d"))


def _own_trip(tid):
    t = query(f"""SELECT t.*, o.name AS origin, d.name AS dest, b.plate, {SEATS_LEFT} AS seats_left
                  FROM trips t JOIN cities o ON o.id=t.origin_id JOIN cities d ON d.id=t.dest_id JOIN buses b ON b.id=t.bus_id
                  WHERE t.id=? AND t.agency_id=?""", (tid, g.user["id"]), one=True)
    if not t:
        abort(404)
    return t


@bp.route("/trips/<int:tid>")
@login_required(ROLE)
def trip_detail(tid):
    t = _own_trip(tid)
    rows = query("""SELECT bk.*, u.phone FROM bookings bk JOIN users u ON u.id=bk.user_id
                    WHERE bk.trip_id=? ORDER BY bk.created_at""", (tid,))
    return render_template("agency/trip_detail.html", trip=t, rows=rows)


@bp.route("/trips/<int:tid>/cancel", methods=["POST"])
@login_required(ROLE)
def cancel_trip(tid):
    _own_trip(tid)
    execute("UPDATE trips SET status='cancelled' WHERE id=?", (tid,))
    execute("UPDATE bookings SET status='cancelled' WHERE trip_id=? AND status='confirmed'", (tid,))
    flash("flash.trip_cancelled", "ok")
    return redirect(url_for("agency.dashboard"))


def board_ticket(code, agency_id):
    db = get_db()
    begin_write(db)
    try:
        lock = " FOR UPDATE" if current_app.config["DB_BACKEND"] == "mysql" else ""
        booking = db.execute(
            "SELECT bk.id, bk.status FROM bookings bk JOIN trips t ON t.id=bk.trip_id "
            "WHERE bk.code=? AND t.agency_id=?" + lock,
            (code, agency_id),
        ).fetchone()
        if not booking:
            db.execute("ROLLBACK")
            return "flash.ticket_unknown"
        if booking["status"] == "boarded":
            db.execute("ROLLBACK")
            return "flash.ticket_used"
        if booking["status"] == "cancelled":
            db.execute("ROLLBACK")
            return "flash.ticket_cancelled"
        updated = db.execute(
            "UPDATE bookings SET status='boarded' WHERE id=? AND status='confirmed'",
            (booking["id"],),
        ).rowcount
        if not updated:
            db.execute("ROLLBACK")
            return "flash.ticket_used"
        db.execute("COMMIT")
        return "flash.ticket_ok"
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


@bp.route("/board", methods=["POST"])
@login_required(ROLE)
def board():
    code = request.form.get("code", "").strip().upper()
    message = board_ticket(code, g.user["id"])
    category = "ok" if message == "flash.ticket_ok" else (
        "warn" if message == "flash.ticket_used" else "error"
    )
    flash(message, category)
    return redirect(request.form.get("back") if (request.form.get("back") or "").startswith("/agency") else url_for("agency.dashboard"))
