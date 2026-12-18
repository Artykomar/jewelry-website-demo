import re
import secrets
from datetime import date
from functools import wraps
from time import time

from flask import Blueprint, abort, current_app, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from data.db import get_db
from data.language import translate
from data.orders import STATUSES, order_fields
from data.products import CATEGORIES, product_photos


admin = Blueprint("admin", __name__, url_prefix="/admin")
SETTINGS_FIELDS = {
    "workshop_name": ("Studio name", 100),
    "logo": ("Logo", 255),
    "legal_name": ("Legal entity name", 200),
    "address": ("Address", 250),
    "phone": ("Phone", 50),
    "opening_hours": ("Opening hours", 200),
}


@admin.after_request
def prevent_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def signed_in_staff():
    staff_id = session.get("staff_id")
    token = session.get("staff_token")
    if staff_id and token and session.get("staff_expires", 0) > time():
        return get_db().execute(
            "SELECT id FROM staff WHERE id = ? AND session_token = ? AND (production_password = 1 OR NOT ?)",
            (staff_id, token, current_app.config["PRODUCTION"]),
        ).fetchone()
    return None


def staff_required(view):
    @wraps(view)
    def wrapped(**kwargs):
        if not signed_in_staff():
            return redirect(url_for("admin.login"))
        return view(**kwargs)

    return wrapped


@admin.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        staff = db.execute(
            "SELECT * FROM staff WHERE username = ? AND (production_password = 1 OR NOT ?)",
            (username, current_app.config["PRODUCTION"]),
        ).fetchone()
        if staff and len(password) <= 128 and check_password_hash(staff["password_hash"], password):
            staff_token = secrets.token_urlsafe(32)
            with db:
                updated = db.execute(
                    "UPDATE staff SET session_token = ? WHERE id = ? AND password_hash = ?",
                    (staff_token, staff["id"], staff["password_hash"]),
                ).rowcount
            if updated:
                session.clear()
                session.update(
                    staff_id=staff["id"], staff_token=staff_token,
                    staff_expires=int(time()) + 8 * 60 * 60, csrf_token=secrets.token_urlsafe(32),
                )
                return redirect(url_for("admin.orders"), code=303)
        return render_template("admin/login.html", error=translate("Invalid username or password.")), 401
    if signed_in_staff():
        return redirect(url_for("admin.orders"))
    return render_template("admin/login.html")


@admin.post("/logout")
@staff_required
def logout():
    db = get_db()
    with db:
        db.execute(
            "UPDATE staff SET session_token = NULL WHERE id = ? AND session_token = ?",
            (session["staff_id"], session["staff_token"]),
        )
    session.clear()
    return redirect(url_for("index"), code=303)


