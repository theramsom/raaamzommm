"""Servicio local de datos de Study Hub."""
import hashlib
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
import uuid
from urllib.parse import urlsplit

from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

if __package__:
    from .classroom import add_classroom_routes
    from .study_ai import add_ai_routes
    from .study_data import add_study_routes
else:
    from classroom import add_classroom_routes
    from study_ai import add_ai_routes
    from study_data import add_study_routes

ROOT = Path(__file__).resolve().parent.parent
SESSION_SECONDS = 30 * 24 * 60 * 60
COOKIE = "study_session"
MAX_REQUEST_BYTES = 8 * 1024 * 1024 + 64 * 1024
LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")


def create_app(database=None, *, public_hosts=()):
    app = Flask(__name__, static_folder=None)
    app.config.update(
        DATABASE=str(database or os.environ.get("STUDY_ACCOUNTS_DB") or
                     ROOT / "backend" / "data" / "accounts.sqlite3"),
        MAX_CONTENT_LENGTH=MAX_REQUEST_BYTES,
        TRUSTED_HOSTS=[*LOCAL_HOSTS, *public_hosts],
        COOKIE_SECURE=bool(public_hosts) or os.environ.get("STUDY_COOKIE_SECURE", "0") == "1",
    )
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)

    def db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"], timeout=10)
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys=ON")
        return g.db

    @app.teardown_appcontext
    def close_db(_error):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    with app.app_context():
        db().executescript("""
            CREATE TABLE IF NOT EXISTS accounts (
                id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                name TEXT NOT NULL, grade TEXT NOT NULL DEFAULT '',
                account_type TEXT NOT NULL, password_hash TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                expires_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS auth_attempts (
                ip TEXT NOT NULL, created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS auth_attempts_ip_time
                ON auth_attempts(ip, created_at);
        """)

    def fail(message, status):
        return jsonify(error=message), status

    def public_account(row):
        return dict(id=row["id"], email=row["email"], name=row["name"],
                    grade=row["grade"], accountType=row["account_type"],
                    serverAccount=True)

    def token_hash(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def current_user():
        token = request.cookies.get(COOKIE, "")
        if not token or len(token) > 128:
            return None
        return db().execute("""
            SELECT accounts.* FROM accounts JOIN sessions ON accounts.id=sessions.account_id
            WHERE sessions.token_hash=? AND sessions.expires_at>?
        """, (token_hash(token), int(time.time()))).fetchone()

    def fields(data):
        name, email, grade = (data.get(key, "") for key in ("name", "email", "grade"))
        if not all(isinstance(v, str) for v in (name, email, grade)):
            raise ValueError("Los datos del perfil no son válidos.")
        name, email, grade = name.strip(), email.strip().lower(), grade.strip()
        if not 1 <= len(name) <= 100 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(email) > 254 or len(grade) > 100:
            raise ValueError("Completa un nombre y correo válidos.")
        return name, email, grade

    @app.before_request
    def protect_api():
        if not request.path.startswith("/api/auth/"):
            return None
        if request.method in ("POST", "PATCH", "DELETE"):
            origin = request.headers.get("Origin")
            if origin and urlsplit(origin).netloc != request.host:
                return fail("Abre Study Hub desde la dirección de su servidor.", 403)
            uploading = request.method == "POST" and request.path in (
                "/api/auth/practice/files", "/api/auth/ai/review")
            if uploading and request.mimetype != "multipart/form-data":
                return fail("Selecciona un archivo para adjuntar.", 415)
            if not uploading and not request.is_json:
                return fail("Se requiere una solicitud JSON.", 415)
            limit = 16 * 1024
            if request.path == "/api/auth/ai/chat":
                limit = 128 * 1024
            elif request.path == "/api/auth/tasks" and request.method == "POST":
                limit = app.config["MAX_CONTENT_LENGTH"]
            elif request.path.startswith("/api/auth/classes/") and request.path.endswith("/assignments"):
                limit = 32 * 1024
            if not uploading and request.content_length is not None and request.content_length > limit:
                return fail("La solicitud es demasiado grande.", 413)
        if request.path in ("/api/auth/register", "/api/auth/login") and request.method == "POST":
            now = int(time.time())
            address = request.remote_addr or "unknown"
            limits = [(address, 120 if public_hosts else 20)]
            if public_hosts:
                data = request.get_json(silent=True)
                email = data.get("email") if isinstance(data, dict) else None
                if isinstance(email, str) and 0 < len(email) <= 254:
                    email_key = hashlib.sha256(email.strip().lower().encode("utf-8", errors="surrogatepass")).hexdigest()
                    limits.append((f"account:{address}:{email_key}", 20))
            with db():
                db().execute("DELETE FROM auth_attempts WHERE created_at<?", (now - 900,))
                for key, limit in limits:
                    count = db().execute("SELECT COUNT(*) FROM auth_attempts WHERE ip=?",
                                         (key,)).fetchone()[0]
                    if count >= limit:
                        return fail("Demasiados intentos. Espera 15 minutos e inténtalo de nuevo.", 429)
                db().executemany("INSERT INTO auth_attempts VALUES (?,?)",
                                 ((key, now) for key, _ in limits))

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(HTTPException)
    def http_error(error):
        return fail("Solicitud no válida." if error.code != 413 else "La solicitud es demasiado grande.", error.code)

    def body():
        data = request.get_json()
        if not isinstance(data, dict):
            raise ValueError("Se requiere un objeto JSON.")
        return data

    @app.errorhandler(ValueError)
    def invalid_value(error):
        return fail(str(error), 400)

    @app.get("/api/health")
    def health():
        try:
            db().execute("SELECT 1 FROM accounts LIMIT 1").fetchone()
        except sqlite3.Error:
            app.logger.exception("No se pudo consultar la base de datos de Study Hub.")
            return jsonify(ok=False), 503
        return jsonify(ok=True)

    @app.post("/api/auth/register")
    def register():
        data = body()
        name, email, grade = fields(data)
        password, account_type = data.get("password"), data.get("accountType")
        if not isinstance(password, str) or not 8 <= len(password) <= 256:
            return fail("La contraseña debe tener entre 8 y 256 caracteres.", 400)
        if account_type not in ("teacher", "student", "personal"):
            return fail("Elige un tipo de cuenta válido.", 400)
        account_id = str(uuid.uuid4())
        password_hash = generate_password_hash(password, method="scrypt")
        try:
            with db():
                db().execute("INSERT INTO accounts VALUES (?,?,?,?,?,?,?)",
                             (account_id, email, name, grade, account_type, password_hash, int(time.time())))
        except sqlite3.IntegrityError:
            return fail("Ya existe una cuenta con ese correo. Inicia sesión.", 409)
        row = db().execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
        return jsonify(account=public_account(row)), 201

    # Hash fijo de trabajo para evitar omitir el cálculo cuando el correo no existe.
    dummy_hash = generate_password_hash(secrets.token_urlsafe(32), method="scrypt")

    @app.post("/api/auth/login")
    def login():
        data = body()
        email, password = data.get("email", ""), data.get("password", "")
        if not isinstance(email, str) or not isinstance(password, str) or len(email) > 254 or not 1 <= len(password) <= 256:
            return fail("El correo o la contraseña no son correctos.", 401)
        row = db().execute("SELECT * FROM accounts WHERE email=?", (email.strip().lower(),)).fetchone()
        valid = check_password_hash(row["password_hash"] if row else dummy_hash, password)
        if not row or not valid:
            return fail("El correo o la contraseña no son correctos.", 401)
        token, now = secrets.token_urlsafe(32), int(time.time())
        with db():
            db().execute("DELETE FROM sessions WHERE expires_at<=? OR token_hash=?",
                         (now, token_hash(request.cookies.get(COOKIE, ""))))
            db().execute("INSERT INTO sessions VALUES (?,?,?)", (token_hash(token), row["id"], now + SESSION_SECONDS))
        response = jsonify(account=public_account(row))
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                            secure=app.config["COOKIE_SECURE"], samesite="Lax", path="/api/auth")
        return response

    @app.get("/api/auth/me")
    def me():
        row = current_user()
        return jsonify(account=public_account(row)) if row else fail("Inicia sesión para continuar.", 401)

    @app.post("/api/auth/logout")
    def logout():
        with db():
            db().execute("DELETE FROM sessions WHERE token_hash=?",
                         (token_hash(request.cookies.get(COOKIE, "")),))
        response = jsonify(ok=True)
        response.delete_cookie(COOKIE, path="/api/auth", secure=app.config["COOKIE_SECURE"], httponly=True, samesite="Lax")
        return response

    @app.patch("/api/auth/me")
    def update_profile():
        row = current_user()
        if not row:
            return fail("Inicia sesión para continuar.", 401)
        name, email, grade = fields(body())
        try:
            with db():
                db().execute("UPDATE accounts SET name=?,email=?,grade=? WHERE id=?", (name, email, grade, row["id"]))
        except sqlite3.IntegrityError:
            return fail("Ese correo ya está asociado a otra cuenta.", 409)
        return jsonify(account=public_account(db().execute("SELECT * FROM accounts WHERE id=?", (row["id"],)).fetchone()))

    @app.delete("/api/auth/me")
    def delete_account():
        row = current_user()
        if not row:
            return fail("Inicia sesión para continuar.", 401)
        with db():
            db().execute("DELETE FROM accounts WHERE id=?", (row["id"],))
        response = jsonify(ok=True)
        response.delete_cookie(COOKIE, path="/api/auth", secure=app.config["COOKIE_SECURE"], httponly=True, samesite="Lax")
        return response

    add_study_routes(app, db, current_user, body, fail)
    add_classroom_routes(app, db, current_user, body, fail)
    add_ai_routes(app, db, current_user, body, fail)

    return app


if __name__ == "__main__":
    from waitress import serve
    host = "127.0.0.1"
    port = int(os.environ.get("STUDY_PORT", "5000"))
    print(f"Servicio local de datos de Study Hub en el puerto {port}.", flush=True)
    serve(create_app(), host=host, port=port, threads=4)
