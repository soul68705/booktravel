import os
import secrets
import click
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash
from .db import query, execute

# Approximate city-centre coordinates. Admins can edit/add cities in the app.
CITIES = [
    ("Bujumbura", -3.3822, 29.3644), ("Gitega", -3.4271, 29.9246), ("Ngozi", -2.9075, 29.8306),
    ("Kayanza", -2.9221, 29.6293), ("Muyinga", -2.8451, 30.3410), ("Rumonge", -3.9737, 29.4386),
    ("Makamba", -4.1348, 29.8044), ("Rutana", -3.9279, 29.9928), ("Ruyigi", -3.4764, 30.2486),
    ("Cibitoke", -2.8849, 29.1245), ("Bubanza", -3.0804, 29.3916), ("Kirundo", -2.5845, 30.0959),
    ("Bururi", -3.9488, 29.6244), ("Muramvya", -3.2670, 29.6082), ("Karuzi", -3.1019, 30.1628),
    ("Cankuzo", -3.2190, 30.5528), ("Mwaro", -3.5100, 29.7125),
]


def seed_base():
    """Cities + first admin. Admin credentials come from ADMIN_EMAIL / ADMIN_PASSWORD,
    otherwise a random password is generated once and printed in the console."""
    if not query("SELECT 1 FROM cities LIMIT 1", one=True):
        for n, la, ln in CITIES:
            execute("INSERT INTO cities(name,lat,lng) VALUES(?,?,?)", (n, la, ln))
    if not query("SELECT 1 FROM users WHERE role='admin' LIMIT 1", one=True):
        email = os.environ.get("ADMIN_EMAIL", "admin@booktravel.bi").lower()
        pw = os.environ.get("ADMIN_PASSWORD")
        generated = pw is None
        if generated:
            pw = secrets.token_urlsafe(10)
        execute("INSERT INTO users(name,email,password_hash,role,status) VALUES(?,?,?,?,?)",
                ("Administrator", email, generate_password_hash(pw), "admin", "active"))
        if generated:
            print("\n" + "=" * 60 + f"\n FIRST ADMIN CREATED\n   email:    {email}\n   password: {pw}\n"
                  " Save this password now - it is shown only once.\n" + "=" * 60 + "\n")


