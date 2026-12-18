import re
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from app import MAX_CART_LINES, create_app
from data.db import get_db


class WorkshopTest(TestCase):
    def test_production_requires_https_secret_and_explicit_database_and_email(self):
        with TemporaryDirectory() as directory:
            config = {
                "PRODUCTION": True, "SECRET_KEY": "test-setting-" * 4,
                "SESSION_COOKIE_SECURE": True, "DATABASE": Path(directory) / "production.sqlite3",
                "PRIVACY_EMAIL": "privacy@example.test",
                "SELLER_NAME": "Example Studio", "SELLER_NAME_ZH": "示例工作室",
                "SELLER_REGISTRATION": "DEMO-123",
                "SELLER_ADDRESS": "Example Street", "SELLER_ADDRESS_ZH": "示例街",
            }
            for key, value in (
                ("SECRET_KEY", ""), ("SESSION_COOKIE_SECURE", False),
                ("DATABASE", "relative.sqlite3"), ("PRIVACY_EMAIL", ""),
                ("SELLER_NAME", ""), ("SELLER_NAME_ZH", ""), ("SELLER_REGISTRATION", ""),
                ("SELLER_ADDRESS", ""), ("SELLER_ADDRESS_ZH", ""),
            ):
                with self.subTest(key=key), self.assertRaises(RuntimeError):
                    create_app({**config, key: value})
            with self.assertRaises(RuntimeError):
                create_app({**config, "SECRET_KEY": "short"})
            app = create_app(config)
            cli = app.test_cli_runner()
            self.assertEqual(cli.invoke(args=["init-db"]).exit_code, 0)
            local = create_app({"TESTING": True, "PRODUCTION": False, "DATABASE": config["DATABASE"]})
            old_password = "local-test-password"
            self.assertEqual(local.test_cli_runner().invoke(
                args=["add-staff", "master", "--password", old_password]
            ).exit_code, 0)
            client = app.test_client()
            site = "https://example.test"
            form = client.get("/custom-order", base_url=site)
            self.assertIn(b"privacy@example.test", form.data)
            self.assertIn("Secure", form.headers["Set-Cookie"])
            self.assertIn("no-store", form.headers["Cache-Control"])
            self.assertIn("frame-ancestors 'none'", form.headers["Content-Security-Policy"])
            token = re.search(rb'name="csrf_token" value="([^"]+)"', form.data)[1].decode()
            fields = {"username": "master", "password": old_password, "csrf_token": token}
            self.assertEqual(client.post("/admin/login", base_url=site, data=fields).status_code, 401)
            password = "rotated-test-password"
            self.assertEqual(cli.invoke(
                args=["reset-staff-password", "master", "--password", password]
            ).exit_code, 0)
            self.assertEqual(client.post(
                "/admin/login", base_url=site, data={**fields, "password": password}
            ).status_code, 303)

    def test_cart_uses_current_stock_and_prices(self):
        with TemporaryDirectory() as directory:
            app = create_app({"TESTING": True, "DATABASE": Path(directory) / "test.sqlite3"})
            self.assertEqual(app.test_cli_runner().invoke(args=["init-db", "--demo"]).exit_code, 0)
            client = app.test_client()
            self.assertIn(b"Your cart is empty.", client.get("/cart").data)
            with app.app_context():
                db = get_db()
                item_id = db.execute("SELECT id FROM products WHERE slug = 'aurelune-contour-ring'").fetchone()["id"]
                with db:
                    db.execute("UPDATE products SET stock = 2 WHERE id = ?", (item_id,))
            path = f"/cart/{item_id}"
            self.assertEqual(client.post(path).status_code, 400)
            with client.session_transaction() as user_session:
                token = user_session["csrf_token"]

            def change(**fields):
                return client.post(path, data={"csrf_token": token, **fields}, follow_redirects=True)

            self.assertIn(b"165 USD", change().data)
            self.assertIn(b"330 USD", change().data)
            self.assertIn(b"330 USD", change(quantity="9999").data)
            self.assertEqual(change(quantity="-1").status_code, 400)
            self.assertIn(b"165 USD", change(quantity="1").data)
            self.assertIn(b"Your cart is empty.", change(quantity="0").data)
            change(quantity="2")
            with app.app_context():
                db = get_db()
                with db:
                    db.execute("UPDATE products SET stock = 1, price_kopecks = 7100 WHERE id = ?", (item_id,))
            updated = client.get("/cart")
            self.assertIn(b"71 USD", updated.data)
            self.assertNotIn(b"330 USD", updated.data)
            self.assertIn(b"reflect current availability", updated.data)
            chinese = client.get("/cart?lang=zh-Hant", follow_redirects=True)
            self.assertIn("流線戒指".encode(), chinese.data)
            self.assertIn(b"71 USD", chinese.data)
            with app.app_context():
                db = get_db()
                with db:
                    db.execute("UPDATE products SET stock = 0 WHERE id = ?", (item_id,))
            for route in ("/", "/catalog", "/catalog?category=jewelry"):
                self.assertNotIn(b"/catalog/aurelune-contour-ring", client.get(route).data)
            self.assertEqual(client.get("/catalog/aurelune-contour-ring").status_code, 404)
            self.assertIn("你的購物車暫無商品".encode(), change().data)

    def test_full_cart_can_replace_an_unavailable_piece(self):
        with TemporaryDirectory() as directory:
            app = create_app({"TESTING": True, "DATABASE": Path(directory) / "test.sqlite3"})
            self.assertEqual(app.test_cli_runner().invoke(args=["init-db"]).exit_code, 0)
            with app.app_context():
                db = get_db()
                with db:
                    db.executemany(
                        """INSERT INTO products (id, slug, name, category, description, price_kopecks, stock)
                           VALUES (?, ?, ?, 'jewelry', 'Sample piece', 100, 1)""",
                        [(item, f"piece-{item}", f"Piece {item}") for item in range(1, MAX_CART_LINES + 2)],
                    )
                    db.execute("UPDATE products SET stock = 0 WHERE id = 1")
            client = app.test_client()
            client.get("/catalog")
            with client.session_transaction() as session:
                session["cart"] = {str(item): 1 for item in range(1, MAX_CART_LINES + 1)}
                token = session["csrf_token"]
            response = client.post(f"/cart/{MAX_CART_LINES + 1}", data={"csrf_token": token}, follow_redirects=True)
            self.assertEqual(response.status_code, 200)
            self.assertIn(f'href="/catalog/piece-{MAX_CART_LINES + 1}"'.encode(), response.data)
            self.assertNotIn(b'href="/catalog/piece-1"', response.data)
            self.assertNotIn(b"Your cart is full.", response.data)

    def test_language_switch_keeps_product_and_enquiry_in_chinese(self):
        with TemporaryDirectory() as directory:
            app = create_app({"TESTING": True, "DATABASE": Path(directory) / "test.sqlite3"})
            self.assertEqual(app.test_cli_runner().invoke(args=["init-db", "--demo"]).exit_code, 0)
            client = app.test_client()
            english = client.get("/catalog/aurelune-contour-ring")
            self.assertIn(b'<html lang="en">', english.data)
            self.assertIn(b"<h1>Contour ring</h1>", english.data)
            selected = client.get("/catalog?category=jewelry&lang=zh-Hant")
            self.assertEqual(selected.location, "/catalog?category=jewelry")
            self.assertIn("SameSite=Lax", selected.headers["Set-Cookie"])
            self.assertIn("HttpOnly", selected.headers["Set-Cookie"])
            chinese = client.get("/catalog/aurelune-contour-ring")
            self.assertIn(b'<html lang="zh-Hant">', chinese.data)
            self.assertIn("<h1>流線戒指</h1>".encode(), chinese.data)
            self.assertIn(b"165 USD", chinese.data)
            self.assertIn("Cookie", chinese.headers["Vary"])
            form = client.get("/custom-order?item=aurelune-contour-ring")
            self.assertIn("我想了解「流線戒指」的詳情。".encode(), form.data)
            self.assertIn("我們需要這些資料".encode(), form.data)
            submission_id = re.search(rb'name="submission_id" value="([0-9a-f]+)"', form.data)[1].decode()
            with client.session_transaction() as user_session:
                token = user_session["csrf_token"]
            fields = {
                "csrf_token": token, "submission_id": submission_id, "customer": "Test",
                "contact": "test@example.test", "description": "查詢" * 1000,
            }
            sent = client.post("/custom-order", data=fields, follow_redirects=True)
            self.assertIn("已收到你的查詢".encode(), sent.data)
            self.assertEqual(client.post("/custom-order", data=fields).status_code, 303)
            edited = {**fields, "contact": "updated@example.test"}
            conflict = client.post("/custom-order", data=edited)
            self.assertEqual(conflict.status_code, 409)
            self.assertIn(b"updated@example.test", conflict.data)
            self.assertIn("第一次提交的查詢".encode(), conflict.data)
            with app.app_context():
                saved = get_db().execute("SELECT contact FROM orders").fetchall()
                self.assertEqual([row[0] for row in saved], [fields["contact"]])
            edited["submission_id"] = re.search(
                rb'name="submission_id" value="([0-9a-f]+)"', conflict.data
            )[1].decode()
            self.assertNotEqual(edited["submission_id"], submission_id)
            self.assertEqual(client.post("/custom-order", data=edited).status_code, 303)
            large = client.post("/custom-order", data={**fields, "description": "查詢" * 4000})
            self.assertEqual(large.status_code, 413)
            self.assertIn("表格內容太長".encode(), large.data)
            back = client.get("/custom-order?item=aurelune-contour-ring&lang=en", follow_redirects=True)
            self.assertIn(b'<html lang="en">', back.data)
            self.assertIn(b"Contour ring.", back.data)

    def test_bespoke_gallery_enquiries_work_without_catalogue_stock(self):
        with TemporaryDirectory() as directory:
            app = create_app({"TESTING": True, "DATABASE": Path(directory) / "test.sqlite3"})
            self.assertEqual(app.test_cli_runner().invoke(args=["init-db"]).exit_code, 0)
            client = app.test_client()
            home = client.get("/")
            self.assertIn(b'id="bespoke-gallery"', home.data)
            self.assertNotIn(b'id="home-catalogue"', home.data)
            images = re.findall(rb'src="(/static/bespoke/[^"]+)"', home.data)
            self.assertEqual(len(set(images)), 10)
            for image in images:
                with closing(client.get(image.decode())) as photo:
                    self.assertEqual(photo.mimetype, "image/webp")
                    self.assertEqual(photo.status_code, 200)
            self.assertIn(b"/custom-order?design=contour-ring", home.data)
            form = client.get("/custom-order?design=contour-ring&lang=zh-Hant", follow_redirects=True)
            self.assertIn("我想以「流線戒指」為靈感，商討訂製一件作品。".encode(), form.data)
            self.assertIn(b"required></textarea>", client.get("/custom-order?design=unknown-design").data)

    def test_currency_matches_database_and_legacy_prices_cannot_be_relabeled(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "prices.sqlite3"
            app = create_app({"TESTING": True, "DATABASE": path, "CURRENCY": "CNY"})
            self.assertEqual(app.test_cli_runner().invoke(args=["init-db", "--demo"]).exit_code, 0)
            self.assertIn(b"165 CNY", app.test_client().get("/catalog/aurelune-contour-ring").data)

            euros = create_app({"TESTING": True, "DATABASE": path, "CURRENCY": "EUR"})
            result = euros.test_cli_runner().invoke(args=["init-db", "--demo"])
            self.assertNotEqual(result.exit_code, 0)
            self.assertIn("Database currency is CNY, configured currency is EUR", result.output)
            with self.assertRaisesRegex(RuntimeError, "Database currency is CNY"):
                euros.test_client().get("/catalog/aurelune-contour-ring")

            with app.app_context():
                db = get_db()
                with db:
                    db.execute("DROP TABLE pricing_currency")
            result = app.test_cli_runner().invoke(args=["init-db"])
            self.assertNotEqual(result.exit_code, 0)
            self.assertIn("legacy prices in RUB", result.output)

    def test_catalog_and_order_workflow(self):
        with TemporaryDirectory() as directory:
            app = create_app({"TESTING": True, "DATABASE": Path(directory) / "test.sqlite3"})
            runner = app.test_cli_runner()
            self.assertEqual(runner.invoke(args=["init-db", "--demo"]).exit_code, 0)
            credentials = {"username": "master", "password": "a-local-test-password"}
            self.assertEqual(runner.invoke(args=["add-staff", "master", "--password", credentials["password"]]).exit_code, 0)
            with app.test_client() as client:
                catalog = client.get("/catalog?category=watches")
                self.assertIn(b"/catalog/aurelune-meridian-watch", catalog.data)
                self.assertNotIn(b"/catalog/aurelune-contour-ring", catalog.data)
                detail = client.get("/catalog/aurelune-contour-ring")
                self.assertEqual(detail.status_code, 200)
                self.assertIn(b"/static/img/aurelune-contour-ring.webp", detail.data)
                self.assertEqual(client.get("/catalog/missing").status_code, 404)
                with app.app_context():
                    db = get_db()
                    with db:
                        db.execute("UPDATE products SET image = 'ring.webp' WHERE slug = 'aurelune-contour-ring'")
                self.assertIn(b"product-media photo-preset", client.get("/catalog/aurelune-contour-ring").data)
                self.assertNotIn(b"/static/img/ring.webp", client.get("/catalog").data)
                with app.app_context():
                    db = get_db()
                    with db:
                        db.execute("UPDATE products SET image = ? WHERE slug = ?", (
                            "aurelune-contour-ring.webp", "aurelune-contour-ring"
                        ))

                self.assertTrue(client.get("/admin/").location.endswith("/admin/login"))
                self.assertEqual(client.post("/custom-order").status_code, 400)
                form = client.get("/custom-order?item=aurelune-contour-ring")
                self.assertEqual(form.status_code, 200)
                submission_id = re.search(rb'name="submission_id" value="([0-9a-f]+)"', form.data)[1].decode()

                def submit(path, **fields):
                    with client.session_transaction() as session:
                        token = session["csrf_token"]
                    return client.post(path, data={"csrf_token": token, **fields})

                request_fields = {
                    "customer": "Demo Client",
                    "contact": "demo@example.test",
                    "description": "A custom silver ring",
                }
                self.assertEqual(submit("/custom-order", submission_id=submission_id, customer=" ").status_code, 400)
                self.assertEqual(submit("/custom-order", submission_id=submission_id, **request_fields).status_code, 303)
                self.assertEqual(submit("/admin/login", username="master", password="wrong").status_code, 401)
                self.assertEqual(submit("/admin/login", **credentials).status_code, 303)
                journal = client.get("/admin/")
                self.assertIn(b"Demo Client", journal.data)
                self.assertEqual(journal.headers["Cache-Control"], "no-store")
                self.assertIn(b"demo@example.test", client.get("/admin/orders/1").data)

                update = {"status": "in_progress", "price": "1250,50", "due_date": "2027-01-01", "revision": "0"}
                self.assertEqual(submit("/admin/orders/1", **update, deposit="2000").status_code, 400)
                self.assertEqual(submit("/admin/orders/1", **update, deposit="250").status_code, 303)
                self.assertEqual(submit("/admin/orders/1", **update, deposit="251").status_code, 409)
                self.assertEqual(submit("/admin/orders/new", **request_fields).status_code, 303)
                self.assertEqual(submit("/admin/logout").status_code, 303)
                self.assertEqual(client.get("/admin/orders/1").status_code, 302)

            self.assertEqual(runner.invoke(args=["init-db", "--demo"]).exit_code, 0)
            with app.app_context():
                db = get_db()
                orders = db.execute("SELECT * FROM orders ORDER BY id").fetchall()
                self.assertEqual(len(orders), 2)
                self.assertEqual((orders[0]["source"], orders[0]["status"]), ("website", "in_progress"))
                self.assertEqual((orders[0]["price_kopecks"], orders[0]["deposit_kopecks"]), (125050, 25000))
                self.assertEqual(orders[1]["source"], "manual")
                products = db.execute("SELECT slug, image, name_zh, description_zh FROM products").fetchall()
                self.assertEqual(len(products), 24)
                for product in products:
                    self.assertTrue(product["slug"].startswith("aurelune-"))
                    self.assertTrue(product["name_zh"] and product["description_zh"])
                    self.assertTrue((Path(app.static_folder) / "img" / product["image"]).is_file())

    def test_check_db_rejects_a_missing_or_incomplete_database(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.sqlite3"
            app = create_app({"TESTING": True, "DATABASE": path, "CURRENCY": "USD"})
            cli = app.test_cli_runner()
            self.assertNotEqual(cli.invoke(args=["check-db"]).exit_code, 0)
            self.assertFalse(path.exists())
            self.assertEqual(cli.invoke(args=["init-db"]).exit_code, 0)
            self.assertEqual(cli.invoke(args=["check-db"]).exit_code, 0)

            wrong_currency = create_app({"DATABASE": path, "CURRENCY": "EUR"})
            self.assertIn("Database currency is USD", wrong_currency.test_cli_runner().invoke(args=["check-db"]).output)
            with app.app_context():
                db = get_db()
                db.execute("DROP INDEX orders_submission_id")
            self.assertIn("run init-db", cli.invoke(args=["check-db"]).output)
            self.assertEqual(cli.invoke(args=["init-db"]).exit_code, 0)
            self.assertEqual(cli.invoke(args=["check-db"]).exit_code, 0)
            with app.app_context():
                get_db().execute("ALTER TABLE settings DROP COLUMN revision")
            self.assertIn("run init-db", cli.invoke(args=["check-db"]).output)
            self.assertEqual(cli.invoke(args=["init-db"]).exit_code, 0)
            self.assertEqual(cli.invoke(args=["check-db"]).exit_code, 0)

            with app.app_context():
                get_db().execute("ALTER TABLE settings DROP COLUMN address")
            self.assertIn("no such column: address", cli.invoke(args=["check-db"]).output)

    def test_backup_refuses_overwrite_by_default_and_removes_staff_access(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "live.sqlite3"
            backup = Path(directory) / "copy.sqlite3"
            app = create_app({"TESTING": True, "DATABASE": source})
            cli = app.test_cli_runner()
            self.assertEqual(cli.invoke(args=["init-db", "--demo"]).exit_code, 0)
            with app.app_context():
                db = get_db()
                product_count = db.execute("SELECT COUNT(*) FROM products").fetchone()[0]
                with db:
                    db.execute(
                        "INSERT INTO staff (username, password_hash, session_token, production_password) VALUES (?, ?, ?, 1)",
                        ("master", "fixture-password-hash", "fixture-session-token"),
                    )
            self.assertNotEqual(cli.invoke(args=["backup-db", str(source)]).exit_code, 0)
            unrelated = Path(directory) / "notes.txt"
            unrelated.write_bytes(b"notes")
            for flags in ([], ["--replace"]):
                self.assertNotEqual(cli.invoke(args=["backup-db", *flags, str(unrelated)]).exit_code, 0)
                self.assertEqual(unrelated.read_bytes(), b"notes")
            self.assertEqual(cli.invoke(args=["backup-db", str(backup)]).exit_code, 0)
            self.assertNotEqual(cli.invoke(args=["backup-db", str(backup)]).exit_code, 0)
            self.assertEqual(cli.invoke(args=["backup-db", "--replace", str(backup)]).exit_code, 0)
            with closing(sqlite3.connect(backup)) as copy:
                self.assertEqual(copy.execute("PRAGMA integrity_check").fetchone(), ("ok",))
                self.assertEqual(copy.execute("SELECT COUNT(*) FROM products").fetchone()[0], product_count)
                self.assertEqual(copy.execute(
                    "SELECT username, password_hash, session_token, production_password FROM staff"
                ).fetchone(), ("master", "", None, 0))
            self.assertNotIn(b"fixture-password-hash", backup.read_bytes())
            self.assertNotIn(b"fixture-session-token", backup.read_bytes())
            with app.app_context():
                self.assertEqual(tuple(get_db().execute(
                    "SELECT password_hash, session_token, production_password FROM staff"
                ).fetchone()), ("fixture-password-hash", "fixture-session-token", 1))
            restored = create_app({"TESTING": True, "DATABASE": backup})
            self.assertEqual(restored.test_client().get("/catalog/aurelune-contour-ring").status_code, 200)
