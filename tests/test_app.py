import re
import pathlib
import sqlite3
import threading
import uuid
import pytest
from booktravel import create_app
from booktravel.i18n import T, LANGS
from booktravel.db import query, execute
from werkzeug.security import generate_password_hash

ROOT = pathlib.Path(__file__).resolve().parent.parent / "booktravel"


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAIL", "admin@test.bi")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminPass123")
    a = create_app({"TESTING": True, "DATABASE": str(tmp_path / "t.sqlite"), "SECRET_KEY": "x"})
    return a


def token(c, url="/login"):
    html = c.get(url).get_data(as_text=True)
    return re.search(r'name="_csrf" value="([^"]+)"', html).group(1)


def login(c, email, pw):
    return c.post("/login", data={"email": email, "password": pw, "_csrf": token(c)}, follow_redirects=True)


def csrf(c):
    with c.session_transaction() as s:
        return s["_csrf"]


def make_trip(app, seats=3):
    with app.app_context():
        aid = execute("INSERT INTO users(name,email,password_hash,role,status,agency_name) VALUES('A','a@t.bi',?, 'agency','active','Agency X')",
                      (generate_password_hash("Password1"),))
        bus = execute("INSERT INTO buses(agency_id,plate,capacity) VALUES(?,?,?)", (aid, "BUS-1", seats))
        return execute("INSERT INTO trips(agency_id,bus_id,origin_id,dest_id,depart_at,price,seats_total) VALUES(?,?,1,3,'2099-01-01 10:00',6000,?)",
                       (aid, bus, seats))


def register_traveler(c, email="t@t.bi"):
    return c.post("/register", data={"name": "Tess", "email": email, "password": "Password1", "role": "traveler", "_csrf": token(c, "/register")},
                  follow_redirects=True)


def test_translations_complete():
    for k, row in T.items():
        assert len(row) == 5 and all(row), k
    used = set()
    for p in [q for q in list(ROOT.rglob("*.html")) + list(ROOT.glob("*.py")) if q.name != "i18n.py"]:
        used |= set(re.findall(r"t\('([a-z_0-9]+\.[a-z_0-9.]+)'", p.read_text()))
        used |= set(re.findall(r'flash\("([a-z_.]+)"', p.read_text()))
    for pre, vals in (("status.", ("confirmed", "cancelled", "boarded", "active", "pending", "disabled")),
                      ("role.", ("traveler", "agency", "driver", "government", "admin")), ("error.", (400, 403, 404, 500))):
        used |= {pre + str(v) for v in vals}
    missing = sorted(k for k in used if k not in T and k.endswith(".") is False)
    assert not missing, missing


@pytest.mark.parametrize("lang", LANGS)
def test_pages_in_every_language(app, lang):
    c = app.test_client()
    c.get(f"/lang/{lang}")
    for url in ("/", "/trips", "/login", "/register"):
        r = c.get(url)
        assert r.status_code == 200 and f'lang="{lang}"' in r.get_data(as_text=True)


def test_register_and_book_flow(app):
    tid = make_trip(app)
    c = app.test_client()
    assert c.get(f"/trip/{tid}").status_code == 200
    r = register_traveler(c)
    assert r.status_code == 200
    r = c.post(f"/trip/{tid}/book", data={"seats": 2, "passenger": "Tess", "_csrf": csrf(c)}, follow_redirects=True)
    assert "BT-" in r.get_data(as_text=True)
    with app.app_context():
        assert query("SELECT SUM(seats) s FROM bookings", one=True)["s"] == 2


def test_offline_sync_api_is_idempotent(app):
    tid = make_trip(app, seats=1)
    c = app.test_client()
    register_traveler(c)
    payload = {
        "trip_id": tid,
        "seats": 1,
        "passenger": "Tess",
        "request_id": str(uuid.uuid4()),
    }
    headers = {"X-CSRF-Token": csrf(c)}

    first = c.post("/api/bookings", json=payload, headers=headers)
    retry = c.post("/api/bookings", json=payload, headers=headers)

    assert first.status_code == retry.status_code == 200
    assert first.get_json()["code"] == retry.get_json()["code"]
    assert first.get_json()["status"] == "confirmed"
    with app.app_context():
        assert query("SELECT COUNT(*) AS n FROM bookings", one=True)["n"] == 1


