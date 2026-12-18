import re
from base64 import b64decode
from contextlib import closing
from pathlib import Path
from sqlite3 import connect
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from app import create_app
from data.db import get_db


class AdminCatalogTest(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = create_app({"TESTING": True, "DATABASE": Path(directory.name) / "test.sqlite3"})
        runner = self.app.test_cli_runner()
        self.assertEqual(runner.invoke(args=["init-db", "--demo"]).exit_code, 0)
        self.credentials = {"username": "master", "password": "a-local-test-password"}
        self.assertEqual(
            runner.invoke(args=["add-staff", "master", "--password", self.credentials["password"]]).exit_code, 0
        )
        self.client = self.app.test_client()

    def post(self, path, **fields):
        if re.fullmatch(r"/admin/products/\d+", path) and "revision" not in fields and fields:
            page = self.client.get(path)
            fields["revision"] = re.search(rb'name="revision" value="(\d+)"', page.data)[1].decode()
        with self.client.session_transaction() as session:
            token = session["csrf_token"]
        return self.client.post(path, data={"csrf_token": token, **fields})

    def login(self):
        self.client.get("/admin/login")
        self.assertEqual(self.post("/admin/login", **self.credentials).status_code, 303)

    def test_staff_session_expires_and_password_reset_revokes_access(self):
        self.login()
        self.assertEqual(self.client.get("/admin/").status_code, 200)
        with self.client.session_transaction() as session:
            expires = session["staff_expires"]
        with patch("admin.time", return_value=expires):
            self.assertEqual(self.client.get("/admin/").location, "/admin/login")
        password = "different-test-password"
        cli = self.app.test_cli_runner()
        self.assertEqual(cli.invoke(args=["reset-staff-password", "master", "--password", password]).exit_code, 0)
        self.assertEqual(self.client.get("/admin/").location, "/admin/login")
        self.assertEqual(self.post("/admin/login", **self.credentials).status_code, 401)
        self.assertEqual(self.post("/admin/login", username="master", password=password).status_code, 303)

    def test_catalog_and_settings_require_staff_and_csrf(self):
        self.client.get("/admin/login")
        for path in ("/admin/products", "/admin/products/new", "/admin/products/1", "/admin/settings"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).location, "/admin/login")
                if path != "/admin/products":
                    self.assertEqual(self.post(path).location, "/admin/login")
        self.login()
        for path in ("/admin/products/new", "/admin/products/1", "/admin/settings"):
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path).status_code, 400)
        self.assertEqual(self.client.get("/admin/products/999").status_code, 404)

    def test_product_validation_edit_and_visibility(self):
        static_folder = TemporaryDirectory()
        self.addCleanup(static_folder.cleanup)
        self.app.static_folder = static_folder.name
        photos = Path(static_folder.name) / "img"
        photos.mkdir()
        pixel = b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/"
            "x8AAwMCAO+jD1sAAAAASUVORK5CYII="
        )
        for name in ("ring.png", "watch.png"):
            (photos / name).write_bytes(pixel)

        self.login()
        self.assertIn(b"/admin/products", self.client.get("/admin/").data)
        create_path = "/admin/products/new"
        with patch("data.products.Path.iterdir", autospec=True, side_effect=Path.iterdir) as scan:
            self.assertIn(b"ring.png", self.client.get(create_path).data)
            self.assertEqual(scan.call_count, 1)
        fields = {
            "name": "Demo pendant", "description": "Demo silver pendant", "description_zh": "銀墜" * 1000,
            "category": "jewelry",
            "price": "700,25", "image": "ring.png", "visible": "1", "stock": "1",
        }
        for key, invalid in (
            ("name", " "), ("description", ""), ("category", "other"), ("price", "1.234"),
            ("image", "../img/ring.png"), ("image", r"..\img\ring.png"), ("image", "missing.png"),
            ("visible", "2"), ("stock", "-1"), ("stock", "1.5"),
        ):
            with self.subTest(key=key, invalid=invalid):
                response = self.post(create_path, **{**fields, key: invalid})
                self.assertEqual(response.status_code, 400)
                self.assertIn(b'role="alert"', response.data)
        self.assertNotIn(b"Demo pendant", self.client.get("/admin/products").data)
        result = self.post(create_path, **fields)
        self.assertEqual(result.status_code, 303)
        self.assertEqual(result.location, "/admin/products?saved=1")
        listing = self.client.get(result.location)
        self.assertIn(b"Product saved.", listing.data)
        self.assertIn(b"Demo pendant", listing.data)
        with self.app.app_context():
            row = get_db().execute("SELECT * FROM products WHERE name = ?", (fields["name"],)).fetchone()
            self.assertEqual(row["price_kopecks"], 70025)
            edit_path = f"/admin/products/{row['id']}"
            public_path = f"/catalog/{row['slug']}"
        self.assertIn(edit_path.encode(), listing.data)
        original = self.client.get(public_path)
        self.assertIn(b"/static/img/ring.png", original.data)
        self.assertIn(b"700.25 USD", original.data)

        updated = {
            **fields, "name": "Demo watch", "description": "Updated description",
            "category": "watches", "price": "1234.50", "image": "watch.png",
        }
        result = self.post(edit_path, **updated)
        self.assertEqual(result.status_code, 303)
        self.assertEqual(result.location, f"{edit_path}?saved=1")
        conflict = self.post(edit_path, **fields, revision="0")
        self.assertEqual(conflict.status_code, 409)
        self.assertIn(edit_path.encode(), conflict.data)
        detail = self.client.get(public_path)
        for expected in ("Demo watch", "Updated description", "1,234.50 USD", "/static/img/watch.png"):
            self.assertIn(expected.encode(), detail.data)
        self.assertIn(public_path.encode(), self.client.get("/catalog?category=watches").data)
        self.assertNotIn(public_path.encode(), self.client.get("/catalog?category=jewelry").data)

        self.assertEqual(self.post(edit_path, **{**updated, "visible": "0"}).status_code, 303)
        self.assertEqual(self.client.get(public_path).status_code, 404)
        for path in ("/", "/catalog", "/catalog?category=watches"):
            self.assertNotIn(public_path.encode(), self.client.get(path).data)
        listing = self.client.get("/admin/products").data
        self.assertIn(b"Demo watch", listing)
        self.assertIn(b"Hidden", listing)
        self.assertEqual(self.post(edit_path, **updated).status_code, 303)
        self.assertEqual(self.client.get(public_path).status_code, 200)
        self.assertEqual(self.post(edit_path, **{**updated, "stock": "0"}).status_code, 303)
        self.assertEqual(self.client.get(public_path).status_code, 404)
        self.assertNotIn(public_path.encode(), self.client.get("/catalog").data)

    def test_order_journal_paginates_in_status_and_due_date_order(self):
        self.login()
        journal = "/admin/"
        self.assertIn(b"There are no orders yet.", self.client.get(journal).data)
        self.assertEqual(self.client.get(journal + "?page=2").status_code, 404)
        with self.app.app_context():
            db = get_db()
            with db:
                db.executemany(
                    "INSERT INTO orders (id, customer, contact, description) VALUES (?, 'Demo', '', '')",
                    [(number,) for number in range(1, 51)],
                )
            self.assertNotIn(b'rel="next"', self.client.get(journal).data)
            with db:
                db.executemany(
                    """INSERT INTO orders (customer, contact, description, status, due_date)
                       VALUES ('Demo', '', '', ?, ?)""",
                    (
                        ("new", "2027-02-01"), ("new", "2027-01-01"), ("ready", "2027-01-01"),
                        ("completed", "2026-01-01"), ("cancelled", None),
                    ),
                )

        first = self.client.get(journal).data
        second = self.client.get(journal + "?page=2").data
        expected = [52, 51, *range(50, 0, -1), 53, 54, 55]
        for page, ids in ((first, expected[:50]), (second, expected[50:])):
            self.assertEqual([int(number) for number in re.findall(rb'href="/admin/orders/(\d+)"', page)], ids)
        self.assertIn(b'rel="next" href="/admin/?page=2"', first)
        self.assertNotIn(b'rel="prev"', first)
        self.assertIn(b'rel="prev" href="/admin/?page=1"', second)
        self.assertNotIn(b'rel="next"', second)
        chinese = self.client.get(journal + "?page=2&lang=zh-Hant", follow_redirects=True)
        self.assertIn("第 2 頁，共 2 頁".encode(), chinese.data)
        for invalid_page in ("0", "-1", "3", "wrong", "9" * 20):
            with self.subTest(page=invalid_page):
                self.assertEqual(self.client.get(journal + "?page=" + invalid_page).status_code, 404)

    def test_settings_update_storefront_and_allow_clearing(self):
        static_folder = TemporaryDirectory()
        self.addCleanup(static_folder.cleanup)
        self.app.static_folder = static_folder.name
        photos = Path(static_folder.name) / "img"
        photos.mkdir()
        (photos / "logo.webp").touch()

        self.login()
        self.assertIn(b"/admin/settings", self.client.get("/admin/").data)
        fields = {
            "workshop_name": "Demo Workshop", "legal_name": "Example Trading Limited", "logo": "logo.webp",
            "address": "Unit A\nDemo Street 1", "phone": "+852 0000 0000", "opening_hours": "10:00–18:00",
        }
        path = "/admin/settings"
        first_tab = self.client.get(path)
        second_tab = self.client.get(path)
        revision = re.search(rb'name="revision" value="(\d+)"', first_tab.data)[1].decode()
        stale_revision = re.search(rb'name="revision" value="(\d+)"', second_tab.data)[1].decode()
        self.assertEqual(stale_revision, revision)
        self.assertEqual(self.post(path, **fields).status_code, 409)
        fields["revision"] = revision
        invalid = self.post(path, **{**fields, "workshop_name": "x" * 101})
        self.assertEqual(invalid.status_code, 400)
        self.assertIn(b'role="alert"', invalid.data)
        self.assertIn(f'name="revision" value="{revision}"'.encode(), invalid.data)
        self.assertNotIn(b"Demo Workshop", self.client.get("/").data)
        self.assertEqual(self.post(path, **{**fields, "logo": "../logo.webp"}).status_code, 400)

        result = self.post(path, **fields)
        self.assertEqual(result.status_code, 303)
        saved_page = self.client.get(result.location)
        self.assertIn(b'role="status"', saved_page.data)
        new_revision = re.search(rb'name="revision" value="(\d+)"', saved_page.data)[1].decode()
        self.assertNotEqual(new_revision, revision)
        stale = self.post(path, **{**fields, "legal_name": "Stale Entity", "revision": stale_revision})
        self.assertEqual(stale.status_code, 409)
        self.assertIn(b'href="/admin/settings"', stale.data)
        fields.pop("revision")
        public_page = self.app.test_client().get("/catalog").get_data(as_text=True)
        header, _, footer = public_page.partition("<footer")
        self.assertIn('class="brand" href="/"><img src="/static/img/logo.webp" alt="Demo Workshop">', header)
        self.assertIn(b"/static/img/logo.webp", self.app.test_client().get("/custom-order").data)
        for key in ("legal_name", "address"):
            self.assertIn(fields[key], footer)
        for value in ("/catalog", "/custom-order", "/admin/", fields["phone"], fields["opening_hours"]):
            self.assertNotIn(value, footer)
        self.assertIn("cookie-info", footer)

        self.assertEqual(self.post(path, **dict.fromkeys(fields, ""), revision=new_revision).status_code, 303)
        public_page = self.client.get("/").get_data(as_text=True)
        self.assertIn('class="brand" href="/">Jewellery studio</a>', public_page)
        for value in fields.values():
            self.assertNotIn(value, public_page)
        with self.app.app_context():
            rows = get_db().execute("SELECT * FROM settings").fetchall()
            self.assertEqual([dict(row) for row in rows], [{"id": 1, "revision": 2, **dict.fromkeys(fields, "")}])

    def test_init_db_keeps_existing_store_settings(self):
        path = self.app.config["DATABASE"].with_name("previous.sqlite3")
        with closing(connect(path)) as db:
            db.executescript("""
                CREATE TABLE settings (id INTEGER PRIMARY KEY, workshop_name TEXT NOT NULL,
                    phone TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '',
                    opening_hours TEXT NOT NULL DEFAULT '');
                INSERT INTO settings (id, workshop_name, address) VALUES (1, 'Existing studio', 'Existing address');
            """)
        self.app.config["DATABASE"] = path
        runner = self.app.test_cli_runner()
        self.assertEqual(runner.invoke(args=["init-db"]).exit_code, 0)
        self.assertEqual(runner.invoke(args=["init-db"]).exit_code, 0)
        with self.app.app_context():
            row = get_db().execute("SELECT * FROM settings").fetchone()
            self.assertEqual(row["workshop_name"], "Existing studio")
            self.assertEqual(row["address"], "Existing address")
            self.assertEqual((row["legal_name"], row["logo"]), ("", ""))
            self.assertEqual(row["revision"], 0)

    def test_production_settings_keep_preview_details(self):
        with self.app.app_context():
            db = get_db()
            with db:
                db.execute("UPDATE settings SET legal_name = 'Preview Studio', address = 'Preview Address'")
        production = create_app({
            "TESTING": True, "PRODUCTION": True, "DATABASE": self.app.config["DATABASE"],
            "SESSION_COOKIE_SECURE": True, "SECRET_KEY": "test-setting-" * 4,
            "PRIVACY_EMAIL": "privacy@example.test",
            "SELLER_NAME": "Example Studio", "SELLER_NAME_ZH": "示例工作室",
            "SELLER_REGISTRATION": "DEMO-123",
            "SELLER_ADDRESS": "Example Street", "SELLER_ADDRESS_ZH": "示例街",
        })
        self.assertEqual(production.test_cli_runner().invoke(args=[
            "reset-staff-password", self.credentials["username"], "--password", self.credentials["password"],
        ]).exit_code, 0)
        client = production.test_client()
        site = "https://example.test"
        login = client.get("/admin/login", base_url=site)
        token = re.search(rb'name="csrf_token" value="([^"]+)"', login.data)[1].decode()
        self.assertEqual(client.post("/admin/login", base_url=site, data={
            **self.credentials, "csrf_token": token,
        }).status_code, 303)
        path = "/admin/settings"
        page = client.get(path, base_url=site)
        token = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)[1].decode()
        revision = re.search(rb'name="revision" value="(\d+)"', page.data)[1].decode()
        self.assertEqual(client.post(path, base_url=site, data={
            "csrf_token": token, "revision": revision, "workshop_name": "Updated Studio",
            "legal_name": "Ignored name",
        }).status_code, 303)
        preview = self.client.get("/").data
        for expected in (b"Updated Studio", b"Preview Studio", b"Preview Address"):
            self.assertIn(expected, preview)
        self.assertNotIn(b"DEMO-123", preview)
        for locale, address in (("en", "Example Street"), ("zh-Hant", "示例街")):
            page = client.get(f"/?lang={locale}", base_url=site, follow_redirects=True)
            for expected in ("Example Studio", "示例工作室", "DEMO-123", address):
                self.assertIn(expected.encode(), page.data)
            self.assertNotIn(b"Preview Address", page.data)