def register_cli(app):
    @app.cli.command("seed-testers")
    def seed_testers():
        """Create the 12 local tester accounts and two sample agency trips."""
        tester_password = os.environ.get("TESTER_PASSWORD", "")
        if len(tester_password) < 8:
            raise click.ClickException("Set TESTER_PASSWORD (at least 8 characters) in the local environment first.")

        def ensure_user(number, name, role, agency_name=None, agency_id=None):
            email = f"tester{number:02d}@booktravel.test"
            row = query("SELECT id,role FROM users WHERE email=?", (email,), one=True)
            if row:
                if row["role"] != role:
                    raise click.ClickException(f"{email} already exists with a different role.")
                if role == "driver":
                    execute("UPDATE users SET agency_id=?,agency_name=? WHERE id=?",
                            (agency_id, agency_name, row["id"]))
                return row["id"]
            return execute(
                "INSERT INTO users(name,email,password_hash,role,status,agency_name,agency_id) "
                "VALUES(?,?,?,?, 'active',?,?)",
                (name, email, generate_password_hash(tester_password), role, agency_name, agency_id),
            )

        users = {}
        users[1] = ensure_user(1, "Test Traveler 1", "traveler")
        users[2] = ensure_user(2, "Test Agency Manager 1", "agency", "Test Agency One")
        users[3] = ensure_user(3, "Test Agency Manager 2", "agency", "Test Agency Two")
        users[5] = ensure_user(5, "Test Administrator", "admin")
        users[6] = ensure_user(6, "Test Government Analyst", "government")
        for number in range(7, 13):
            users[number] = ensure_user(number, f"Test Traveler {number - 6}", "traveler")
        users[4] = ensure_user(4, "Test Bus Driver", "driver", "Test Agency Two", users[3])

        def ensure_bus(agency_id, plate):
            row = query("SELECT id FROM buses WHERE plate=?", (plate,), one=True)
            return row["id"] if row else execute(
                "INSERT INTO buses(agency_id,plate,capacity) VALUES(?,?,?)",
                (agency_id, plate, 30),
            )

        origin = query("SELECT id FROM cities WHERE name='Bujumbura'", one=True)["id"]
        destination = query("SELECT id FROM cities WHERE name='Ngozi'", one=True)["id"]
        buses = (
            (users[2], ensure_bus(users[2], "TEST-A-001"), origin, destination, 2, 9),
            (users[3], ensure_bus(users[3], "TEST-B-001"), destination, origin, 3, 14),
        )
        for agency_id, bus_id, start, end, days, hour in buses:
            departure = (datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
                         + timedelta(days=days)).replace(hour=hour).strftime("%Y-%m-%d %H:%M")
            if not query("SELECT 1 FROM trips WHERE bus_id=? AND depart_at=?", (bus_id, departure), one=True):
                execute(
                    "INSERT INTO trips(agency_id,bus_id,origin_id,dest_id,depart_at,price,seats_total) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (agency_id, bus_id, start, end, departure, 6000, 30),
                )

        click.echo("12 tester profiles and two agency trips are ready.")
        click.echo("Shared password: read TESTER_PASSWORD from the local .env file.")
        for number in range(1, 13):
            role = "driver" if number == 4 else "agency" if number in (2, 3) else (
                "admin" if number == 5 else "government" if number == 6 else "traveler"
            )
            click.echo(f"{number:02d}. tester{number:02d}@booktravel.test — {role}")

    @app.cli.command("seed-demo")
    def seed_demo():
        """Add a demo agency, a demo traveler, a government account and sample trips."""
        def city(n):
            return query("SELECT id FROM cities WHERE name=?", (n,), one=True)["id"]
        demo_pw = "Demo12345"
        users = {}
        for key, name, email, role, agency in [
            ("agency", "Demo Agency Manager", "agency@demo.bi", "agency", "Ntahangwa Express"),
            ("traveler", "Demo Traveler", "traveler@demo.bi", "traveler", None),
            ("gov", "Ministry Analyst", "gov@demo.bi", "government", None),
        ]:
            row = query("SELECT id FROM users WHERE email=?", (email,), one=True)
            users[key] = row["id"] if row else execute(
                "INSERT INTO users(name,email,password_hash,role,status,agency_name) VALUES(?,?,?,?,?,?)",
                (name, email, generate_password_hash(demo_pw), role, "active", agency))
        bus = query("SELECT id FROM buses WHERE plate='DEMO-001'", one=True)
        bus_id = bus["id"] if bus else execute(
            "INSERT INTO buses(agency_id,plate,capacity) VALUES(?,?,?)", (users["agency"], "DEMO-001", 30))
        today = datetime.now().replace(minute=0, second=0, microsecond=0)
        n = 0
        for d in range(0, 4):
            for hh in (6, 9, 13, 15, 17):
                for a, b, price in (("Ngozi", "Bujumbura", 6000), ("Bujumbura", "Ngozi", 6000),
                                    ("Gitega", "Bujumbura", 5000)):
                    dep = (today + timedelta(days=d)).replace(hour=hh).strftime("%Y-%m-%d %H:%M")
                    if not query("SELECT 1 FROM trips WHERE bus_id=? AND depart_at=? AND origin_id=?",
                                 (bus_id, dep, city(a)), one=True):
                        execute("INSERT INTO trips(agency_id,bus_id,origin_id,dest_id,depart_at,price,seats_total)"
                                " VALUES(?,?,?,?,?,?,?)", (users["agency"], bus_id, city(a), city(b), dep, price, 30))
                        n += 1
        click.echo(f"Demo data ready ({n} trips added). Logins (password {demo_pw}): "
                   "agency@demo.bi, traveler@demo.bi, gov@demo.bi")