def test_offline_sync_api_rejects_missing_csrf(app):
    tid = make_trip(app)
    c = app.test_client()
    register_traveler(c)
    response = c.post("/api/bookings", json={
        "trip_id": tid, "seats": 1, "passenger": "Tess", "request_id": str(uuid.uuid4())
    })
    assert response.status_code == 400


def test_offline_sync_api_rejects_sold_out_trip(app):
    tid = make_trip(app, seats=1)
    c = app.test_client()
    register_traveler(c)
    csrf_token = csrf(c)
    c.post(f"/trip/{tid}/book", data={"seats": 1, "_csrf": csrf_token})

    response = c.post(
        "/api/bookings",
        json={"trip_id": tid, "seats": 1, "passenger": "Tess", "request_id": str(uuid.uuid4())},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert response.status_code == 409
    assert response.get_json()["status"] == "rejected"
    with app.app_context():
        assert query("SELECT COUNT(*) AS n FROM bookings", one=True)["n"] == 1


def test_cannot_overbook(app):
    tid = make_trip(app, seats=3)
    c = app.test_client(); register_traveler(c)
    c.post(f"/trip/{tid}/book", data={"seats": 2, "_csrf": csrf(c)})
    c.post(f"/trip/{tid}/book", data={"seats": 2, "_csrf": csrf(c)})  # only 1 left
    with app.app_context():
        assert query("SELECT SUM(seats) s FROM bookings", one=True)["s"] == 2


def test_concurrent_bookings_cannot_take_the_last_seat(app):
    tid = make_trip(app, seats=1)
    clients = [app.test_client(), app.test_client()]
    for i, c in enumerate(clients):
        register_traveler(c, f"traveler{i}@t.bi")

    barrier = threading.Barrier(len(clients))
    responses = []

    def book(c):
        barrier.wait(timeout=5)
        responses.append(c.post(f"/trip/{tid}/book", data={"seats": 1, "_csrf": csrf(c)}))

    threads = [threading.Thread(target=book, args=(c,)) for c in clients]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert all(not thread.is_alive() for thread in threads)
    assert sum("/ticket/" in response.headers["Location"] for response in responses) == 1
    with app.app_context():
        assert query("SELECT COALESCE(SUM(seats),0) AS seats FROM bookings", one=True)["seats"] == 1


def test_cancel_frees_seats(app):
    tid = make_trip(app, seats=2)
    c = app.test_client(); register_traveler(c)
    c.post(f"/trip/{tid}/book", data={"seats": 2, "_csrf": csrf(c)})
    with app.app_context():
        bid = query("SELECT id FROM bookings", one=True)["id"]
    c.post(f"/booking/{bid}/cancel", data={"_csrf": csrf(c)})
    r = c.post(f"/trip/{tid}/book", data={"seats": 2, "_csrf": csrf(c)}, follow_redirects=True)
    assert "BT-" in r.get_data(as_text=True)


def test_csrf_required(app):
    c = app.test_client()
    assert c.post("/login", data={"email": "a", "password": "b"}).status_code == 400


def test_anonymous_cannot_book_or_see_dashboards(app):
    tid = make_trip(app)
    c = app.test_client()
    r = c.post(f"/trip/{tid}/book", data={"seats": 1, "_csrf": token(c)})
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    for u in ("/agency/", "/gov/", "/admin/"):
        assert c.get(u).status_code == 302


def test_role_separation(app):
    c = app.test_client(); register_traveler(c)
    for u in ("/agency/", "/gov/", "/admin/"):
        assert c.get(u).status_code == 403


def test_agency_needs_admin_approval_then_can_create_trip(app):
    ag = app.test_client()
    ag.post("/register", data={"name": "Boss", "email": "boss@x.bi", "password": "Password1", "role": "agency",
                               "agency_name": "Fast Bus", "_csrf": token(ag, "/register")})
    assert ag.get("/agency/trips/new").status_code == 302      # pending: blocked
    adm = app.test_client(); login(adm, "admin@test.bi", "AdminPass123")
    assert adm.get("/admin/").status_code == 200
    with app.app_context():
        uid = query("SELECT id FROM users WHERE email='boss@x.bi'", one=True)["id"]
    adm.post(f"/admin/users/{uid}/status", data={"status": "active", "_csrf": csrf(adm)})
    assert ag.get("/agency/trips/new").status_code == 200
    ag.post("/agency/buses", data={"plate": "ab-123", "capacity": 40, "_csrf": csrf(ag)})
    with app.app_context():
        bus = query("SELECT id FROM buses", one=True)["id"]
    r = ag.post("/agency/trips/new", data={"bus_id": bus, "origin": 3, "dest": 1, "date": "2099-05-05", "time": "07:30",
                                           "price": 6000, "_csrf": csrf(ag)}, follow_redirects=True)
    assert r.status_code == 200
    with app.app_context():
        assert query("SELECT seats_total FROM trips", one=True)["seats_total"] == 40


def test_government_dashboard_and_admin_access(app):
    tid = make_trip(app)
    c = app.test_client(); register_traveler(c)
    c.post(f"/trip/{tid}/book", data={"seats": 1, "_csrf": csrf(c)})
    adm = app.test_client(); login(adm, "admin@test.bi", "AdminPass123")
    r = adm.get("/gov/?days=90")
    assert r.status_code == 200
    adm.post("/admin/", data={"name": "Gov", "email": "g@x.bi", "password": "Password1", "role": "government", "_csrf": csrf(adm)})
    g = app.test_client(); login(g, "g@x.bi", "Password1")
    assert g.get("/gov/").status_code == 200 and g.get("/admin/").status_code == 403


def test_traveler_cannot_read_other_ticket(app):
    tid = make_trip(app)
    a = app.test_client(); register_traveler(a, "a1@t.bi")
    a.post(f"/trip/{tid}/book", data={"seats": 1, "_csrf": csrf(a)})
    with app.app_context():
        code = query("SELECT code FROM bookings", one=True)["code"]
    b = app.test_client(); register_traveler(b, "b1@t.bi")
    assert b.get(f"/ticket/{code}").status_code == 403
    assert a.get(f"/ticket/{code}").status_code == 200


def test_open_redirect_blocked(app):
    c = app.test_client()
    r = c.post("/login?next=//evil.com", data={"email": "admin@test.bi", "password": "AdminPass123", "_csrf": token(c)})
    assert "evil.com" not in r.headers["Location"]


def test_boarding_validation(app):
    tid = make_trip(app)
    t = app.test_client(); register_traveler(t)
    t.post(f"/trip/{tid}/book", data={"seats": 1, "_csrf": csrf(t)})
    with app.app_context():
        code = query("SELECT code FROM bookings", one=True)["code"]
    a = app.test_client(); login(a, "a@t.bi", "Password1")
    a.post("/agency/board", data={"code": code, "_csrf": csrf(a)})
    with app.app_context():
        assert query("SELECT status FROM bookings", one=True)["status"] == "boarded"
        bid = query("SELECT id FROM bookings", one=True)["id"]
    t.post(f"/booking/{bid}/cancel", data={"_csrf": csrf(t)}, follow_redirects=True)
    with app.app_context():
        assert query("SELECT status FROM bookings", one=True)["status"] == "boarded"


def test_agency_driver_qr_ticket_and_boarding_flow(app):
    tid = make_trip(app)
    traveler = app.test_client()
    register_traveler(traveler, "qr-traveler@t.bi")
    response = traveler.post(
        f"/trip/{tid}/book",
        data={"seats": 1, "passenger": "QR Passenger", "_csrf": csrf(traveler)},
        follow_redirects=True,
    )
    assert response.status_code == 200 and "ticket-qr" in response.get_data(as_text=True)
    with app.app_context():
        booking = query("SELECT id,code,status FROM bookings WHERE trip_id=?", (tid,), one=True)
        agency_id = query("SELECT id FROM users WHERE email='a@t.bi'", one=True)["id"]

    qr = traveler.get(f"/ticket/{booking['code']}/qr")
    assert qr.status_code == 200
    assert qr.mimetype == "image/png" and qr.data.startswith(b"\x89PNG\r\n\x1a\n")
    assert qr.headers["Cache-Control"] == "private, no-store"
    other_traveler = app.test_client()
    register_traveler(other_traveler, "other-qr-traveler@t.bi")
    assert other_traveler.get(f"/ticket/{booking['code']}/qr").status_code == 403

    manager = app.test_client()
    login(manager, "a@t.bi", "Password1")
    created = manager.post("/agency/drivers", data={
        "name": "QR Driver", "email": "qr-driver@t.bi", "phone": "+257123456",
        "password": "DriverPass123", "_csrf": token(manager, "/agency/drivers"),
    }, follow_redirects=True)
    assert created.status_code == 200 and b"qr-driver@t.bi" in created.data
    with app.app_context():
        driver = query("SELECT id,role,agency_id FROM users WHERE email='qr-driver@t.bi'", one=True)
        assert driver["role"] == "driver" and driver["agency_id"] == agency_id
        other_agency = execute(
            "INSERT INTO users(name,email,password_hash,role,status,agency_name) VALUES(?,?,?,?,?,?)",
            ("Other Agency", "other-agency@t.bi", generate_password_hash("Password1"), "agency", "active", "Other"),
        )
        execute(
            "INSERT INTO users(name,email,password_hash,role,status,agency_name,agency_id) VALUES(?,?,?,?,?,?,?)",
            ("Other Driver", "other-driver@t.bi", generate_password_hash("Password1"), "driver", "active", "Other", other_agency),
        )

    driver_client = app.test_client()
    login(driver_client, "qr-driver@t.bi", "DriverPass123")
    assert driver_client.get("/driver/").status_code == 200
    assert driver_client.get("/agency/").status_code == 403
    assert driver_client.get(f"/ticket/{booking['code']}").status_code == 200
    other_driver = app.test_client()
    login(other_driver, "other-driver@t.bi", "Password1")
    assert other_driver.get(f"/ticket/{booking['code']}/qr").status_code == 403
    rejected = other_driver.post("/driver/board", data={
        "code": booking["code"], "_csrf": csrf(other_driver),
    }, follow_redirects=True)
    assert "Code de ticket inconnu pour votre agence." in rejected.get_data(as_text=True)
    with app.app_context():
        assert query("SELECT status FROM bookings WHERE id=?", (booking["id"],), one=True)["status"] == "confirmed"
    accepted = driver_client.post("/driver/board", data={
        "code": booking["code"], "_csrf": csrf(driver_client),
    }, follow_redirects=True)
    assert accepted.status_code == 200
    with app.app_context():
        assert query("SELECT status FROM bookings WHERE id=?", (booking["id"],), one=True)["status"] == "boarded"
    repeated = driver_client.post("/driver/board", data={
        "code": booking["code"], "_csrf": csrf(driver_client),
    }, follow_redirects=True)
    assert "Ce ticket a déjà été utilisé." in repeated.get_data(as_text=True)


def test_seed_testers_creates_twelve_idempotent_profiles(app):
    runner = app.test_cli_runner()
    first = runner.invoke(args=["seed-testers"], env={"TESTER_PASSWORD": "TesterPass123"})
    assert first.exit_code == 0, first.output
    second = runner.invoke(args=["seed-testers"], env={"TESTER_PASSWORD": "TesterPass123"})
    assert second.exit_code == 0, second.output
    with app.app_context():
        testers = query("SELECT id,email,role,agency_id FROM users WHERE email LIKE 'tester%@booktravel.test'")
        assert len(testers) == 12
        by_email = {row["email"]: row for row in testers}
        assert by_email["tester01@booktravel.test"]["role"] == "traveler"
        assert by_email["tester02@booktravel.test"]["role"] == "agency"
        assert by_email["tester03@booktravel.test"]["role"] == "agency"
        assert by_email["tester04@booktravel.test"]["role"] == "driver"
        assert by_email["tester04@booktravel.test"]["agency_id"] == by_email["tester03@booktravel.test"]["id"]
        assert by_email["tester05@booktravel.test"]["role"] == "admin"
        assert by_email["tester06@booktravel.test"]["role"] == "government"
        assert query("SELECT COUNT(*) AS n FROM trips WHERE agency_id IN (?,?)",
                     (by_email["tester02@booktravel.test"]["id"],
                      by_email["tester03@booktravel.test"]["id"]), one=True)["n"] == 2


def test_cities_api_reads_seeded_database(app):
    response = app.test_client().get("/api/cities")
    assert response.status_code == 200
    cities = response.get_json()
    assert len(cities) >= 3
    assert {"id", "name", "lat", "lng"} <= cities[0].keys()
    assert any(city["name"] == "Bujumbura" for city in cities)


def test_pwa_assets_are_served_with_root_service_worker_scope(app):
    c = app.test_client()
    manifest = c.get("/static/manifest.webmanifest")
    worker = c.get("/service-worker.js")
    scanner = c.get("/static/vendor/html5-qrcode.min.js")
    assert manifest.status_code == 200
    assert b'"display": "standalone"' in manifest.data
    assert worker.status_code == 200
    assert worker.headers["Service-Worker-Allowed"] == "/"
    assert b"booktravel-static-v8" in worker.data
    assert b"/static/vendor/html5-qrcode.min.js" in worker.data
    assert b"/static/img/hero.jpg" in worker.data
    assert scanner.status_code == 200 and len(scanner.data) > 100_000


def test_branding_uses_travel_logo_and_bus_hero(app):
    client = app.test_client()
    home = client.get("/")
    css = client.get("/static/css/app.css")

    assert home.status_code == 200
    assert b"img/mon_logo.png" in home.data
    assert b"Book <span>Travel</span>" in home.data
    assert css.status_code == 200
    assert b"url(../img/hero.jpg)" in css.data
    assert b"url(../img/route3.jpg)" not in css.data
    assert client.get("/static/img/mon_logo.png").status_code == 200
    assert client.get("/static/img/hero.jpg").status_code == 200


def test_mobile_navigation_is_role_specific(app):
    with app.app_context():
        users = {
            "traveler": execute(
                "INSERT INTO users(name,email,password_hash,role,status) VALUES(?,?,?,?,?)",
                ("Traveler", "mobile-traveler@test.bi", "x", "traveler", "active"),
            ),
            "agency": execute(
                "INSERT INTO users(name,email,password_hash,role,status,agency_name) VALUES(?,?,?,?,?,?)",
                ("Agency", "mobile-agency@test.bi", "x", "agency", "active", "Agency"),
            ),
            "government": execute(
                "INSERT INTO users(name,email,password_hash,role,status) VALUES(?,?,?,?,?)",
                ("Government", "mobile-gov@test.bi", "x", "government", "active"),
            ),
            "admin": query("SELECT id FROM users WHERE role='admin'", one=True)["id"],
        }
        users["driver"] = execute(
            "INSERT INTO users(name,email,password_hash,role,status,agency_name,agency_id) VALUES(?,?,?,?,?,?,?)",
            ("Driver", "mobile-driver@test.bi", "x", "driver", "active", "Agency", users["agency"]),
        )

    expected_links = {
        "traveler": ("/my/bookings", "/account/password"),
        "agency": ("/agency/", "/account/password"),
        "driver": ("/driver/", "/account/password"),
        "government": ("/gov/", "/account/password"),
        "admin": ("/gov/", "/admin/"),
    }
    for role, uid in users.items():
        c = app.test_client()
        with c.session_transaction() as session:
            session["uid"] = uid
        html = c.get("/").get_data(as_text=True)
        assert all(f'href="{link}"' in html for link in expected_links[role])


def test_database_path_can_be_configured(tmp_path, monkeypatch):
    db_path = tmp_path / "configured.sqlite"
    monkeypatch.setenv("BOOKTRAVEL_DATABASE", str(db_path))
    monkeypatch.setenv("ADMIN_EMAIL", "admin@configured.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminPass123")
    configured_app = create_app({"TESTING": True, "SECRET_KEY": "test-secret"})

    assert configured_app.config["DATABASE"] == str(db_path)
    assert db_path.exists()
    with configured_app.app_context():
        assert query("SELECT 1 FROM cities WHERE name='Bujumbura'", one=True)


def test_mysql_configuration_fails_clearly_when_required_values_are_missing(monkeypatch):
    monkeypatch.setenv("MYSQL_HOST", "mysql.example.test")
    monkeypatch.delenv("MYSQL_DATABASE", raising=False)
    monkeypatch.delenv("MYSQL_USER", raising=False)
    with pytest.raises(RuntimeError, match="MYSQL_DATABASE, MYSQL_USER"):
        create_app({"TESTING": True, "SECRET_KEY": "test-secret"})


def test_existing_sqlite_database_gets_idempotency_migration(tmp_path, monkeypatch):
    database = tmp_path / "legacy.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("""CREATE TABLE bookings(
            id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE,
            trip_id INTEGER NOT NULL, user_id INTEGER NOT NULL, passenger TEXT NOT NULL,
            seats INTEGER NOT NULL, total INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'confirmed',
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        )""")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@migration.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminPass123")
    migrated_app = create_app({
        "TESTING": True,
        "DATABASE": str(database),
        "SECRET_KEY": "test-secret",
        "DB_BACKEND": "sqlite",
    })
    with migrated_app.app_context():
        columns = {row["name"] for row in query("PRAGMA table_info(bookings)")}
        indexes = {row["name"] for row in query("PRAGMA index_list(bookings)")}
    assert "client_request_id" in columns
    assert "idx_bookings_user_request" in indexes


def test_existing_sqlite_user_roles_are_migrated_without_breaking_foreign_keys(tmp_path, monkeypatch):
    database = tmp_path / "legacy-users.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("""CREATE TABLE users(
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
            phone TEXT, password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('traveler','agency','government','admin')),
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','pending','disabled')),
            agency_name TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        )""")
        connection.execute(
            "INSERT INTO users(name,email,password_hash,role,status,agency_name) VALUES(?,?,?,?,?,?)",
            ("Legacy Agency", "legacy-agency@test.bi", "hash", "agency", "active", "Legacy"),
        )
        connection.execute("""CREATE TABLE buses(
            id INTEGER PRIMARY KEY AUTOINCREMENT, agency_id INTEGER NOT NULL REFERENCES users(id),
            plate TEXT NOT NULL UNIQUE, capacity INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1
        )""")
        connection.execute("INSERT INTO buses(agency_id,plate,capacity) VALUES(1,'LEGACY-1',20)")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@legacy-users.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminPass123")
    migrated_app = create_app({
        "TESTING": True, "DATABASE": str(database), "SECRET_KEY": "test-secret", "DB_BACKEND": "sqlite",
    })
    with migrated_app.app_context():
        agency_id = query("SELECT id FROM users WHERE email='legacy-agency@test.bi'", one=True)["id"]
        driver_id = execute(
            "INSERT INTO users(name,email,password_hash,role,status,agency_id) VALUES(?,?,?,?,?,?)",
            ("Migrated Driver", "driver@legacy-users.test", "hash", "driver", "active", agency_id),
        )
        assert query("SELECT agency_id FROM users WHERE id=?", (driver_id,), one=True)["agency_id"] == agency_id
        assert query("SELECT agency_id FROM buses WHERE plate='LEGACY-1'", one=True)["agency_id"] == agency_id
        assert query("PRAGMA foreign_key_check") == []


def test_change_password(app):
    c = app.test_client(); login(c, "admin@test.bi", "AdminPass123")
    r = c.post("/account/password", data={"current": "wrong", "new": "NewPass1234", "new2": "NewPass1234", "_csrf": csrf(c)})
    assert r.status_code == 400
    r = c.post("/account/password", data={"current": "AdminPass123", "new": "NewPass1234", "new2": "NewPass1234", "_csrf": csrf(c)})
    assert r.status_code == 302
    d = app.test_client()
    assert "BT-" not in login(d, "admin@test.bi", "AdminPass123").get_data(as_text=True)  # old password rejected
    assert d.get("/admin/").status_code == 302
    login(d, "admin@test.bi", "NewPass1234")
    assert d.get("/admin/").status_code == 200
