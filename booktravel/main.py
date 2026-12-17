import secrets
import string
import uuid
from io import BytesIO
from datetime import datetime, timedelta
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, g, jsonify, current_app, send_file

from .db import query, execute, get_db, begin_write, SEATS_LEFT
from .i18n import translate
from .security import login_required, check_csrf

bp = Blueprint("main", __name__)

NOW_FMT = "%Y-%m-%d %H:%M"
CANCEL_BEFORE_HOURS = 1
MAX_SEATS = 5


def now_str():
    return datetime.now().strftime(NOW_FMT)


def cities():
    return query("SELECT * FROM cities ORDER BY name")


TRIP_SELECT = f"""
SELECT t.*, {SEATS_LEFT} AS seats_left,
       o.name AS origin, o.lat AS olat, o.lng AS olng,
       d.name AS dest,   d.lat AS dlat, d.lng AS dlng,
       u.agency_name AS agency, b.plate AS plate
FROM trips t
JOIN cities o ON o.id=t.origin_id JOIN cities d ON d.id=t.dest_id
JOIN users u ON u.id=t.agency_id JOIN buses b ON b.id=t.bus_id
"""


@bp.route("/")
def index():
    soon = query(TRIP_SELECT + " WHERE t.status='open' AND t.depart_at >= ? "
                 "AND " + SEATS_LEFT + " > 0 ORDER BY t.depart_at LIMIT 6", (now_str(),))
    popular = query(f"""SELECT t.origin_id, t.dest_id, o.name AS origin, d.name AS dest, MIN(t.price) AS price,
                        COUNT(*) AS n, MAX({SEATS_LEFT}) AS seats FROM trips t
                        JOIN cities o ON o.id=t.origin_id JOIN cities d ON d.id=t.dest_id
                        WHERE t.status='open' AND t.depart_at >= ? GROUP BY t.origin_id, t.dest_id
                        ORDER BY n DESC LIMIT 3""", (now_str(),))
    return render_template("index.html", cities=cities(), soon=soon, popular=popular,
                           today=datetime.now().strftime("%Y-%m-%d"))


@bp.route("/trips")
def trips():
    o = request.args.get("origin", type=int)
    d = request.args.get("dest", type=int)
    date = request.args.get("date", "").strip()
    time = request.args.get("time", "").strip()
    sql, args = TRIP_SELECT + " WHERE t.status='open'", []
    qtxt = request.args.get("q", "").strip()[:60]
    if qtxt:
        sql += " AND d.name LIKE ?"; args.append(f"%{qtxt}%")
    if o:
        sql += " AND t.origin_id=?"; args.append(o)
    if d:
        sql += " AND t.dest_id=?"; args.append(d)
    earliest = now_str()
    if date:
        try:
            datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            date = ""
    if date:
        start = f"{date} {time}" if _valid_time(time) else f"{date} 00:00"
        earliest = max(earliest, start)
        sql += " AND substr(t.depart_at,1,10)=?"; args.append(date)
    elif _valid_time(time):
        pass  # time without a date is ignored
    sql += " AND t.depart_at >= ? ORDER BY t.depart_at LIMIT 100"; args.append(earliest)
    rows = query(sql, args)
    pairs = {(r["origin"], r["dest"]): dict(origin=r["origin"], dest=r["dest"], olat=r["olat"], olng=r["olng"],
                                            dlat=r["dlat"], dlng=r["dlng"]) for r in rows}
    return render_template("trips.html", trips=rows, cities=cities(), q=dict(origin=o, dest=d, date=date, time=time),
                           pairs=list(pairs.values()), today=datetime.now().strftime("%Y-%m-%d"))


def _valid_time(s):
    try:
        datetime.strptime(s, "%H:%M"); return True
    except (ValueError, TypeError):
        return False


@bp.route("/trip/<int:trip_id>")
def trip(trip_id):
    row = query(TRIP_SELECT + " WHERE t.id=?", (trip_id,), one=True)
    if not row:
        abort(404)
    return render_template("trip.html", trip=row, max_seats=min(MAX_SEATS, max(row["seats_left"], 1)))


@bp.route("/trip/<int:trip_id>/book", methods=["POST"])
@login_required("traveler")
def book(trip_id):
    seats = request.form.get("seats", type=int)
    passenger = (request.form.get("passenger") or g.user["name"]).strip()[:80]
    if seats is None or not 1 <= seats <= MAX_SEATS or not passenger:
        abort(400)
    code, _, error = _create_booking(trip_id, g.user["id"], seats, passenger)
    if error:
        flash(error, "error")
        if error == "flash.trip_unavailable":
            return redirect(url_for("main.trips"))
        return redirect(url_for("main.trip", trip_id=trip_id))
    flash("flash.booked", "ok")
    return redirect(url_for("main.ticket", code=code))


@bp.route("/api/bookings", methods=["POST"])
@login_required("traveler")
def sync_booking():
    data = request.get_json()
    trip_id = data.get("trip_id") if isinstance(data, dict) else None
    seats = data.get("seats") if isinstance(data, dict) else None
    passenger = data.get("passenger", "") if isinstance(data, dict) else ""
    request_id = data.get("request_id") if isinstance(data, dict) else None
    if type(trip_id) is not int or type(seats) is not int or not 1 <= seats <= MAX_SEATS:
        abort(400)
    passenger = str(passenger).strip()[:80]
    if not passenger or not isinstance(request_id, str):
        abort(400)
    try:
        request_id = str(uuid.UUID(request_id))
    except ValueError:
        abort(400)

    code, booking_status, error = _create_booking(
        trip_id, g.user["id"], seats, passenger, request_id
    )
    if error:
        return jsonify(status="rejected", message=translate(error, g.lang)), 409
    if booking_status == "cancelled":
        return jsonify(status="rejected", message=translate("flash.cannot_cancel", g.lang)), 409
    return jsonify(
        status="confirmed",
        code=code,
        ticket_url=url_for("main.ticket", code=code),
    )


