"""Database helpers for SQLite development and the optional MySQL production backend."""
import sqlite3
from flask import g, current_app

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE,
  phone TEXT,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('traveler','agency','driver','government','admin')),
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','pending','disabled')),
  agency_name TEXT,
  agency_id INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_users_agency ON users(agency_id);
CREATE TABLE IF NOT EXISTS cities(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  lat REAL NOT NULL,
  lng REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS buses(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agency_id INTEGER NOT NULL REFERENCES users(id),
  plate TEXT NOT NULL UNIQUE,
  capacity INTEGER NOT NULL CHECK(capacity BETWEEN 1 AND 100),
  active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS trips(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agency_id INTEGER NOT NULL REFERENCES users(id),
  bus_id INTEGER NOT NULL REFERENCES buses(id),
  origin_id INTEGER NOT NULL REFERENCES cities(id),
  dest_id INTEGER NOT NULL REFERENCES cities(id),
  depart_at TEXT NOT NULL,            -- 'YYYY-MM-DD HH:MM' local time (Africa/Bujumbura)
  price INTEGER NOT NULL CHECK(price >= 0),   -- BIF per seat
  seats_total INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','cancelled')),
  CHECK(origin_id <> dest_id)
);
CREATE INDEX IF NOT EXISTS idx_trips_search ON trips(origin_id, dest_id, depart_at);
CREATE TABLE IF NOT EXISTS bookings(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT NOT NULL UNIQUE,
  trip_id INTEGER NOT NULL REFERENCES trips(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  passenger TEXT NOT NULL,
  seats INTEGER NOT NULL CHECK(seats BETWEEN 1 AND 10),
  total INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'confirmed' CHECK(status IN ('confirmed','cancelled','boarded')),
  client_request_id TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_bookings_trip ON bookings(trip_id);
CREATE INDEX IF NOT EXISTS idx_bookings_user ON bookings(user_id);
"""

MYSQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(160) NOT NULL,
  email VARCHAR(254) NOT NULL UNIQUE,
  phone VARCHAR(50),
  password_hash VARCHAR(255) NOT NULL,
  role VARCHAR(20) NOT NULL,
  status VARCHAR(16) NOT NULL DEFAULT 'active',
  agency_name VARCHAR(180),
  agency_id INT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_users_agency (agency_id),
  FOREIGN KEY (agency_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS cities(
  id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(120) NOT NULL UNIQUE,
  lat DOUBLE NOT NULL,
  lng DOUBLE NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS buses(
  id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  agency_id INT NOT NULL,
  plate VARCHAR(40) NOT NULL UNIQUE,
  capacity INT NOT NULL,
  active TINYINT NOT NULL DEFAULT 1,
  FOREIGN KEY (agency_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS trips(
  id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  agency_id INT NOT NULL,
  bus_id INT NOT NULL,
  origin_id INT NOT NULL,
  dest_id INT NOT NULL,
  depart_at VARCHAR(16) NOT NULL,
  price INT NOT NULL,
  seats_total INT NOT NULL,
  status VARCHAR(16) NOT NULL DEFAULT 'open',
  INDEX idx_trips_search (origin_id, dest_id, depart_at),
  FOREIGN KEY (agency_id) REFERENCES users(id),
  FOREIGN KEY (bus_id) REFERENCES buses(id),
  FOREIGN KEY (origin_id) REFERENCES cities(id),
  FOREIGN KEY (dest_id) REFERENCES cities(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS bookings(
  id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  code VARCHAR(16) NOT NULL UNIQUE,
  trip_id INT NOT NULL,
  user_id INT NOT NULL,
  passenger VARCHAR(80) NOT NULL,
  seats INT NOT NULL,
  total INT NOT NULL,
  status VARCHAR(16) NOT NULL DEFAULT 'confirmed',
  client_request_id CHAR(36),
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_bookings_trip (trip_id),
  INDEX idx_bookings_user (user_id),
  UNIQUE INDEX idx_bookings_user_request (user_id, client_request_id),
  FOREIGN KEY (trip_id) REFERENCES trips(id),
  FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

# Seats still free on a trip (cancelled bookings free their seats).
SEATS_LEFT = ("(t.seats_total - COALESCE((SELECT SUM(b.seats) FROM bookings b "
              "WHERE b.trip_id = t.id AND b.status IN ('confirmed','boarded')),0))")


class _MySQLConnection:
    def __init__(self, connection):
        self.connection = connection
        self.in_transaction = False

    def execute(self, sql, args=()):
        command = sql.strip().upper()
        if command in ("BEGIN IMMEDIATE", "START TRANSACTION"):
            self.connection.begin()
            self.in_transaction = True
            return self.connection.cursor()
        if command == "COMMIT":
            self.connection.commit()
            self.in_transaction = False
            return self.connection.cursor()
        if command == "ROLLBACK":
            self.connection.rollback()
            self.in_transaction = False
            return self.connection.cursor()
        cursor = self.connection.cursor()
        cursor.execute(sql.replace("?", "%s"), args)
        return cursor

    def close(self):
        self.connection.close()


def get_db():
    if "db" not in g:
        if current_app.config["DB_BACKEND"] == "mysql":
            import pymysql

            g.db = _MySQLConnection(pymysql.connect(
                host=current_app.config["MYSQL_HOST"],
                port=current_app.config["MYSQL_PORT"],
                user=current_app.config["MYSQL_USER"],
                password=current_app.config["MYSQL_PASSWORD"],
                database=current_app.config["MYSQL_DATABASE"],
                charset="utf8mb4",
                cursorclass=pymysql.cursors.DictCursor,
                autocommit=True,
                connect_timeout=10,
                ssl={"ca": current_app.config["MYSQL_SSL_CA"], "check_hostname": True}
                if current_app.config["MYSQL_SSL_CA"] else None,
            ))
        else:
            g.db = sqlite3.connect(current_app.config["DATABASE"], isolation_level=None, timeout=10)
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
            g.db.execute("PRAGMA busy_timeout = 10000")
            g.db.execute("PRAGMA journal_mode = WAL")
    return g.db


def close_db(_=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    cur = get_db().execute(sql, args)
    lastrowid = cur.lastrowid
    cur.close()
    return lastrowid


def init_db():
    if current_app.config["DB_BACKEND"] == "mysql":
        db = get_db()
        for statement in MYSQL_SCHEMA.split(";"):
            if statement.strip():
                cursor = db.execute(statement)
                cursor.close()
        columns = db.execute("SHOW COLUMNS FROM users LIKE 'agency_id'").fetchone()
        if not columns:
            cursor = db.execute(
                "ALTER TABLE users ADD COLUMN agency_id INT NULL, "
                "ADD INDEX idx_users_agency (agency_id), "
                "ADD CONSTRAINT fk_users_agency FOREIGN KEY (agency_id) REFERENCES users(id)"
            )
            cursor.close()
        columns = db.execute("SHOW COLUMNS FROM bookings LIKE 'client_request_id'").fetchone()
        if not columns:
            cursor = db.execute("ALTER TABLE bookings ADD COLUMN client_request_id CHAR(36) NULL")
            cursor.close()
        indexes = db.execute("SHOW INDEX FROM bookings WHERE Key_name='idx_bookings_user_request'").fetchone()
        if not indexes:
            cursor = db.execute(
                "CREATE UNIQUE INDEX idx_bookings_user_request ON bookings(user_id, client_request_id)"
            )
            cursor.close()
        return

    db = get_db()
    _migrate_sqlite_users(db)
    db.executescript(SCHEMA)
    columns = {row["name"] for row in db.execute("PRAGMA table_info(bookings)").fetchall()}
    if "client_request_id" not in columns:
        db.execute("ALTER TABLE bookings ADD COLUMN client_request_id TEXT")
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_bookings_user_request ON bookings(user_id, client_request_id)"
    )


def _migrate_sqlite_users(db):
    table = db.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='users'"
    ).fetchone()
    if not table:
        return
    columns = {row["name"] for row in db.execute("PRAGMA table_info(users)").fetchall()}
    if "agency_id" in columns and "'driver'" in table["sql"]:
        return

    agency_id = "agency_id" if "agency_id" in columns else "NULL"
    db.execute("PRAGMA foreign_keys = OFF")
    try:
        db.execute("BEGIN")
        db.execute("""
            CREATE TABLE users_new(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name TEXT NOT NULL,
              email TEXT NOT NULL UNIQUE,
              phone TEXT,
              password_hash TEXT NOT NULL,
              role TEXT NOT NULL CHECK(role IN ('traveler','agency','driver','government','admin')),
              status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','pending','disabled')),
              agency_name TEXT,
              agency_id INTEGER REFERENCES users(id),
              created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            )
        """)
        db.execute(f"""
            INSERT INTO users_new(id,name,email,phone,password_hash,role,status,agency_name,agency_id,created_at)
            SELECT id,name,email,phone,password_hash,role,status,agency_name,{agency_id},created_at
            FROM users
        """)
        db.execute("DROP TABLE users")
        db.execute("ALTER TABLE users_new RENAME TO users")
        db.execute("COMMIT")
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        db.execute("PRAGMA foreign_keys = ON")


def begin_write(db):
    if current_app.config["DB_BACKEND"] == "mysql":
        db.execute("START TRANSACTION")
    else:
        db.execute("BEGIN IMMEDIATE")
