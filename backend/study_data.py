"""Tareas, tiempo activo y práctica de las cuentas de estudiante y personales."""
from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
import json
import re
import time
import uuid

from flask import jsonify, request, send_file

DAY_MS = 86_400_000
MAX_FILE_BYTES = 8 * 1024 * 1024
EXAMPLES = {
    "matematica": ("¿Cuánto es el 25 % de 80?", "20", "Divide 80 entre 4 para hallar una cuarta parte."),
    "comunicacion": ("¿Cuál es el verbo en «Ana lee un libro»?", "lee", "El verbo expresa la acción que realiza Ana."),
    "ciencias": ("¿Cómo se llama el paso de líquido a gas en la superficie de un líquido?", "evaporación",
                 "Durante la evaporación, las moléculas escapan de la superficie y pasan al estado gaseoso."),
    "historia": ("¿En qué año se proclamó la independencia del Perú?", "1821", "La proclamación se hizo el 28 de julio de 1821."),
    "ingles": ("Escribe el pasado simple de «go».", "went", "«Go» es un verbo irregular. Su pasado simple es «went»."),
}


def answers_match(answer, expected):
    def normalize(text):
        return " ".join(text.casefold().split())

    def number(text):
        if len(text) <= 60 and re.fullmatch(r"[+-]?(?:[0-9]+(?:[.,][0-9]+)?|[.,][0-9]+)", text):
            return Decimal(text.replace(",", "."))
        return None

    answer, expected = normalize(answer), normalize(expected)
    if answer == expected:
        return True
    expected_number = number(expected)
    return expected_number is not None and number(answer) == expected_number