def _create_booking(trip_id, user_id, seats, passenger, request_id=None):
    db = get_db()
    begin_write(db)
    try:
        if current_app.config["DB_BACKEND"] == "mysql":
            db.execute("SELECT id FROM trips WHERE id=? FOR UPDATE", (trip_id,)).fetchone()
        if request_id:
            existing = db.execute(
                "SELECT code, status FROM bookings WHERE user_id=? AND client_request_id=?",
                (user_id, request_id),
            ).fetchone()
            if existing:
                db.execute("COMMIT")
                return existing["code"], existing["status"], None
        t = db.execute(TRIP_SELECT + " WHERE t.id=?", (trip_id,)).fetchone()
        if not t or t["status"] != "open" or t["depart_at"] < now_str():
            db.execute("ROLLBACK")
            return None, None, "flash.trip_unavailable"
        if seats > t["seats_left"]:
            db.execute("ROLLBACK")
            return None, None, "flash.not_enough_seats"
        code = "BT-" + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(7))
        db.execute(
            "INSERT INTO bookings(code,trip_id,user_id,passenger,seats,total,client_request_id) "
            "VALUES(?,?,?,?,?,?,?)",
            (code, trip_id, user_id, passenger, seats, seats * t["price"], request_id),
        )
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK"); raise
    return code, "confirmed", None


@bp.route("/my/bookings")
@login_required("traveler")
def my_bookings():
    rows = query("""SELECT bk.*, t.depart_at, t.status AS trip_status, o.name AS origin, d.name AS dest, u.agency_name AS agency
                    FROM bookings bk JOIN trips t ON t.id=bk.trip_id JOIN cities o ON o.id=t.origin_id
                    JOIN cities d ON d.id=t.dest_id JOIN users u ON u.id=t.agency_id
                    WHERE bk.user_id=? ORDER BY t.depart_at DESC""", (g.user["id"],))
    return render_template("my_bookings.html", rows=rows, now=now_str())


def _ticket_row(code):
    return query("""
        SELECT bk.code, bk.passenger, bk.seats, bk.total, bk.status AS bstatus, bk.user_id, bk.id AS booking_id,
               t.id AS trip_id, t.agency_id, t.depart_at, t.price,
               o.name AS origin, d.name AS dest, u.agency_name AS agency, b.plate AS plate
        FROM bookings bk JOIN trips t ON t.id=bk.trip_id
        JOIN cities o ON o.id=t.origin_id JOIN cities d ON d.id=t.dest_id
        JOIN users u ON u.id=t.agency_id JOIN buses b ON b.id=t.bus_id
        WHERE bk.code=?""", (code,), one=True)


def _authorize_ticket(row):
    if g.user["role"] == "traveler" and row["user_id"] != g.user["id"]:
        abort(403)
    if g.user["role"] == "agency" and row["agency_id"] != g.user["id"]:
        abort(403)
    if g.user["role"] == "driver" and row["agency_id"] != g.user["agency_id"]:
        abort(403)


@bp.route("/ticket/<code>")
@login_required()
def ticket(code):
    row = _ticket_row(code)
    if not row:
        abort(404)
    _authorize_ticket(row)
    return render_template("ticket.html", b=row)


@bp.route("/ticket/<code>/qr")
@login_required()
def ticket_qr(code):
    row = _ticket_row(code)
    if not row:
        abort(404)
    _authorize_ticket(row)

    import qrcode

    image = qrcode.make(row["code"])
    output = BytesIO()
    image.save(output, format="PNG")
    response = send_file(BytesIO(output.getvalue()), mimetype="image/png")
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.route("/booking/<int:bid>/cancel", methods=["POST"])
@login_required("traveler")
def cancel(bid):
    db = get_db()
    db.execute("BEGIN IMMEDIATE")
    try:
        b = db.execute(
            "SELECT bk.status, t.depart_at FROM bookings bk JOIN trips t ON t.id=bk.trip_id "
            "WHERE bk.id=? AND bk.user_id=?",
            (bid, g.user["id"]),
        ).fetchone()
        if not b:
            db.execute("ROLLBACK")
            abort(404)
        limit = (datetime.now() + timedelta(hours=CANCEL_BEFORE_HOURS)).strftime(NOW_FMT)
        if b["status"] != "confirmed" or b["depart_at"] < limit:
            db.execute("ROLLBACK")
            flash("flash.cannot_cancel", "error")
        else:
            updated = db.execute(
                "UPDATE bookings SET status='cancelled' WHERE id=? AND status='confirmed'", (bid,)
            ).rowcount
            if updated:
                db.execute("COMMIT")
                flash("flash.cancelled", "ok")
            else:
                db.execute("ROLLBACK")
                flash("flash.cannot_cancel", "error")
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    return redirect(url_for("main.my_bookings"))


@bp.route("/api/cities")
def api_cities():
    return jsonify([dict(id=c["id"], name=c["name"], lat=c["lat"], lng=c["lng"]) for c in cities()])
