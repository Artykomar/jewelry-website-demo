import mimetypes
import os
import re
import secrets
import sqlite3
from pathlib import Path

import click
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import generate_password_hash

from admin import admin
from data.db import backup_db, check_db, close_db, get_db, init_db
from data.language import LANGUAGES, language_url, product_text, select_language, translate
from data.orders import order_fields
from data.products import AVAILABLE_PRODUCTS, BESPOKE_DESIGNS, CATEGORIES, product_photos


CURRENCIES = {"USD", "CNY", "EUR"}
MAX_CART_LINES = 40
mimetypes.add_type("image/webp", ".webp")


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        PRODUCTION=os.environ.get("JEWELRY_ENV") == "production",
        SECRET_KEY=os.environ.get("SECRET_KEY"),
        CURRENCY=os.environ.get("JEWELRY_CURRENCY", "USD").upper(),
        DATABASE=os.environ.get("JEWELRY_DATABASE"),
        PRIVACY_EMAIL=os.environ.get("JEWELRY_PRIVACY_EMAIL", "").strip(),
        SELLER_NAME=os.environ.get("JEWELRY_SELLER_NAME", "").strip(),
        SELLER_NAME_ZH=os.environ.get("JEWELRY_SELLER_NAME_ZH", "").strip(),
        SELLER_REGISTRATION=os.environ.get("JEWELRY_SELLER_REGISTRATION", "").strip(),
        SELLER_ADDRESS=os.environ.get("JEWELRY_SELLER_ADDRESS", "").strip(),
        SELLER_ADDRESS_ZH=os.environ.get("JEWELRY_SELLER_ADDRESS_ZH", "").strip(),
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("JEWELRY_HTTPS") == "1",
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    app.config.update(config or {})
    if app.config["PRODUCTION"]:
        if len(app.config["SECRET_KEY"] or "") < 32 or not app.config["SESSION_COOKIE_SECURE"]:
            raise RuntimeError("Production requires a strong SECRET_KEY and JEWELRY_HTTPS=1.")
        if not app.config["DATABASE"] or not Path(app.config["DATABASE"]).is_absolute():
            raise RuntimeError("Production requires an absolute JEWELRY_DATABASE path.")
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", app.config["PRIVACY_EMAIL"]):
            raise RuntimeError("Production requires a valid JEWELRY_PRIVACY_EMAIL.")
        for field in ("SELLER_NAME", "SELLER_NAME_ZH", "SELLER_REGISTRATION", "SELLER_ADDRESS", "SELLER_ADDRESS_ZH"):
            if not app.config[field]:
                raise RuntimeError(f"Production requires JEWELRY_{field}.")
    app.config["SECRET_KEY"] = app.config["SECRET_KEY"] or secrets.token_hex(32)
    app.config["DATABASE"] = app.config["DATABASE"] or Path(app.root_path) / "db" / "workshop.sqlite3"
    if app.config["CURRENCY"] not in CURRENCIES:
        raise ValueError("JEWELRY_CURRENCY must be USD, CNY or EUR.")
    app.teardown_appcontext(close_db)
    app.register_blueprint(admin)
    app.before_request(select_language)

    @app.after_request
    def localized_response(response):
        if response.mimetype == "text/html":
            response.vary.add("Cookie")
            response.cache_control.no_store = True
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
            )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(409)
    @app.errorhandler(413)
    def request_error(error):
        title = {
            400: "Request could not be completed",
            404: "Page not found",
            409: "This record has changed. Reopen it before saving.",
            413: "This form is too large to send.",
        }[error.code]
        retry_url = url_for(request.endpoint, **request.view_args) if error.code == 409 else None
        return render_template("request_error.html", error_title=title, retry_url=retry_url), error.code

    @app.before_request
    def check_csrf():
        if request.method == "POST":
            expected = session.get("csrf_token")
            supplied = request.form.get("csrf_token", "")
            if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
                abort(400)

    @app.context_processor
    def workshop_context():
        return {
            "workshop": get_db().execute("SELECT * FROM settings WHERE id = 1").fetchone(),
            "lang": g.language,
            "languages": LANGUAGES,
            "language_url": language_url,
            "t": translate,
            "product_text": product_text,
            "csrf_token": session.get("csrf_token"),
            "categories": CATEGORIES,
            "currency": app.config["CURRENCY"],
            "photos": product_photos(),
        }

    @app.before_request
    def prepare_form_token():
        if "csrf_token" not in session and request.method == "GET" and request.endpoint in {
            "index", "catalog", "product", "cart", "custom_order", "admin.login"
        }:
            session["csrf_token"] = secrets.token_urlsafe(32)

    @app.template_filter("money")
    def money(minor_units):
        units, fraction = divmod(minor_units, 100)
        amount = f"{units:,}"
        if fraction:
            amount = f"{amount}.{fraction:02d}"
        return f"{amount} {app.config['CURRENCY']}"

    @app.get("/")
    def index():
        products = get_db().execute(
            AVAILABLE_PRODUCTS + " ORDER BY image IS NULL OR image = '', id LIMIT 4"
        )
        return render_template("index.html", products=products.fetchall())

    @app.get("/catalog")
    def catalog():
        category = request.args.get("category", "")
        if category and category not in CATEGORIES:
            abort(404)
        products = get_db().execute(
            AVAILABLE_PRODUCTS + " AND (? = '' OR category = ?) ORDER BY name",
            (category, category),
        )
        return render_template("catalog.html", products=products.fetchall(), category=category)

    @app.get("/catalog/<slug>")
    def product(slug):
        item = get_db().execute(AVAILABLE_PRODUCTS + " AND slug = ?", (slug,)).fetchone()
        if item is None:
            abort(404)
        return render_template("product.html", item=item)

    def available_cart_products(quantities):
        placeholders = ", ".join("?" for _ in quantities)
        return get_db().execute(
            AVAILABLE_PRODUCTS + f" AND id IN ({placeholders}) ORDER BY id", tuple(quantities)
        )

    @app.get("/cart")
    def cart():
        quantities = session.get("cart", {})
        items = []
        current_quantities = {}
        if quantities:
            for item in available_cart_products(quantities):
                key = str(item["id"])
                quantity = min(quantities[key], item["stock"])
                current_quantities[key] = quantity
                items.append((item, quantity))
        adjusted = current_quantities != quantities
        if adjusted:
            session["cart"] = current_quantities
        total = sum(item["price_kopecks"] * quantity for item, quantity in items)
        return render_template("cart.html", items=items, total=total, adjusted=adjusted), {"Cache-Control": "no-store"}

    @app.post("/cart/<int:product_id>")
    def update_cart(product_id):
        quantities = session.get("cart", {})
        key = str(product_id)
        raw_quantity = request.form.get("quantity")
        if raw_quantity is None:
            quantity = quantities.get(key, 0) + 1
        elif len(raw_quantity) <= 4 and raw_quantity.isascii() and raw_quantity.isdecimal():
            quantity = int(raw_quantity)
        else:
            abort(400)

        if quantity and key not in quantities and len(quantities) >= MAX_CART_LINES:
            quantities = {
                str(item["id"]): quantities[str(item["id"])]
                for item in available_cart_products(quantities)
            }
        if quantity == 0:
            quantities.pop(key, None)
        else:
            item = get_db().execute(AVAILABLE_PRODUCTS + " AND id = ?", (key,)).fetchone()
            if item is None:
                quantities.pop(key, None)
                flash("This piece is no longer available.")
            elif key not in quantities and len(quantities) >= MAX_CART_LINES:
                flash("Your cart is full.")
            else:
                quantities[key] = min(quantity, item["stock"])
                if quantity > item["stock"]:
                    flash("Your cart has the maximum available quantity for this piece.")
        session["cart"] = quantities
        return redirect(url_for("cart"), code=303)

    @app.route("/custom-order", methods=["GET", "POST"])
    def custom_order():
        if request.method == "POST":
            submission_id = request.form.get("submission_id", "")
            if not re.fullmatch(r"[0-9a-f]{32}", submission_id):
                abort(400)
            values, error = order_fields(description_label="Enquiry details")
            if error:
                return render_template(
                    "custom_order.html", values=values, error=error, submission_id=submission_id
                ), 400
            db = get_db()
            changed = False
            with db:
                inserted = db.execute(
                    """INSERT INTO orders (customer, contact, description, submission_id)
                       VALUES (:customer, :contact, :description, :submission_id)
                       ON CONFLICT (submission_id) DO NOTHING""",
                    {**values, "submission_id": submission_id},
                ).rowcount
                if not inserted:
                    saved = db.execute(
                        "SELECT customer, contact, description FROM orders WHERE submission_id = ?",
                        (submission_id,),
                    ).fetchone()
                    changed = dict(saved) != values
            if changed:
                return render_template(
                    "custom_order.html", values=values, submission_id=secrets.token_hex(16),
                    error=translate("Your first enquiry was received. Submit this form to send a new enquiry with your edits."),
                ), 409
            return redirect(url_for("custom_order", sent=1), code=303)
        values = {}
        if design := BESPOKE_DESIGNS.get(request.args.get("design")):
            values["description"] = translate("I’d like to discuss a custom piece inspired by the {name}.").format(
                name=translate(design)
            )
        elif slug := request.args.get("item"):
            item = get_db().execute(
                AVAILABLE_PRODUCTS + " AND slug = ?", (slug,)
            ).fetchone()
            if item:
                values["description"] = translate("I’d like to know more about {name}.").format(
                    name=product_text(item, "name")
                )
        return render_template(
            "custom_order.html", values=values, sent=request.args.get("sent") == "1",
            submission_id=secrets.token_hex(16),
        )

    @app.cli.command("init-db")
    @click.option("--demo", is_flag=True, help="Add sample products.")
    def init_db_command(demo):
        init_db(demo)
        click.echo("Database ready.")

    @app.cli.command("check-db")
    def check_db_command():
        try:
            check_db()
        except (RuntimeError, sqlite3.Error) as error:
            raise click.ClickException(f"Database is not ready. Check the path and currency, and run init-db. {error}") from error
        click.echo("Database schema and currency verified.")

    @app.cli.command("backup-db")
    @click.argument("destination", type=click.Path(dir_okay=False, path_type=Path))
    @click.option("--replace", is_flag=True, help="Replace an existing SQLite backup.")
    def backup_db_command(destination, replace):
        try:
            backup_db(destination, replace)
        except (OSError, RuntimeError, sqlite3.Error) as error:
            raise click.ClickException(str(error)) from error
        click.echo("Verified database backup saved.")

    def validate_staff_credentials(username, password):
        username = username.strip()
        if not 1 <= len(username) <= 100 or not 12 <= len(password) <= 128:
            raise click.ClickException("Use a nonempty login and a password of 12–128 characters.")
        return username

    @app.cli.command("add-staff")
    @click.argument("username")
    @click.password_option()
    def add_staff(username, password):
        username = validate_staff_credentials(username, password)
        db = get_db()
        try:
            with db:
                db.execute(
                    "INSERT INTO staff (username, password_hash, production_password) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), app.config["PRODUCTION"]),
                )
        except sqlite3.IntegrityError as error:
            raise click.ClickException("This login already exists.") from error
        click.echo("Staff account created.")

    @app.cli.command("reset-staff-password")
    @click.argument("username")
    @click.password_option()
    def reset_staff_password(username, password):
        username = validate_staff_credentials(username, password)
        db = get_db()
        with db:
            changed = db.execute(
                "UPDATE staff SET password_hash = ?, session_token = NULL, production_password = ? WHERE username = ?",
                (generate_password_hash(password), app.config["PRODUCTION"], username),
            ).rowcount
        if not changed:
            raise click.ClickException("Staff account not found.")
        click.echo("Password updated and the staff session revoked.")

    return app


if __name__ == "__main__":
    create_app().run()
