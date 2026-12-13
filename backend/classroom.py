"""Clases, inscripciones, prácticas y chat compartidos en Study Hub."""
import json
import re
import secrets
import sqlite3
import time
import uuid

from flask import jsonify, request

if __package__:
    from .study_data import answers_match
else:
    from study_data import answers_match

SECTIONS = ("General", "A", "B", "C", "D")
CHAT_PAGE_SIZE = 50


def field(value, maximum, label):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
        raise ValueError(f"{label} debe tener entre 1 y {maximum} caracteres.")
    return value.strip()


def add_classroom_routes(app, db, current_user, body, fail):
    with app.app_context():
        db().executescript("""
            CREATE TABLE IF NOT EXISTS classrooms (
                id TEXT PRIMARY KEY,
                teacher_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                name TEXT NOT NULL, code TEXT NOT NULL UNIQUE,
                section TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS classrooms_teacher ON classrooms(teacher_id);
            CREATE TABLE IF NOT EXISTS classroom_members (
                classroom_id TEXT NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE,
                student_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                PRIMARY KEY(classroom_id, student_id)
            );
            CREATE INDEX IF NOT EXISTS classroom_members_student ON classroom_members(student_id);
            CREATE TABLE IF NOT EXISTS classroom_assignments (
                id TEXT PRIMARY KEY,
                classroom_id TEXT NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE,
                title TEXT NOT NULL, questions TEXT NOT NULL, created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS classroom_assignments_class ON classroom_assignments(classroom_id);
            CREATE TABLE IF NOT EXISTS classroom_submissions (
                assignment_id TEXT NOT NULL REFERENCES classroom_assignments(id) ON DELETE CASCADE,
                student_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                answers TEXT NOT NULL,
                PRIMARY KEY(assignment_id, student_id)
            );
            CREATE TABLE IF NOT EXISTS classroom_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                classroom_id TEXT NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE,
                author_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                request_id TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                UNIQUE(classroom_id, author_id, request_id)
            );
            CREATE INDEX IF NOT EXISTS classroom_messages_history
                ON classroom_messages(classroom_id, id);
        """)

    def classroom_record(row):
        return {key: row[key] for key in ("id", "name", "code", "section")}

    def teacher_owns(user, classroom_id):
        return db().execute("SELECT 1 FROM classrooms WHERE id=? AND teacher_id=?",
                            (classroom_id, user["id"])).fetchone() is not None

    def can_use_chat(user, classroom_id):
        if user["account_type"] == "teacher":
            return teacher_owns(user, classroom_id)
        if user["account_type"] == "student":
            return db().execute("""
                SELECT 1 FROM classroom_members WHERE classroom_id=? AND student_id=?
            """, (classroom_id, user["id"])).fetchone() is not None
        return False

    def grade(questions, answers):
        return [dict(prompt=question["prompt"], answer=answer, expected=question["answer"],
                     correct=answers_match(answer, question["answer"]))
                for question, answer in zip(questions, answers)]

    @app.route("/api/auth/classes", methods=["GET", "POST"])
    def classes():
        user = current_user()
        if user is None:
            return fail("Inicia sesión para abrir Clases.", 401)
        if request.method == "POST":
            if user["account_type"] != "teacher":
                return fail("Solo los profesores pueden crear clases.", 403)
            data = body()
            name = field(data.get("name"), 100, "El nombre de la clase")
            section = data.get("section", "General")
            if section not in SECTIONS:
                raise ValueError("Elige una sección válida.")
            code = data.get("code") or ""
            if not isinstance(code, str):
                raise ValueError("El código debe tener de 4 a 12 letras o números.")
            code = code.strip().upper()
            if code and not re.fullmatch(r"[A-Z0-9]{4,12}", code):
                raise ValueError("El código debe tener de 4 a 12 letras o números.")
            code = code or secrets.token_hex(5).upper()
            classroom_id = str(uuid.uuid4())
            try:
                with db():
                    db().execute("INSERT INTO classrooms VALUES (?, ?, ?, ?, ?)",
                                 (classroom_id, user["id"], name, code, section))
            except sqlite3.IntegrityError:
                return fail("Ese código ya existe. Escribe otro o deja el campo vacío.", 409)
            return jsonify(id=classroom_id, name=name, code=code, section=section), 201
        if user["account_type"] == "teacher":
            rows = db().execute("""
                SELECT c.*, a.name AS student FROM classrooms c
                LEFT JOIN classroom_members m ON m.classroom_id=c.id
                LEFT JOIN accounts a ON a.id=m.student_id
                WHERE c.teacher_id=? ORDER BY c.name COLLATE NOCASE, a.name COLLATE NOCASE
            """, (user["id"],))
            classrooms = {}
            for row in rows:
                classroom = classrooms.setdefault(row["id"], dict(classroom_record(row), students=[]))
                if row["student"] is not None:
                    classroom["students"].append(row["student"])
            return jsonify(classes=[dict(classroom, studentCount=len(classroom["students"]))
                                    for classroom in classrooms.values()])
        rows = db().execute("""
            SELECT c.* FROM classrooms c JOIN classroom_members m ON m.classroom_id=c.id
            WHERE m.student_id=? ORDER BY c.name COLLATE NOCASE
        """, (user["id"],))
        return jsonify(classes=[classroom_record(row) for row in rows])

    @app.post("/api/auth/classes/join")
    def join():
        user = current_user()
        if user is None:
            return fail("Inicia sesión para unirte a una clase.", 401)
        if user["account_type"] != "student":
            return fail("Solo las cuentas de estudiante pueden unirse a una clase.", 403)
        code = field(body().get("code"), 12, "El código").upper()
        connection = db()
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            classroom = connection.execute("SELECT * FROM classrooms WHERE code=?", (code,)).fetchone()
            if classroom is None:
                return fail("No encontramos una clase con ese código.", 404)
            connection.execute("INSERT OR IGNORE INTO classroom_members VALUES (?, ?)",
                               (classroom["id"], user["id"]))
        return jsonify(classroom=classroom_record(classroom))

    @app.delete("/api/auth/classes/<uuid:classroom_id>")
    def remove(classroom_id):
        user = current_user()
        if user is None:
            return fail("Inicia sesión para continuar.", 401)
        classroom_id = str(classroom_id)
        with db():
            if user["account_type"] == "teacher":
                changed = db().execute("DELETE FROM classrooms WHERE id=? AND teacher_id=?",
                                       (classroom_id, user["id"])).rowcount
            else:
                changed = db().execute("DELETE FROM classroom_members WHERE classroom_id=? AND student_id=?",
                                       (classroom_id, user["id"])).rowcount
        return jsonify(ok=True) if changed else fail("La clase no está disponible.", 404)

    @app.route("/api/auth/classes/<uuid:classroom_id>/messages", methods=["GET", "POST"])
    def class_messages(classroom_id):
        user = current_user()
        if user is None:
            return fail("Inicia sesión para abrir el chat.", 401)
        classroom_id = str(classroom_id)
        sending = request.method == "POST"
        connection = db()
        with connection:
            connection.execute("BEGIN IMMEDIATE" if sending else "BEGIN")
            if not can_use_chat(user, classroom_id):
                return fail("El chat de esta clase no está disponible.", 404)
            if sending:
                data = body()
                message = field(data.get("message"), 1000, "El mensaje")
                try:
                    request_id = str(uuid.UUID(field(data.get("requestId"), 36, "El identificador")))
                except ValueError:
                    return fail("El identificador del mensaje no es válido.", 400)
                connection.execute("""
                    INSERT INTO classroom_messages (classroom_id, author_id, request_id, message, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(classroom_id, author_id, request_id) DO NOTHING
                """, (classroom_id, user["id"], request_id, message, int(time.time())))
                row = connection.execute("""
                    SELECT id FROM classroom_messages WHERE classroom_id=? AND author_id=? AND request_id=?
                """, (classroom_id, user["id"], request_id)).fetchone()
                return jsonify(id=row["id"]), 201

            if "before" in request.args and "after" in request.args:
                return fail("Usa una sola posición del historial.", 400)
            direction = "after" if "after" in request.args else "before"
            forward = direction == "after"
            position = ""
            parameters = [classroom_id]
            if direction in request.args:
                cursor = request.args.get(direction, type=int)
                if cursor is None or not 0 < cursor <= (1 << 63) - 1:
                    return fail("La posición del historial no es válida.", 400)
                position = "AND m.id>?" if forward else "AND m.id<?"
                parameters.append(cursor)
            parameters.append(CHAT_PAGE_SIZE + 1)
            order = "ASC" if forward else "DESC"
            rows = connection.execute(f"""
                SELECT m.id, m.message, m.created_at, a.name, a.account_type, m.author_id
                FROM classroom_messages m JOIN accounts a ON a.id=m.author_id
                WHERE m.classroom_id=? {position}
                ORDER BY m.id {order} LIMIT ?
            """, parameters).fetchall()
            messages = rows[:CHAT_PAGE_SIZE]
            if not forward:
                messages.reverse()
            return jsonify(messages=[
                dict(id=row["id"], message=row["message"], createdAt=row["created_at"],
                     author=row["name"], role=row["account_type"], mine=row["author_id"] == user["id"])
                for row in messages
            ], hasMore=len(rows) > CHAT_PAGE_SIZE)

    @app.post("/api/auth/classes/<uuid:classroom_id>/assignments")
    def assign(classroom_id):
        user = current_user()
        if user is None:
            return fail("Inicia sesión para publicar una práctica.", 401)
        classroom_id = str(classroom_id)
        if not teacher_owns(user, classroom_id):
            return fail("La clase no está disponible.", 404)
        data = body()
        title = field(data.get("title"), 100, "El título")
        questions = data.get("questions")
        if not isinstance(questions, list) or not 1 <= len(questions) <= 10:
            raise ValueError("Incluye de una a diez preguntas.")
        cleaned = []
        for question in questions:
            if not isinstance(question, dict):
                raise ValueError("Cada pregunta necesita un enunciado y una respuesta.")
            cleaned.append(dict(prompt=field(question.get("prompt"), 500, "Cada enunciado"),
                                answer=field(question.get("answer"), 160, "Cada respuesta")))
        assignment_id = str(uuid.uuid4())
        with db():
            created = db().execute("""
                INSERT INTO classroom_assignments
                SELECT ?, id, ?, ?, ? FROM classrooms WHERE id=? AND teacher_id=?
            """, (assignment_id, title, json.dumps(cleaned, ensure_ascii=False), int(time.time()),
                  classroom_id, user["id"])).rowcount
        return (jsonify(id=assignment_id, title=title), 201) if created else fail("La clase no está disponible.", 404)

    @app.get("/api/auth/classes/assignments")
    def assignments():
        user = current_user()
        if user is None:
            return fail("Inicia sesión para ver tus prácticas.", 401)
        if user["account_type"] == "teacher":
            rows = db().execute("""
                SELECT a.*, c.name AS classroom FROM classroom_assignments a
                JOIN classrooms c ON c.id=a.classroom_id
                WHERE c.teacher_id=? ORDER BY a.created_at DESC, a.rowid DESC
            """, (user["id"],)).fetchall()
            results = []
            for row in rows:
                questions = json.loads(row["questions"])
                submissions = db().execute("""
                    SELECT a.name, s.answers FROM classroom_submissions s JOIN accounts a ON a.id=s.student_id
                    WHERE s.assignment_id=? ORDER BY a.name COLLATE NOCASE
                """, (row["id"],)).fetchall()
                graded = [dict(name=item["name"], corrections=grade(questions, json.loads(item["answers"])))
                          for item in submissions]
                results.append(dict(id=row["id"], title=row["title"], classroom=row["classroom"],
                                    questions=[dict(prompt=question["prompt"], correct=sum(
                                        item["corrections"][index]["correct"] for item in graded))
                                        for index, question in enumerate(questions)], submissions=graded))
            return jsonify(assignments=results)
        rows = db().execute("""
            SELECT a.*, c.name AS classroom, s.answers FROM classroom_assignments a
            JOIN classrooms c ON c.id=a.classroom_id
            JOIN classroom_members m ON m.classroom_id=c.id AND m.student_id=?
            LEFT JOIN classroom_submissions s ON s.assignment_id=a.id AND s.student_id=m.student_id
            ORDER BY a.created_at DESC, a.rowid DESC
        """, (user["id"],))
        results = []
        for row in rows:
            questions = json.loads(row["questions"])
            corrections = grade(questions, json.loads(row["answers"])) if row["answers"] is not None else None
            results.append(dict(id=row["id"], title=row["title"], classroom=row["classroom"],
                                classroomId=row["classroom_id"],
                                questions=[question["prompt"] for question in questions], corrections=corrections))
        return jsonify(assignments=results)

    @app.post("/api/auth/classes/assignments/<uuid:assignment_id>/submit")
    def submit(assignment_id):
        user = current_user()
        if user is None:
            return fail("Inicia sesión para entregar una práctica.", 401)
        if user["account_type"] != "student":
            return fail("Solo un estudiante inscrito puede entregar esta práctica.", 403)
        assignment_id = str(assignment_id)
        answers = body().get("answers")
        connection = db()
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("""
                SELECT a.questions FROM classroom_assignments a
                JOIN classroom_members m ON m.classroom_id=a.classroom_id
                WHERE a.id=? AND m.student_id=?
            """, (assignment_id, user["id"])).fetchone()
            if row is None:
                return fail("La práctica no está disponible.", 404)
            questions = json.loads(row["questions"])
            if not isinstance(answers, list) or len(answers) != len(questions):
                raise ValueError("Responde todas las preguntas antes de entregar.")
            cleaned = [field(answer, 300, "Cada respuesta") for answer in answers]
            connection.execute("INSERT OR IGNORE INTO classroom_submissions VALUES (?, ?, ?)",
                               (assignment_id, user["id"], json.dumps(cleaned, ensure_ascii=False)))
            saved = connection.execute("""
                SELECT answers FROM classroom_submissions WHERE assignment_id=? AND student_id=?
            """, (assignment_id, user["id"])).fetchone()
        return jsonify(corrections=grade(questions, json.loads(saved["answers"])))
