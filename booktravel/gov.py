from datetime import datetime, timedelta
from flask import Blueprint, render_template, request, jsonify

from .db import query
from .security import login_required

bp = Blueprint("gov", __name__, url_prefix="/gov")
ROLES = ("government", "admin")
LIVE = "b.status IN ('confirmed','boarded')"


@bp.route("/")
@login_required(*ROLES)
def dashboard():
    days = request.args.get("days", 30, type=int)
    days = days if days in (7, 30, 90) else 30
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d 00:00")

    totals = query(f"""
        SELECT COUNT(DISTINCT t.id) AS trips,
               COALESCE(SUM(t.seats_total),0) AS capacity,
               (SELECT COALESCE(SUM(b.seats),0) FROM bookings b JOIN trips t2 ON t2.id=b.trip_id
                 WHERE {LIVE} AND t2.status='open' AND t2.depart_at>=?) AS passengers,
               (SELECT COALESCE(SUM(b.total),0) FROM bookings b JOIN trips t2 ON t2.id=b.trip_id
                 WHERE {LIVE} AND t2.status='open' AND t2.depart_at>=?) AS revenue,
               (SELECT COUNT(*) FROM users WHERE role='agency' AND status='active') AS agencies,
               (SELECT COUNT(*) FROM users WHERE role='traveler') AS travelers
        FROM trips t WHERE t.status='open' AND t.depart_at>=?""", (since, since, since), one=True)

    routes = query(f"""
        SELECT o.name AS origin, d.name AS dest, o.lat AS olat, o.lng AS olng, d.lat AS dlat, d.lng AS dlng,
               COUNT(DISTINCT t.id) AS trips, SUM(t.seats_total) AS capacity,
               COALESCE(SUM((SELECT COALESCE(SUM(b.seats),0) FROM bookings b WHERE b.trip_id=t.id AND {LIVE})),0) AS passengers
        FROM trips t JOIN cities o ON o.id=t.origin_id JOIN cities d ON d.id=t.dest_id
        WHERE t.status='open' AND t.depart_at>=? GROUP BY t.origin_id, t.dest_id ORDER BY passengers DESC""", (since,))

    daily = query(f"""
        SELECT substr(t.depart_at,1,10) AS day, COALESCE(SUM(b.seats),0) AS passengers
        FROM trips t LEFT JOIN bookings b ON b.trip_id=t.id AND {LIVE}
        WHERE t.status='open' AND t.depart_at>=? GROUP BY day ORDER BY day""", (since,))

    hours = query(f"""
        SELECT substr(t.depart_at,12,2) AS hour, COALESCE(SUM(b.seats),0) AS passengers
        FROM trips t LEFT JOIN bookings b ON b.trip_id=t.id AND {LIVE}
        WHERE t.status='open' AND t.depart_at>=? GROUP BY hour ORDER BY hour""", (since,))

    agencies = query(f"""
        SELECT u.agency_name AS name, COUNT(DISTINCT t.id) AS trips,
               COALESCE(SUM((SELECT COALESCE(SUM(b.seats),0) FROM bookings b WHERE b.trip_id=t.id AND {LIVE})),0) AS passengers
        FROM users u JOIN trips t ON t.agency_id=u.id AND t.status='open' AND t.depart_at>=?
        WHERE u.role='agency' GROUP BY u.id ORDER BY passengers DESC""", (since,))

    map_routes = [dict(origin=r["origin"], dest=r["dest"], olat=r["olat"], olng=r["olng"], dlat=r["dlat"],
                       dlng=r["dlng"], passengers=r["passengers"]) for r in routes]
    return render_template("gov/dashboard.html", totals=totals, routes=routes, daily=daily, hours=hours,
                           agencies=agencies, days=days, map_routes=map_routes)
