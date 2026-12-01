import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

from accounts_server import COOKIE, create_app


class AccountsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "accounts.sqlite3"
        self.app = create_app(self.path)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self.payload = dict(name="Alumno", email="alumno@example.test", grade="",
                            accountType="student", password="Clave-de-prueba-123")

    def tearDown(self):
        self.temp.cleanup()

    def register(self, client=None):
        response = (client or self.client).post("/api/auth/register", json=self.payload)
        self.assertEqual(response.status_code, 201)
        self.assertNotIn("password", str(response.json))
        return response.json["account"]

    def login(self, client=None):
        response = (client or self.client).post("/api/auth/login", json=self.payload)
        self.assertEqual(response.status_code, 200)
        return response

    def test_account_survives_restart_and_another_device(self):
        account = self.register()
        restarted = create_app(self.path).test_client()
        response = self.login(restarted)
        self.assertEqual(response.json["account"]["id"], account["id"])
        with closing(sqlite3.connect(self.path)) as db:
            stored = db.execute("SELECT password_hash FROM accounts").fetchone()[0]
        self.assertTrue(stored.startswith("scrypt:"))
        self.assertNotIn(self.payload["password"], stored)

    def test_session_persists_but_logout_revokes_it(self):
        self.register()
        response = self.login()
        self.assertIn("HttpOnly", response.headers["Set-Cookie"])
        self.assertIn("SameSite=Lax", response.headers["Set-Cookie"])
        cookie = self.client.get_cookie(COOKIE, path="/api/auth").value
        restarted = create_app(self.path).test_client()
        restarted.set_cookie(COOKIE, cookie, path="/api/auth")
        self.assertEqual(restarted.get("/api/auth/me").status_code, 200)
        self.client.post("/api/auth/logout", json={})
        self.assertEqual(restarted.get("/api/auth/me").status_code, 401)

    def test_wrong_password_unknown_email_and_forged_session(self):
        self.register()
        for email in (self.payload["email"], "missing@example.test", "' OR 1=1 --"):
            self.assertEqual(self.client.post("/api/auth/login", json=dict(email=email, password="wrong")).status_code, 401)
        self.client.set_cookie(COOKIE, "forged", path="/api/auth")
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.client.patch("/api/auth/me", json=self.payload).status_code, 401)
        self.assertEqual(self.client.delete("/api/auth/me", json={}).status_code, 401)

    def test_expired_session(self):
        self.register()
        self.login()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE sessions SET expires_at=?", (int(time.time()) - 1,))
            db.commit()
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_duplicate_email_and_validation(self):
        self.register()
        self.assertEqual(self.client.post("/api/auth/register", json={**self.payload, "email":"ALUMNO@example.test"}).status_code, 409)
        for change in ({"name":[]}, {"password":"short"}, {"accountType":"admin"}, {"email":"invalid"}):
            self.assertEqual(self.client.post("/api/auth/register", json={**self.payload, **change}).status_code, 400)
        self.assertEqual(self.client.post("/api/auth/register", json=[]).status_code, 400)

    def test_profile_update_and_delete_invalidate_other_devices(self):
        self.register()
        self.login()
        other = self.app.test_client()
        self.login(other)
        self.assertEqual(self.client.patch("/api/auth/me", json=dict(name="Nuevo",email="nuevo@example.test",grade="5")).status_code, 200)
        self.assertEqual(other.get("/api/auth/me").json["account"]["email"], "nuevo@example.test")
        self.assertEqual(self.client.delete("/api/auth/me", json={}).status_code, 200)
        self.assertEqual(other.get("/api/auth/me").status_code, 401)

    def test_cross_origin_and_private_files_blocked(self):
        self.assertEqual(self.client.post("/api/auth/register", json=self.payload, headers={"Origin":"https://another-site.test"}).status_code, 403)
        self.assertEqual(self.client.post("/api/auth/register", data="password=x").status_code, 415)
        for url in ("/backend/.env", "/backend/data/accounts.sqlite3", "/.git/config", "/assets/../backend/.env"):
            self.assertEqual(self.client.get(url).status_code, 404)
        for url in ("/", "/app.js", "/css.css", "/assets/vox-mascota-transparente.png"):
            with self.client.get(url) as response:
                self.assertEqual(response.status_code, 200)

    def test_login_rate_limit(self):
        for _ in range(20):
            self.client.post("/api/auth/login", json=dict(email="x", password="wrong"))
        self.assertEqual(self.client.post("/api/auth/login", json=self.payload).status_code, 429)


if __name__ == "__main__":
    unittest.main()
