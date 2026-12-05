from io import BytesIO
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from accounts_server import COOKIE, create_app
from study_hub import create_local_app
from werkzeug.test import Client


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
                self.assertEqual(response.status_code, 404)
        interface = Client(create_local_app(self.path))
        for url in ("/", "/app.js", "/css.css", "/practice.js", "/assets/vox-mascota-transparente.png"):
            with interface.get(url) as response:
                self.assertEqual(response.status_code, 200)
        self.assertEqual(interface.get("/backend/data/accounts.sqlite3").status_code, 404)

    def test_activity_counts_once_and_splits_at_local_midnight(self):
        self.register()
        self.login()
        # La medianoche local llega a las 05:00 UTC en Lima.
        midnight = 1_765_602_000_000
        offset = -300
        with patch("study_data.time.time", return_value=(midnight + 30_000) / 1000):
            intervals = [(midnight - 12_000, midnight + 8_000),
                         (midnight - 6_000, midnight + 16_000),
                         (midnight - 12_000, midnight + 8_000)]
            for start, end in intervals:
                response = self.client.post("/api/auth/activity", json=dict(start=start, end=end, offset=offset))
                self.assertEqual(response.status_code, 200)
        summary = self.client.get("/api/auth/activity").json
        self.assertEqual(summary["totalMs"], 28_000)
        self.assertEqual(sorted(summary["byDay"].values()), [12_000, 16_000])
        self.assertEqual(self.app.test_client().get("/api/auth/activity").status_code, 401)

    def test_practice_files_questions_and_correction_persist(self):
        self.register()
        self.login()
        base = "/api/auth/practice"
        upload = self.client.post(f"{base}/files", data=dict(
            subject="matematica", file=(BytesIO(b"Material de prueba"), "apuntes.txt")))
        self.assertEqual(upload.status_code, 201)
        attachment = f"{base}/files/{upload.json['id']}"
        with self.client.get(attachment) as download:
            self.assertEqual(download.data, b"Material de prueba")
            self.assertTrue(download.headers["Content-Disposition"].startswith("attachment;"))
        question = self.client.post(f"{base}/questions", json=dict(
            subject="matematica", prompt="Divide 3 entre 2.", answer="1,5", explanation="Uno y medio."))
        self.assertEqual(question.status_code, 201)
        result = self.client.post(f"{base}/review", json=dict(
            subject="matematica", answers={question.json["id"]: "1.50"}))
        self.assertEqual(result.json["correct"], 1)
        restarted = create_app(self.path).test_client()
        self.login(restarted)
        practice = restarted.get(f"{base}/matematica").json
        self.assertEqual(practice["files"][0]["name"], "apuntes.txt")
        self.assertEqual(practice["lastResult"], result.json)
        self.assertNotIn("answer", practice["questions"][0])
        stranger = self.app.test_client()
        stranger_payload = {**self.payload, "email":"otra@example.test", "accountType":"personal"}
        self.assertEqual(stranger.post("/api/auth/register", json=stranger_payload).status_code, 201)
        self.assertEqual(stranger.post("/api/auth/login", json=stranger_payload).status_code, 200)
        self.assertEqual(stranger.get(attachment).status_code, 404)
        self.assertEqual(stranger.get(f"{base}/matematica").json["files"], [])

    def test_teacher_cannot_access_student_activity_or_practice(self):
        self.payload["accountType"] = "teacher"
        self.register()
        self.login()
        self.assertEqual(self.client.get("/api/auth/activity").status_code, 403)
        self.assertEqual(self.client.get("/api/auth/practice/matematica").status_code, 403)

    def test_login_rate_limit(self):
        for _ in range(20):
            self.client.post("/api/auth/login", json=dict(email="x", password="wrong"))
        self.assertEqual(self.client.post("/api/auth/login", json=self.payload).status_code, 429)


if __name__ == "__main__":
    unittest.main()
