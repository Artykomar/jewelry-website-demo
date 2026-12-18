import sqlite3
from contextlib import closing
from os import W_OK, access, link
from pathlib import Path
from tempfile import TemporaryDirectory

import click
from flask import current_app, g


def get_db(validate_currency=True):
    if "db" not in g:
        path = current_app.config["DATABASE"]
        if validate_currency and current_app.config["PRODUCTION"]:
            db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=rw", uri=True)
        else:
            db = sqlite3.connect(path)
        db.row_factory = sqlite3.Row
        try:
            if validate_currency:
                if not has_table(db, "pricing_currency"):
                    raise RuntimeError("Run flask init-db with a database for the configured currency.")
                check_currency(db)
        except (RuntimeError, sqlite3.Error):
            db.close()
            raise
        g.db = db
    return g.db


def has_table(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is not None


def check_currency(db):
    row = db.execute("SELECT code FROM pricing_currency WHERE id = 1").fetchone()
    currency = current_app.config["CURRENCY"]
    if row is None or row["code"] != currency:
        stored = row["code"] if row else "unset"
        raise RuntimeError(f"Database currency is {stored}, configured currency is {currency}.")


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def check_db():
    path = Path(current_app.config["DATABASE"]).resolve()
    if not path.is_file() or not access(path, W_OK) or not access(path.parent, W_OK):
        raise RuntimeError("The database and its directory must be writable.")
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
        db.row_factory = sqlite3.Row
        check_currency(db)
        db.execute("""SELECT id, slug, name, name_zh, category, description, description_zh,
                      price_kopecks, image, visible, stock, revision FROM products LIMIT 0""")
        db.execute("""SELECT id, customer, contact, description, source, status, due_date, created_at,
                      price_kopecks, deposit_kopecks, revision, submission_id FROM orders LIMIT 0""")
        db.execute("SELECT id, username, password_hash, session_token, production_password FROM staff LIMIT 0")
        if not db.execute("""SELECT workshop_name, legal_name, logo, phone, address, opening_hours, revision
                             FROM settings WHERE id = 1""").fetchone():
            raise RuntimeError("The database has no store settings.")
        db.execute(
            """EXPLAIN INSERT INTO orders (customer, contact, description, submission_id)
               VALUES ('', '', '', NULL) ON CONFLICT (submission_id) DO NOTHING"""
        )


def backup_db(destination, replace=False):
    source = Path(current_app.config["DATABASE"]).resolve()
    destination = Path(destination)
    if destination.is_symlink():
        raise click.ClickException("Choose a backup path that is not a symbolic link.")
    destination = destination.resolve()
    protected = {source, *(source.with_name(source.name + suffix) for suffix in ("-journal", "-wal", "-shm"))}
    if not source.is_file() or destination in protected:
        raise click.ClickException("Choose an existing database and a separate backup path.")
    if destination.exists() and not replace:
        raise click.ClickException("The backup path already exists. Choose a new path.")
    with TemporaryDirectory(dir=destination.parent) as directory:
        candidate = Path(directory) / "backup.sqlite3"
        candidate.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
            original.row_factory = sqlite3.Row
            check_currency(original)
            with closing(sqlite3.connect(candidate)) as copy:
                original.backup(copy)
                copy.execute("PRAGMA journal_mode=DELETE")
                columns = {column[1] for column in copy.execute("PRAGMA table_info(staff)")}
                if columns:
                    cleared = ["password_hash = ''"]
                    if "session_token" in columns:
                        cleared.append("session_token = NULL")
                    if "production_password" in columns:
                        cleared.append("production_password = 0")
                    with copy:
                        copy.execute("UPDATE staff SET " + ", ".join(cleared))
                    # Remove credential values from old database pages before publishing the copy.
                    copy.execute("VACUUM")
                if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise click.ClickException("The backup failed its SQLite integrity check.")
        if replace and destination.exists():
            if any(destination.with_name(destination.name + suffix).exists() for suffix in ("-journal", "-wal", "-shm")):
                raise click.ClickException("The backup destination has SQLite journal files.")
            with destination.open("rb") as existing:
                if existing.read(16) != b"SQLite format 3\0":
                    raise click.ClickException("Only an existing SQLite backup may be replaced.")
            candidate.replace(destination)
        else:
            link(candidate, destination)


def init_db(demo=False):
    Path(current_app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    db = get_db(validate_currency=False)
    if not has_table(db, "pricing_currency") and has_table(db, "products"):
        legacy_prices = db.execute(
            """SELECT 1 FROM products
               UNION ALL SELECT 1 FROM orders WHERE price_kopecks IS NOT NULL
               LIMIT 1"""
        ).fetchone()
        if legacy_prices:
            raise click.ClickException(
                "This database has legacy prices in RUB. Use a new JEWELRY_DATABASE or migrate the amounts explicitly."
            )
    with current_app.open_resource("db/schema.sql", "r", encoding="utf-8") as schema:
        db.executescript(schema.read())
    with db:
        db.execute("INSERT OR IGNORE INTO pricing_currency (id, code) VALUES (1, ?)", (current_app.config["CURRENCY"],))
        try:
            check_currency(db)
        except RuntimeError as error:
            raise click.ClickException(str(error)) from error
        columns = {column["name"] for column in db.execute("PRAGMA table_info(products)")}
        for column in ("name_zh", "description_zh"):
            if column not in columns:
                db.execute(f"ALTER TABLE products ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        if "stock" not in columns:
            db.execute("ALTER TABLE products ADD COLUMN stock INTEGER NOT NULL DEFAULT 0 CHECK (stock BETWEEN 0 AND 9999)")
        settings_columns = {column["name"] for column in db.execute("PRAGMA table_info(settings)")}
        for column in ("legal_name", "logo"):
            if column not in settings_columns:
                db.execute(f"ALTER TABLE settings ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        for table, column, definition in (
            ("products", "revision", "INTEGER NOT NULL DEFAULT 0"),
            ("orders", "revision", "INTEGER NOT NULL DEFAULT 0"),
            ("orders", "submission_id", "TEXT"),
            ("settings", "revision", "INTEGER NOT NULL DEFAULT 0"),
            ("staff", "session_token", "TEXT"),
            ("staff", "production_password", "INTEGER NOT NULL DEFAULT 0 CHECK (production_password IN (0, 1))"),
        ):
            if column not in {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS orders_submission_id ON orders(submission_id)")
    if demo:
        with current_app.open_resource("db/demo.sql", "r", encoding="utf-8") as seed:
            db.executescript(seed.read())