def add_study_routes(app, db, current_user, body, fail):
    with app.app_context():
        db().executescript("""
            CREATE TABLE IF NOT EXISTS study_tasks (
                account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                id TEXT NOT NULL,
                name TEXT NOT NULL,
                subject TEXT NOT NULL,
                date TEXT NOT NULL,
                completed INTEGER NOT NULL,
                deleted INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (account_id, id)
            );
            CREATE TABLE IF NOT EXISTS study_intervals (
                account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                day TEXT NOT NULL,
                start_ms INTEGER NOT NULL,
                end_ms INTEGER NOT NULL,
                PRIMARY KEY (account_id, day, start_ms)
            );
            CREATE TABLE IF NOT EXISTS practice_files (
                id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                subject TEXT NOT NULL,
                name TEXT NOT NULL,
                content BLOB NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS practice_questions (
                id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                subject TEXT NOT NULL,
                prompt TEXT NOT NULL,
                answer TEXT NOT NULL,
                explanation TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS practice_results (
                account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                subject TEXT NOT NULL,
                result TEXT NOT NULL,
                PRIMARY KEY (account_id, subject)
            );
        """)

    def learning_account():
        user = current_user()
        if user is None:
            return None, fail("Inicia sesión para continuar.", 401)
        if user["account_type"] not in ("student", "personal"):
            return None, fail("Esta función es para estudiantes y usuarios personales.", 403)
        return user["id"], None

    def subject_key(value):
        if not isinstance(value, str) or value not in EXAMPLES:
            raise ValueError("Elige una materia válida.")
        return value

    def required_text(data, field, limit, message):
        value = data.get(field)
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
            raise ValueError(message)
        return value.strip()

    def task_list(account_id):
        rows = db().execute("""
            SELECT id,name,subject,date,completed FROM study_tasks
            WHERE account_id=? AND deleted=0
            ORDER BY rowid
        """, (account_id,)).fetchall()
        return jsonify(accountId=account_id,
                       tasks=[dict(row, completed=bool(row["completed"])) for row in rows])

    @app.route("/api/auth/tasks", methods=["GET", "POST"])
    def tasks():
        account_id, error = learning_account()
        if error:
            return error
        if request.method == "POST":
            data = body()
            if data.get("accountId") != account_id:
                return fail("Tu sesión cambió. Vuelve a ingresar.", 409)
            items = data.get("tasks")
            if not isinstance(items, list):
                return fail("La lista de tareas no es válida.", 400)
            records = []
            for item in items:
                if not isinstance(item, dict):
                    return fail("La tarea no es válida.", 400)
                task_id, name, subject, date, completed = (
                    item.get(key) for key in ("id", "name", "subject", "date", "completed")
                )
                if (not isinstance(task_id, str) or not re.fullmatch(r"[0-9]{1,16}|[a-f0-9-]{36}", task_id)
                        or not isinstance(name, str) or not name.strip()
                        or not isinstance(subject, str)
                        or not isinstance(date, str) or (date and not re.fullmatch(r"[0-9]{4,6}-[0-9]{2}-[0-9]{2}", date))
                        or type(completed) is not bool):
                    return fail("Revisa los datos de la tarea.", 400)
                records.append((account_id, task_id, name.strip(), subject, date, completed))
            # Las tareas ya sincronizadas, incluidas las eliminadas, conservan su estado.
            with db():
                db().executemany("""
                    INSERT INTO study_tasks(account_id,id,name,subject,date,completed)
                    VALUES (?,?,?,?,?,?) ON CONFLICT(account_id,id) DO NOTHING
                """, records)
        return task_list(account_id)

    @app.route("/api/auth/tasks/<task_id>", methods=["PATCH", "DELETE"])
    def change_task(task_id):
        account_id, error = learning_account()
        if error:
            return error
        data = body()
        if data.get("accountId") != account_id:
            return fail("Tu sesión cambió. Vuelve a ingresar.", 409)
        with db():
            if request.method == "DELETE":
                db().execute("""
                    UPDATE study_tasks SET deleted=1, name='', subject='', date='', completed=0
                    WHERE account_id=? AND id=? AND deleted=0
                """, (account_id, task_id))
            else:
                completed = data.get("completed")
                if type(completed) is not bool:
                    return fail("El estado de la tarea no es válido.", 400)
                db().execute("""
                    UPDATE study_tasks SET completed=?
                    WHERE account_id=? AND id=? AND deleted=0
                """, (completed, account_id, task_id))
        return task_list(account_id)

    def activity_summary(account_id):
        by_day = dict(db().execute("""
            SELECT day, SUM(end_ms - start_ms) FROM study_intervals
            WHERE account_id=? GROUP BY day
        """, (account_id,)).fetchall())
        return jsonify(byDay=by_day, totalMs=sum(by_day.values()))

    @app.route("/api/auth/activity", methods=["GET", "POST"])
    def activity():
        account_id, error = learning_account()
        if error:
            return error
        if request.method == "POST":
            data = body()
            start, end, offset = (data.get(key) for key in ("start", "end", "offset"))
            now = int(time.time() * 1000)
            if (not all(type(value) is int for value in (start, end, offset))
                    or not -840 <= offset <= 840 or not 0 < end - start <= 60_000
                    or start < now - 300_000 or end > now + 10_000):
                return fail("El intervalo de actividad no es válido.", 400)

            offset_ms = offset * 60_000
            connection = db()
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                while start < end:
                    local_day = (start + offset_ms) // DAY_MS
                    day = datetime.fromtimestamp(local_day * 86_400, timezone.utc).date().isoformat()
                    stop = min(end, (local_day + 1) * DAY_MS - offset_ms)
                    matching = connection.execute("""
                        SELECT MIN(start_ms), MAX(end_ms) FROM study_intervals
                        WHERE account_id=? AND day=? AND start_ms<=? AND end_ms>=?
                    """, (account_id, day, stop, start)).fetchone()
                    if matching[0] is not None:
                        connection.execute("""
                            DELETE FROM study_intervals
                            WHERE account_id=? AND day=? AND start_ms<=? AND end_ms>=?
                        """, (account_id, day, stop, start))
                    connection.execute("INSERT INTO study_intervals VALUES (?,?,?,?)", (
                        account_id, day, min(start, matching[0] if matching[0] is not None else start),
                        max(stop, matching[1] if matching[1] is not None else stop),
                    ))
                    start = stop
        return activity_summary(account_id)

    def questions(account_id, subject):
        saved = db().execute("""
            SELECT id,prompt,answer,explanation FROM practice_questions
            WHERE account_id=? AND subject=? ORDER BY created_at DESC, rowid DESC
        """, (account_id, subject)).fetchall()
        prompt, answer, explanation = EXAMPLES[subject]
        return [dict(row) for row in saved] or [
            dict(id="example", prompt=prompt, answer=answer, explanation=explanation)
        ]

    @app.get("/api/auth/practice/<subject>")
    def practice(subject):
        account_id, error = learning_account()
        if error:
            return error
        subject = subject_key(subject)
        files = db().execute("""
            SELECT id,name,length(content) AS size FROM practice_files
            WHERE account_id=? AND subject=? ORDER BY created_at DESC, rowid DESC
        """, (account_id, subject)).fetchall()
        result = db().execute("SELECT result FROM practice_results WHERE account_id=? AND subject=?",
                              (account_id, subject)).fetchone()
        return jsonify(files=[dict(row) for row in files],
                       questions=[dict(id=item["id"], prompt=item["prompt"])
                                  for item in questions(account_id, subject)],
                       lastResult=json.loads(result["result"]) if result else None)

    @app.post("/api/auth/practice/questions")
    def add_question():
        account_id, error = learning_account()
        if error:
            return error
        data = body()
        subject = subject_key(data.get("subject"))
        prompt = required_text(data, "prompt", 400, "Escribe un enunciado de hasta 400 caracteres.")
        answer = required_text(data, "answer", 200, "Escribe una respuesta esperada de hasta 200 caracteres.")
        explanation = data.get("explanation", "")
        if not isinstance(explanation, str) or len(explanation) > 600:
            return fail("La explicación puede tener hasta 600 caracteres.", 400)
        question_id = str(uuid.uuid4())
        with db():
            db().execute("INSERT INTO practice_questions VALUES (?,?,?,?,?,?,?)",
                         (question_id, account_id, subject, prompt, answer, explanation.strip(), int(time.time())))
        return jsonify(id=question_id), 201

    @app.delete("/api/auth/practice/questions/<uuid:question_id>")
    def delete_question(question_id):
        account_id, error = learning_account()
        if error:
            return error
        with db():
            deleted = db().execute("DELETE FROM practice_questions WHERE id=? AND account_id=?",
                                   (str(question_id), account_id)).rowcount
        return jsonify(ok=True) if deleted else fail("La pregunta no existe.", 404)

    @app.post("/api/auth/practice/review")
    def review():
        account_id, error = learning_account()
        if error:
            return error
        data = body()
        subject = subject_key(data.get("subject"))
        submitted = data.get("answers")
        if (not isinstance(submitted, dict) or not 1 <= len(submitted) <= 5
                or not all(isinstance(value, str) and len(value) <= 200 for value in submitted.values())):
            return fail("Responde entre una y cinco preguntas.", 400)
        bank = {item["id"]: item for item in questions(account_id, subject)}
        if not submitted.keys() <= bank.keys():
            return fail("Actualiza la práctica. Alguna pregunta cambió.", 409)
        corrections = []
        for question_id, answer in submitted.items():
            question = bank[question_id]
            corrections.append(dict(prompt=question["prompt"], answer=answer.strip(),
                                    expected=question["answer"], explanation=question["explanation"],
                                    correct=answers_match(answer, question["answer"])))
        result = dict(correct=sum(item["correct"] for item in corrections),
                      total=len(corrections), corrections=corrections)
        with db():
            db().execute("INSERT OR REPLACE INTO practice_results VALUES (?,?,?)",
                         (account_id, subject, json.dumps(result, ensure_ascii=False)))
        return jsonify(result)

    @app.post("/api/auth/practice/files")
    def upload_file():
        account_id, error = learning_account()
        if error:
            return error
        subject = subject_key(request.form.get("subject"))
        upload = request.files.get("file")
        if not upload or not upload.filename:
            return fail("Selecciona un archivo.", 400)
        name = upload.filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
        if not name or len(name) > 180 or any(ord(character) < 32 for character in name):
            return fail("El nombre del archivo no es válido.", 400)
        content = upload.stream.read(MAX_FILE_BYTES + 1)
        if not content or len(content) > MAX_FILE_BYTES:
            return fail("Adjunta un archivo de hasta 8 MB que tenga contenido.", 400)
        file_id = str(uuid.uuid4())
        with db():
            db().execute("INSERT INTO practice_files VALUES (?,?,?,?,?,?)",
                         (file_id, account_id, subject, name, content, int(time.time())))
        return jsonify(id=file_id), 201

    @app.route("/api/auth/practice/files/<uuid:file_id>", methods=["GET", "DELETE"])
    def practice_file(file_id):
        account_id, error = learning_account()
        if error:
            return error
        params = (str(file_id), account_id)
        if request.method == "DELETE":
            with db():
                deleted = db().execute("DELETE FROM practice_files WHERE id=? AND account_id=?", params).rowcount
            return jsonify(ok=True) if deleted else fail("El archivo no existe.", 404)
        item = db().execute("SELECT name,content FROM practice_files WHERE id=? AND account_id=?", params).fetchone()
        if item is None:
            return fail("El archivo no existe.", 404)
        return send_file(BytesIO(item["content"]), download_name=item["name"], as_attachment=True,
                         mimetype="application/octet-stream", conditional=False)
