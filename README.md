# Book Travel

Web application to book bus seats in advance — one platform, four role-based accesses:

| Access | What they do |
|---|---|
| **Voyageurs / Travelers** | Register, search trips (from, to, date, time), see the route on a map, book seats, get a digital ticket, cancel |
| **Agences / Agencies** | Register (approved by admin), add buses and drivers, publish trips, see passengers & sales, validate tickets |
| **Chauffeurs / Drivers** | Sign in to their agency's boarding desk and validate tickets by QR scan or code |
| **Gouvernement / Government** | Statistics: passengers, occupancy, revenue, demand by route / hour / day, demand map |
| **Admin** | Approve agencies, create government/admin accounts, enable/disable users, manage cities (map points), see all bookings |

Languages: **Français, English, Kirundi, Kiswahili, Español** (switch in the header).
Light / dark mode. Mobile-first responsive design.

## Run it (5 minutes)

Requires Python 3.9+.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# the first start creates the admin account. Choose your own credentials:
export ADMIN_EMAIL=you@example.com ADMIN_PASSWORD='a-strong-password'     # Windows: set ...
python run.py
```

For Windows, copy `.env.example` to `.env` and edit the values; `.env` is loaded at startup and excluded from Git.

Open http://127.0.0.1:5000

If you do not set `ADMIN_PASSWORD`, a random password is printed once in the console at first start.

**Try it with sample data** (demo agency, traveler, government account and 60 trips on Ngozi ↔ Bujumbura / Gitega → Bujumbura):

```bash
flask --app run seed-demo
# logins (password Demo12345): agency@demo.bi · traveler@demo.bi · gov@demo.bi
```
Do not use demo data in production.

**Create the 12 role-based tester profiles** (two agencies, one driver, admin, government, and seven travelers) and their sample trips:

```powershell
# Set TESTER_PASSWORD in the local .env first, then:
.\.venv\Scripts\python.exe -m flask --app run seed-testers
```

The command is idempotent. All tester logins are listed in its output and share the password stored in `.env`.

## Tests

```bash
pytest
```
Covers registration, booking, no-overbooking, cancellation, roles & permissions, CSRF, ticket privacy, QR tickets, driver boarding validation, and that every text exists in all 5 languages.

## Put it online

```bash
export SECRET_KEY='long-random-string' COOKIE_SECURE=1
gunicorn -w 2 -b 0.0.0.0:8000 run:app        # Windows: waitress-serve --port=8000 run:app
```
Put it behind HTTPS (Nginx/Caddy, or a host such as Render, Railway, PythonAnywhere).
By default, the app uses SQLite at `instance/booktravel.sqlite`. Keep `instance/secret_key` private. For a hosted MySQL database, create an empty database and a restricted application user, then set the connection variables before starting the app:

```powershell
$env:MYSQL_HOST = 'db.example.net'
$env:MYSQL_PORT = '3306'
$env:MYSQL_DATABASE = 'booktravel'
$env:MYSQL_USER = 'booktravel_app'
$env:MYSQL_PASSWORD = 'set-this-in-a-secret-manager'
$env:MYSQL_SSL_CA = 'C:\secrets\mysql-ca.pem' # recommended for remote MySQL
python run.py
```

When `MYSQL_HOST` is set, MySQL is the source of truth and the app creates its tables on startup; a connection/configuration error stops startup instead of silently falling back to SQLite. Without it, SQLite remains the local development database. Existing SQLite records are **not** copied automatically when switching to MySQL.

The installable PWA caches its static shell and keeps unsent reservation requests in browser IndexedDB. Once online, each request is submitted to the central database with an idempotency key and confirmed only after the server accepts it. IndexedDB is browser storage, not SQLite; private pages are not cached by the service worker. Offline use and installation require HTTPS (except localhost).

### Deploy on Railway

GitHub stores the source code; GitHub Pages cannot run this Flask application or its MySQL database. Connect the repository to Railway, add a MySQL service, and deploy the app service from the project root. The `Procfile` starts Gunicorn and binds to Railway's assigned port.

Set these variables on the app service. In Railway, reference the MySQL service's variables using its actual service name (shown here as `MySQL`):

```text
MYSQL_HOST=${{MySQL.MYSQLHOST}}
MYSQL_PORT=${{MySQL.MYSQLPORT}}
MYSQL_DATABASE=${{MySQL.MYSQLDATABASE}}
MYSQL_USER=${{MySQL.MYSQLUSER}}
MYSQL_PASSWORD=${{MySQL.MYSQLPASSWORD}}
SECRET_KEY=<generate-a-long-random-value>
COOKIE_SECURE=1
ADMIN_EMAIL=<your-admin-email>
ADMIN_PASSWORD=<a-unique-strong-password>
```

Never upload `.env`, the local `instance/` folder, or the virtual environment. They are excluded by `.gitignore`; configure production secrets in Railway's Variables panel.

## Project layout

```
run.py                     start the app
booktravel/
  __init__.py              app factory, security headers, language/session
  db.py                    SQLite/MySQL schemas, connection + transaction helpers
  main.py                  home, search, trip, booking, tickets
  auth.py                  register / login / logout
  agency.py  gov.py  admin.py
  i18n.py                  ALL texts in 5 languages  <- edit translations here
  seed.py                  default cities, admin, demo data
  templates/  static/      HTML, CSS, JS (map.js = Leaflet map), logo
tests/test_app.py
```

## How things work

- **Seats**: free seats = seats offered − confirmed/boarded bookings. Booking runs in a locked database transaction, so the last seat can never be sold twice. Cancelling (up to 1 h before departure) frees the seats. Offline requests remain pending until MySQL/SQLite accepts them.
- **Map**: Leaflet + OpenStreetMap, loaded from the internet in the visitor's browser. City coordinates are approximate — admins can add/fix cities under *Admin → Cities & map*.
- **Currency**: Burundian franc (FBu). Payment is "pay when you board" for now.
- **Tickets**: each private ticket displays a locally generated QR code containing its booking code. Drivers can validate only tickets belonging to their agency; camera scanning is progressive enhancement with manual code entry as fallback.
- **Branding**: the header and tickets use `booktravel/static/img/mon_logo.png`; the home-page bus banner uses `booktravel/static/img/hero.jpg`, configured in `booktravel/static/css/app.css`.
- The locally bundled `html5-qrcode` 2.3.8 camera decoder is distributed under Apache-2.0; see `booktravel/static/vendor/html5-qrcode.LICENSE.txt`.
- **Security**: hashed passwords, CSRF protection on every form, role checks on every page, safe redirects, security headers. Agencies need admin approval.

## Known limits / next steps

- Seats are counted, not numbered (no seat map yet).
- No online payment yet (Lumicash / Ecocash / card can be added in `main.py: book`).
- No SMS/e-mail notifications and no password reset by e-mail yet.
- SQLite is suitable for local development and small pilots; configure MySQL for the central multi-user deployment. Existing SQLite data needs a deliberate migration before switching.
- Kirundi and Kiswahili texts should be reviewed by a native speaker before launch (edit `booktravel/i18n.py`).
