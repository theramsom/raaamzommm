from io import BytesIO
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from uuid import uuid4

from accounts_server import COOKIE, create_app
from study_hub import create_hosted_app, create_local_app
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

    def test_tasks_sync_across_sessions_and_preserve_deletions(self):
        account = self.register()
        other_browser = create_app(self.path).test_client()
        stranger = self.app.test_client()
        self.assertEqual(stranger.get("/api/auth/tasks").status_code, 401)
        self.login()
        self.login(other_browser)
        base = "/api/auth/tasks"
        task = dict(id="1710000000000", name="Repasar fracciones", subject="Matemáticas",
                    date="", completed=False)
        data = dict(accountId=account["id"], tasks=[task])
        self.assertEqual(self.client.post(base, json=data).json["tasks"], [task])
        self.assertEqual(other_browser.get(base).json["tasks"], [task])

        url = f"{base}/{task['id']}"
        completed = other_browser.patch(url, json=dict(accountId=account["id"], completed=True))
        self.assertTrue(completed.json["tasks"][0]["completed"])
        self.assertTrue(self.client.post(base, json=data).json["tasks"][0]["completed"])

        self.payload["email"] = "otra-cuenta@example.test"
        other_account = self.register(stranger)
        self.login(stranger)
        self.assertEqual(stranger.post(base, json=data).status_code, 409)
        self.assertEqual(stranger.delete(url, json=dict(accountId=other_account["id"])).json["tasks"], [])
        self.assertTrue(self.client.get(base).json["tasks"][0]["completed"])
        self.assertEqual(other_browser.delete(url, json=dict(accountId=account["id"])).json["tasks"], [])
        self.assertEqual(self.client.post(base, json=data).json["tasks"], [])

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
        for url in ("/", "/app.js", "/css.css", "/assets/VCCI%20AI.svg"):
            with self.client.get(url) as response:
                self.assertEqual(response.status_code, 404)
        interface = Client(create_local_app(self.path))
        for url in ("/", "/app.js", "/css.css", "/practice.js", "/classroom.js", "/study-ai.js",
                    "/assets/VCCI%20AI.svg"):
            with interface.get(url) as response:
                self.assertEqual(response.status_code, 200)
        self.assertEqual(interface.get("/backend/data/accounts.sqlite3").status_code, 404)

    def test_class_assignment_is_visible_only_to_members_and_its_teacher(self):
        teacher = self.app.test_client()
        for client, payload in (
            (teacher, {**self.payload, "name": "Profesor", "email": "profesor@example.test", "accountType": "teacher"}),
            (self.client, self.payload),
        ):
            self.assertEqual(client.post("/api/auth/register", json=payload).status_code, 201)
            self.assertEqual(client.post("/api/auth/login", json=payload).status_code, 200)
        base = "/api/auth/classes"
        classroom = teacher.post(base, json=dict(name="Ciencia", code="CIENCIA", section="B"))
        self.assertEqual(classroom.status_code, 201)
        classroom_id = classroom.json["id"]
        assignment = teacher.post(f"{base}/{classroom_id}/assignments", json={
            "title": "El átomo", "questions": [{"prompt": "¿Cuánto es 1 + 2?", "answer": "3"}]
        })
        self.assertEqual(assignment.status_code, 201)
        submit = f"{base}/assignments/{assignment.json['id']}/submit"
        self.assertEqual(self.client.get(f"{base}/assignments").json["assignments"], [])
        self.assertEqual(self.client.post(submit, json={"answers": ["3"]}).status_code, 404)
        self.assertEqual(self.client.post(f"{base}/join", json={"code": "ciencia"}).status_code, 200)
        self.assertEqual(self.client.post(f"{base}/join", json={"code": "ciencia"}).status_code, 200)
        student_assignment, = self.client.get(f"{base}/assignments").json["assignments"]
        self.assertEqual(student_assignment["classroomId"], classroom_id)
        self.assertEqual(student_assignment["questions"], ["¿Cuánto es 1 + 2?"])
        self.assertIsNone(student_assignment["corrections"])
        self.assertTrue(self.client.post(submit, json={"answers": ["3,0"]}).json["corrections"][0]["correct"])
        self.assertTrue(self.client.post(submit, json={"answers": ["4"]}).json["corrections"][0]["correct"])
        self.assertEqual(teacher.get(base).json["classes"][0]["students"], ["Alumno"])
        report, = teacher.get(f"{base}/assignments").json["assignments"]
        self.assertEqual(report["questions"][0]["correct"], 1)
        self.assertEqual(len(report["submissions"]), 1)
        self.assertEqual(self.client.delete(f"{base}/{classroom_id}", json={}).status_code, 200)
        self.assertEqual(self.client.get(f"{base}/assignments").json["assignments"], [])
        self.assertEqual(teacher.get(base).json["classes"][0]["studentCount"], 0)

    def test_class_chat_is_scoped_to_members_and_persists(self):
        teacher = self.app.test_client()
        guest = self.app.test_client()
        for client, payload in (
            (teacher, {**self.payload, "name": "Profesor", "email": "docente@example.test", "accountType": "teacher"}),
            (self.client, self.payload),
            (guest, {**self.payload, "email": "visitante@example.test", "accountType": "personal"}),
        ):
            self.assertEqual(client.post("/api/auth/register", json=payload).status_code, 201)
            self.assertEqual(client.post("/api/auth/login", json=payload).status_code, 200)
        base = "/api/auth/classes"
        first = teacher.post(base, json=dict(name="Matemáticas", code="MAT1")).json
        second = teacher.post(base, json=dict(name="Ciencia", code="CIEN")).json
        room = f"{base}/{first['id']}/messages"
        other_room = f"{base}/{second['id']}/messages"
        message = dict(message="  Repasen el ejercicio 1.  ", requestId=str(uuid4()))
        self.assertEqual(self.app.test_client().get(room).status_code, 401)
        self.assertEqual(self.client.get(room).status_code, 404)
        self.assertEqual(self.client.post(room, json=message).status_code, 404)
        self.assertEqual(guest.post(room, json=message).status_code, 404)

        sent = teacher.post(room, json=message)
        self.assertEqual(sent.status_code, 201)
        self.assertEqual(teacher.post(room, json=message).json, sent.json)
        self.assertEqual(self.client.post(f"{base}/join", json={"code": "MAT1"}).status_code, 200)
        self.assertEqual(self.client.get(other_room).status_code, 404)
        self.assertEqual(teacher.get(other_room).json["messages"], [])
        history, = self.client.get(room).json["messages"]
        self.assertEqual((history["author"], history["role"], history["mine"], history["message"]),
                         ("Profesor", "teacher", False, "Repasen el ejercicio 1."))
        self.assertEqual(self.client.post(room, json=dict(message="  ", requestId=str(uuid4()))).status_code, 400)
        self.assertEqual(self.client.post(room, json=dict(message="x" * 1001, requestId=str(uuid4()))).status_code, 400)

        for number in range(50):
            self.assertEqual(self.client.post(room, json=dict(
                message=f"Respuesta {number}", requestId=str(uuid4()))).status_code, 201)
        restarted = create_app(self.path).test_client()
        restarted.set_cookie(COOKIE, teacher.get_cookie(COOKIE, path="/api/auth").value, path="/api/auth")
        latest = restarted.get(room).json
        self.assertTrue(latest["hasMore"])
        self.assertEqual(len(latest["messages"]), 50)
        self.assertEqual(latest["messages"][0]["message"], "Respuesta 0")
        self.assertEqual(latest["messages"][-1]["message"], "Respuesta 49")
        older = restarted.get(room, query_string={"before": latest["messages"][0]["id"]}).json
        self.assertFalse(older["hasMore"])
        self.assertEqual([item["id"] for item in older["messages"]], [sent.json["id"]])
        newer = restarted.get(room, query_string={"after": sent.json["id"]}).json
        self.assertEqual(newer, {**latest, "hasMore": False})

        self.assertEqual(self.client.delete(f"{base}/{first['id']}", json={}).status_code, 200)
        self.assertEqual(self.client.get(room).status_code, 404)
        self.assertEqual(teacher.delete(f"{base}/{first['id']}", json={}).status_code, 200)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM classroom_messages").fetchone()[0], 0)

    def test_ai_chat_and_authenticated_teacher_review_with_two_files(self):
        self.register()
        self.login()
        teacher = self.app.test_client()
        payload = {**self.payload, "email": "docente@example.test", "accountType": "teacher"}
        self.assertEqual(teacher.post("/api/auth/register", json=payload).status_code, 201)
        self.assertEqual(teacher.post("/api/auth/login", json=payload).status_code, 200)
        chat = "/api/auth/ai/chat"
        review = "/api/auth/ai/review"
        self.assertEqual(self.app.test_client().post(chat, json={}).status_code, 401)
        self.assertEqual(self.client.post(review, data={"mode": "evaluar"},
                                         content_type="multipart/form-data").status_code, 403)
        answer = ([{"text": "Respuesta de prueba", "citations": []}], False)
        with patch("study_ai.setting", side_effect=lambda name, default="": "key-for-test" if name.endswith("KEY") else default):
            with patch("study_ai.generate_response", return_value=answer) as provider:
                response = self.client.post(chat, json={"mode": "investigar", "message": "¿Qué es un átomo?"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json["parts"], answer[0])
                self.assertTrue(provider.call_args.args[-1])
                response = teacher.post(review, data={
                    "mode": "evaluar", "message": "Revisa el ejercicio usando la rúbrica.",
                    "files": [(BytesIO(b"ejercicio"), "examen.txt"), (BytesIO(b"criterio"), "rubrica.txt")]
                }, content_type="multipart/form-data")
                self.assertEqual(response.status_code, 200)
                content = provider.call_args.args[3][0]["content"]
                self.assertEqual([part["filename"] for part in content[1:]], ["examen.txt", "rubrica.txt"])
                self.assertEqual(teacher.post(review, data={
                    "mode": "evaluar", "message": "Revisa", "files": (BytesIO(b"x"), "archivo.exe")
                }, content_type="multipart/form-data").status_code, 400)

    def test_ai_introduces_itself_when_provider_is_not_configured(self):
        self.register()
        self.login()
        chat = "/api/auth/ai/chat"
        with patch("study_ai.setting", return_value=""), patch("study_ai.generate_response") as provider:
            greeting = self.client.post(chat, json={"mode": "explicar", "message": "Hola, ¿cómo te llamas?"})
            self.assertEqual(greeting.status_code, 200)
            self.assertIn("Me llamo VCCI AI", greeting.json["parts"][0]["text"])
            question = self.client.post(chat, json={"mode": "explicar", "message": "Hola, ¿qué es un átomo?"})
            self.assertEqual(question.status_code, 503)
            provider.assert_not_called()

    def test_ai_daily_limit_resets_at_midnight_in_lima_and_only_counts_answers(self):
        self.payload["accountType"] = "teacher"
        self.register()
        self.login()
        chat = "/api/auth/ai/chat"
        review = "/api/auth/ai/review"
        query = {"mode": "verificar", "message": "¿Oles lleva tilde?"}
        lima_offset = 5 * 3600
        midnight = ((int(time.time()) - lima_offset) // 86400 + 1) * 86400 + lima_offset
        answer = ([{"text": "Respuesta de prueba", "citations": []}], False)
        with (patch("study_ai.setting", side_effect=lambda name, default="": "test-key" if name.endswith("KEY") else default),
              patch("study_ai.generate_response", return_value=answer) as provider,
              patch("study_ai.time.time", return_value=midnight - 1) as clock):
            for failure, status in ((HTTPError("", 401, "", {}, None), 503),
                                    (HTTPError("", 429, "", {}, None), 503), (URLError("test"), 502)):
                provider.side_effect = failure
                response = self.client.post(chat, json=query)
                self.assertEqual(response.status_code, status)
                self.assertIn("no se descontó", response.json["error"])
            provider.side_effect = None
            for _ in range(29):
                self.assertEqual(self.client.post(chat, json=query).status_code, 200)
            self.assertEqual(self.client.post(review, data={"mode": "comparar", "message": "Compara los ejemplos."},
                                             content_type="multipart/form-data").status_code, 200)
            response = self.client.post(chat, json=query)
            self.assertEqual(response.status_code, 429)
            self.assertIn("Alcanzaste el máximo de 30 preguntas", response.json["error"])
            self.assertEqual(provider.call_count, 33)
            clock.return_value = midnight
            self.assertEqual(self.client.post(chat, json=query).status_code, 200)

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

    def test_hosted_health_and_sessions_use_the_public_origin(self):
        with patch.dict("os.environ", {
            "RENDER_EXTERNAL_HOSTNAME": "study-hub.onrender.com",
            "STUDY_PUBLIC_HOSTS": "study.example.com",
            "STUDY_ACCOUNTS_DB": str(self.path),
        }):
            hosted = Client(create_hosted_app())
        origin = "https://study-hub.onrender.com"
        self.assertEqual(hosted.get("/", base_url=origin, buffered=True).status_code, 200)
        health = hosted.get("/api/health", base_url="https://study.example.com")
        self.assertEqual(health.json, {"ok": True})
        self.assertEqual(health.headers["Cache-Control"], "no-store")
        for path in ("/", "/api/health"):
            self.assertEqual(hosted.get(path, base_url="https://unknown.example").status_code, 400)
        register = hosted.post("/api/auth/register", base_url=origin,
                               headers={"Origin": origin}, json=self.payload)
        self.assertEqual(register.status_code, 201)
        login = hosted.post("/api/auth/login", base_url=origin,
                            headers={"Origin": origin}, json=self.payload)
        self.assertEqual(login.status_code, 200)
        cookie = hosted.get_cookie(COOKIE, domain="study-hub.onrender.com", path="/api/auth")
        self.assertTrue(cookie.secure)
        self.assertTrue(cookie.http_only)
        self.assertEqual(hosted.get("/api/auth/me", base_url=origin).status_code, 200)

    def test_hosted_login_limit_allows_multiple_accounts_on_one_network(self):
        hosted = create_app(self.path, public_hosts=["study-hub.onrender.com"]).test_client()
        origin = "https://study-hub.onrender.com"
        for number in range(40):
            response = hosted.post("/api/auth/login", base_url=origin,
                                   json={"email": f"student{number}@example.test", "password": ""})
            self.assertEqual(response.status_code, 401)
        for _ in range(20):
            response = hosted.post("/api/auth/login", base_url=origin,
                                   json={"email": "same@example.test", "password": ""})
            self.assertEqual(response.status_code, 401)
        blocked = hosted.post("/api/auth/login", base_url=origin,
                              json={"email": "same@example.test", "password": ""})
        self.assertEqual(blocked.status_code, 429)
        another = hosted.post("/api/auth/login", base_url=origin, json=self.payload)
        self.assertEqual(another.status_code, 401)


if __name__ == "__main__":
    unittest.main()
