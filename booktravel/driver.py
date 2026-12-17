from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .agency import board_ticket
from .db import SEATS_LEFT, query
from .main import now_str
from .security import login_required

bp = Blueprint("driver", __name__, url_prefix="/driver")


def _active_agency():
    agency = query(
        "SELECT id,status FROM users WHERE id=? AND role='agency'",
        (g.user["agency_id"],),
        one=True,
    )
    if not agency or agency["status"] != "active":
        abort(403)


@bp.route("/")
@login_required("driver")
def dashboard():
    _active_agency()
    trips = query(
        f"""SELECT t.*, o.name AS origin, d.name AS dest, b.plate,
                   {SEATS_LEFT} AS seats_left
            FROM trips t
            JOIN cities o ON o.id=t.origin_id JOIN cities d ON d.id=t.dest_id
            JOIN buses b ON b.id=t.bus_id
            WHERE t.agency_id=? AND t.depart_at>=?
            ORDER BY t.depart_at LIMIT 50""",
        (g.user["agency_id"], now_str()),
    )
    return render_template("driver/dashboard.html", trips=trips)


@bp.route("/board", methods=["POST"])
@login_required("driver")
def board():
    _active_agency()
    code = request.form.get("code", "").strip().upper()
    message = board_ticket(code, g.user["agency_id"])
    category = "ok" if message == "flash.ticket_ok" else (
        "warn" if message == "flash.ticket_used" else "error"
    )
    flash(message, category)
    return redirect(url_for("driver.dashboard"))