@admin.get("/")
@staff_required
def orders():
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        abort(404)
    page_size = 50
    db = get_db()
    total = db.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    last_page = max(1, (total + page_size - 1) // page_size)
    if not 1 <= page <= last_page:
        abort(404)
    entries = db.execute(
        """SELECT id, customer, source, status, due_date FROM orders ORDER BY
           CASE WHEN status = 'new' THEN 0 WHEN status IN ('completed', 'cancelled') THEN 2 ELSE 1 END,
           due_date IS NULL, due_date, id DESC LIMIT ? OFFSET ?""",
        (page_size, (page - 1) * page_size),
    ).fetchall()
    return render_template("admin/orders.html", entries=entries, statuses=STATUSES, page=page, last_page=last_page)


@admin.route("/orders/new", methods=["GET", "POST"])
@staff_required
def new_order():
    if request.method == "POST":
        values, error = order_fields()
        if error:
            return render_template("admin/new_order.html", values=values, error=error), 400
        db = get_db()
        with db:
            entry = db.execute(
                """INSERT INTO orders (customer, contact, description, source)
                   VALUES (:customer, :contact, :description, 'manual')""",
                values,
            )
        return redirect(url_for("admin.order", order_id=entry.lastrowid), code=303)
    return render_template("admin/new_order.html", values={})


def parse_money(value):
    if not re.fullmatch(r"[0-9]{1,9}([.,][0-9]{1,2})?", value):
        raise ValueError(translate("Enter an amount with up to two decimal places."))
    units, _, fraction = value.replace(",", ".").partition(".")
    return int(units) * 100 + int(fraction.ljust(2, "0"))


@admin.route("/orders/<int:order_id>", methods=["GET", "POST"])
@staff_required
def order(order_id):
    db = get_db()
    entry = db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if entry is None:
        abort(404)

    values = {
        "status": entry["status"],
        "due_date": entry["due_date"] or "",
        "price": "" if entry["price_kopecks"] is None else f"{entry['price_kopecks'] / 100:.2f}",
        "deposit": f"{entry['deposit_kopecks'] / 100:.2f}",
    }
    if request.method == "POST":
        if request.form.get("revision") != str(entry["revision"]):
            abort(409)
        values = {key: request.form.get(key, "").strip() for key in values}
        try:
            if values["status"] not in STATUSES:
                raise ValueError(translate("Select an order status."))
            due_date = None
            if values["due_date"]:
                try:
                    due_date = date.fromisoformat(values["due_date"]).isoformat()
                except ValueError as error:
                    raise ValueError(translate("Enter a valid date.")) from error
            price = parse_money(values["price"]) if values["price"] else None
            deposit = parse_money(values["deposit"]) if values["deposit"] else 0
            if deposit > (price or 0):
                raise ValueError(translate("The deposit cannot exceed the total."))
        except ValueError as error:
            return render_template(
                "admin/order.html", entry=entry, values=values, statuses=STATUSES, error=str(error)
            ), 400
        with db:
            updated = db.execute(
                """UPDATE orders SET status = ?, due_date = ?, price_kopecks = ?, deposit_kopecks = ?,
                   revision = revision + 1 WHERE id = ? AND revision = ?""",
                (values["status"], due_date, price, deposit, order_id, entry["revision"]),
            ).rowcount
        if not updated:
            abort(409)
        return redirect(url_for("admin.order", order_id=order_id, saved=1), code=303)
    return render_template(
        "admin/order.html", entry=entry, values=values, statuses=STATUSES, saved=request.args.get("saved") == "1"
    )


@admin.get("/products")
@staff_required
def products():
    entries = get_db().execute("SELECT * FROM products ORDER BY name, id").fetchall()
    return render_template("admin/products.html", entries=entries, saved=request.args.get("saved") == "1")


@admin.route("/products/new", methods=["GET", "POST"])
@admin.route("/products/<int:product_id>", methods=["GET", "POST"])
@staff_required
def product(product_id=None):
    db = get_db()
    entry = None
    if product_id is not None:
        entry = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        if entry is None:
            abort(404)

    photos = product_photos()
    keys = ("name", "description", "name_zh", "description_zh", "category", "price", "image", "visible", "stock")
    if request.method == "POST":
        if entry is not None and request.form.get("revision") != str(entry["revision"]):
            abort(409)
        values = {key: request.form.get(key, "") for key in keys}
        for key in ("name", "description", "name_zh", "description_zh", "price"):
            values[key] = values[key].strip()
        try:
            for key, label, limit in (
                ("name", "English name", 100), ("description", "English description", 2000),
                ("name_zh", "Traditional Chinese name", 100), ("description_zh", "Traditional Chinese description", 2000),
            ):
                if len(values[key]) > limit or (not key.endswith("_zh") and not values[key]):
                    raise ValueError(translate("Enter {field} (up to {limit} characters).").format(
                        field=translate(label), limit=limit
                    ))
            if values["category"] not in CATEGORIES:
                raise ValueError(translate("Select a category"))
            if values["image"] and values["image"] not in photos:
                raise ValueError(translate("Select an existing photo."))
            if values["visible"] not in ("0", "1"):
                raise ValueError(translate("Select a visibility option."))
            if not re.fullmatch(r"[0-9]{1,4}", values["stock"]):
                raise ValueError(translate("Enter a stock quantity from 0 to 9,999."))
            price = parse_money(values["price"])
        except ValueError as error:
            return render_template("admin/product.html", entry=entry, values=values, photos=photos, error=str(error)), 400

        fields = (
            values["name"], values["description"], values["name_zh"], values["description_zh"], values["category"], price,
            values["image"] or None, int(values["visible"]), int(values["stock"]),
        )
        with db:
            if entry is None:
                db.execute(
                    """INSERT INTO products (name, description, name_zh, description_zh, category, price_kopecks, image, visible, stock, slug)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (*fields, secrets.token_hex(16)),
                )
            else:
                updated = db.execute(
                    """UPDATE products SET name = ?, description = ?, name_zh = ?, description_zh = ?, category = ?, price_kopecks = ?,
                       image = ?, visible = ?, stock = ?, revision = revision + 1 WHERE id = ? AND revision = ?""",
                    (*fields, product_id, entry["revision"]),
                ).rowcount
        if entry is None:
            return redirect(url_for("admin.products", saved=1), code=303)
        if not updated:
            abort(409)
        return redirect(url_for("admin.product", product_id=product_id, saved=1), code=303)

    values = dict.fromkeys(keys, "")
    values["visible"] = "1"
    values["stock"] = 0
    if entry is not None:
        units, fraction = divmod(entry["price_kopecks"], 100)
        values.update(dict(entry), price=f"{units}.{fraction:02d}", visible=str(entry["visible"]))
    return render_template(
        "admin/product.html", entry=entry, values=values, photos=photos, saved=request.args.get("saved") == "1"
    )


@admin.route("/settings", methods=["GET", "POST"])
@staff_required
def settings():
    db = get_db()
    saved = db.execute("SELECT * FROM settings WHERE id = 1").fetchone()
    revision = saved["revision"]
    if request.method == "POST":
        if request.form.get("revision") != str(revision):
            abort(409)
        readonly = ("legal_name", "address") if current_app.config["PRODUCTION"] else ()
        values = {
            key: saved[key] if key in readonly else request.form.get(key, "").strip()
            for key in SETTINGS_FIELDS
        }
        error = None
        for key, (label, limit) in SETTINGS_FIELDS.items():
            if key not in readonly and len(values[key]) > limit:
                error = translate("{field} must be at most {limit} characters.").format(
                    field=translate(label), limit=limit
                )
                break
        if values["logo"] and values["logo"] not in product_photos():
            error = translate("Select an existing logo file.")
        if error:
            return render_template(
                "admin/settings.html", fields=SETTINGS_FIELDS, values=values, revision=revision, error=error
            ), 400
        with db:
            updated = db.execute(
                """UPDATE settings SET workshop_name = :workshop_name,
                   logo = :logo, legal_name = :legal_name, phone = :phone,
                   address = :address, opening_hours = :opening_hours, revision = revision + 1
                   WHERE id = 1 AND revision = :revision""",
                {**values, "revision": revision},
            ).rowcount
        if not updated:
            abort(409)
        return redirect(url_for("admin.settings", saved=1), code=303)

    return render_template(
        "admin/settings.html", fields=SETTINGS_FIELDS, values=saved, revision=revision,
        saved=request.args.get("saved") == "1"
    )
