"""
Online Exam Proctoring System
-----------------------------
A self-contained Flask app (uses only Python's built-in sqlite3 for storage)
that runs an online exam and flags suspicious behaviour:
  - Switching browser tabs / minimizing window (Page Visibility API)
  - Exiting fullscreen
  - Losing webcam face detection (no face / multiple faces)
  - Mobile phone detected in webcam frame (TensorFlow.js COCO-SSD, runs
    fully in the browser - no external server calls, no API keys needed)

Run with:  python app.py
Then open: http://127.0.0.1:5000
"""

import sqlite3
import os
import datetime
from flask import Flask, g, render_template, request, jsonify, session, redirect, url_for

APP_DIR = os.path.dirname(os.path.abspath(__file__))

# Vercel's filesystem is read-only except for /tmp, and serverless functions
# don't run the `if __name__ == "__main__"` block below - so on Vercel we
# store the DB in /tmp and initialize it at import time instead.
ON_VERCEL = os.environ.get("VERCEL") is not None
DB_PATH = "/tmp/database.db" if ON_VERCEL else os.path.join(APP_DIR, "database.db")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")


# --------------------------------------------------------------------------
# Database helpers
# --------------------------------------------------------------------------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    first_time = not os.path.exists(DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            roll_no TEXT UNIQUE NOT NULL,
            created_at TEXT
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question TEXT NOT NULL,
            option_a TEXT NOT NULL,
            option_b TEXT NOT NULL,
            option_c TEXT NOT NULL,
            option_d TEXT NOT NULL,
            correct_option TEXT NOT NULL
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS answers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            question_id INTEGER NOT NULL,
            selected_option TEXT,
            UNIQUE(student_id, question_id)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS flags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            flag_type TEXT NOT NULL,
            details TEXT,
            timestamp TEXT NOT NULL
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS exam_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL UNIQUE,
            score INTEGER,
            total INTEGER,
            submitted_at TEXT,
            flag_count INTEGER DEFAULT 0,
            terminated INTEGER DEFAULT 0
        )
    """)

    if first_time:
        sample_questions = [
            ("What is the capital of France?", "Berlin", "Madrid", "Paris", "Rome", "C"),
            ("Which language runs in a web browser?", "Java", "C", "Python", "JavaScript", "D"),
            ("What does CPU stand for?", "Central Process Unit", "Central Processing Unit",
             "Computer Personal Unit", "Central Processor Unifier", "B"),
            ("Which of these is a Python web framework?", "Flask", "Laravel", "Rails", "Spring", "A"),
            ("2 + 2 * 2 = ?", "8", "6", "4", "2", "B"),
            ("HTML stands for?", "Hyper Trainer Marking Language", "HyperText Markup Language",
             "Hyper Text Marking Language", "Hyperlink and Text Markup Language", "B"),
            ("Which company developed the TensorFlow library?", "Microsoft", "Amazon", "Google", "IBM", "C"),
            ("Which of the following is NOT an OS?", "Linux", "Windows", "Oracle", "macOS", "C"),
            ("The binary equivalent of decimal 5 is?", "100", "101", "110", "111", "B"),
            ("Which protocol is used to load a webpage?", "FTP", "SMTP", "HTTP", "SSH", "C"),
        ]
        c.executemany("""
            INSERT INTO questions
            (question, option_a, option_b, option_c, option_d, correct_option)
            VALUES (?, ?, ?, ?, ?, ?)
        """, sample_questions)

    conn.commit()
    conn.close()


# --------------------------------------------------------------------------
# Student-facing routes
# --------------------------------------------------------------------------
@app.route("/")
def index():
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        roll_no = request.form.get("roll_no", "").strip()
        if not name or not roll_no:
            return render_template("login.html", error="Name and Roll No. are required.")

        db = get_db()
        student = db.execute("SELECT * FROM students WHERE roll_no = ?", (roll_no,)).fetchone()
        if student is None:
            db.execute(
                "INSERT INTO students (name, roll_no, created_at) VALUES (?, ?, ?)",
                (name, roll_no, datetime.datetime.now().isoformat()),
            )
            db.commit()
            student = db.execute("SELECT * FROM students WHERE roll_no = ?", (roll_no,)).fetchone()

        # Block re-entry if this student already submitted / was terminated
        result = db.execute(
            "SELECT * FROM exam_results WHERE student_id = ?", (student["id"],)
        ).fetchone()
        if result is not None:
            return render_template("login.html",
                                    error="You have already completed this exam.")

        session["student_id"] = student["id"]
        session["student_name"] = student["name"]
        return redirect(url_for("instructions"))

    return render_template("login.html")


@app.route("/instructions")
def instructions():
    if "student_id" not in session:
        return redirect(url_for("login"))
    return render_template("instructions.html", name=session["student_name"])


@app.route("/exam")
def exam():
    if "student_id" not in session:
        return redirect(url_for("login"))

    db = get_db()
    # Already submitted? send to result-locked page
    result = db.execute(
        "SELECT * FROM exam_results WHERE student_id = ?", (session["student_id"],)
    ).fetchone()
    if result is not None:
        return redirect(url_for("finished"))

    questions = db.execute("SELECT * FROM questions").fetchall()
    return render_template("exam.html", questions=questions, name=session["student_name"])


@app.route("/api/save_answer", methods=["POST"])
def save_answer():
    if "student_id" not in session:
        return jsonify({"error": "not_logged_in"}), 401

    data = request.get_json(force=True)
    question_id = data.get("question_id")
    option = data.get("option")

    db = get_db()
    db.execute("""
        INSERT INTO answers (student_id, question_id, selected_option)
        VALUES (?, ?, ?)
        ON CONFLICT(student_id, question_id)
        DO UPDATE SET selected_option = excluded.selected_option
    """, (session["student_id"], question_id, option))
    db.commit()
    return jsonify({"status": "saved"})


@app.route("/api/flag", methods=["POST"])
def flag_event():
    """Receives a cheating-suspicion event from the browser (tab switch,
    fullscreen exit, phone detected, no face, multiple faces, etc.)"""
    if "student_id" not in session:
        return jsonify({"error": "not_logged_in"}), 401

    data = request.get_json(force=True)
    flag_type = data.get("flag_type", "unknown")
    details = data.get("details", "")

    db = get_db()
    db.execute(
        "INSERT INTO flags (student_id, flag_type, details, timestamp) VALUES (?, ?, ?, ?)",
        (session["student_id"], flag_type, details, datetime.datetime.now().isoformat()),
    )
    db.commit()

    flag_count = db.execute(
        "SELECT COUNT(*) as c FROM flags WHERE student_id = ?", (session["student_id"],)
    ).fetchone()["c"]

    # Auto-terminate the exam after too many violations
    TERMINATE_THRESHOLD = 8
    terminated = flag_count >= TERMINATE_THRESHOLD
    return jsonify({"status": "flagged", "flag_count": flag_count, "terminated": terminated})


@app.route("/api/submit_exam", methods=["POST"])
def submit_exam():
    if "student_id" not in session:
        return jsonify({"error": "not_logged_in"}), 401

    student_id = session["student_id"]
    db = get_db()

    data = request.get_json(force=True) or {}
    terminated = 1 if data.get("terminated") else 0

    questions = db.execute("SELECT * FROM questions").fetchall()
    answers = db.execute("SELECT * FROM answers WHERE student_id = ?", (student_id,)).fetchall()
    answer_map = {a["question_id"]: a["selected_option"] for a in answers}

    score = 0
    for q in questions:
        if answer_map.get(q["id"]) == q["correct_option"]:
            score += 1

    flag_count = db.execute(
        "SELECT COUNT(*) as c FROM flags WHERE student_id = ?", (student_id,)
    ).fetchone()["c"]

    db.execute("""
        INSERT INTO exam_results (student_id, score, total, submitted_at, flag_count, terminated)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(student_id) DO UPDATE SET
            score=excluded.score, total=excluded.total,
            submitted_at=excluded.submitted_at,
            flag_count=excluded.flag_count,
            terminated=excluded.terminated
    """, (student_id, score, len(questions), datetime.datetime.now().isoformat(),
          flag_count, terminated))
    db.commit()

    return jsonify({"status": "submitted", "score": score, "total": len(questions)})


@app.route("/finished")
def finished():
    if "student_id" not in session:
        return redirect(url_for("login"))
    db = get_db()
    result = db.execute(
        "SELECT * FROM exam_results WHERE student_id = ?", (session["student_id"],)
    ).fetchone()
    return render_template("finished.html", result=result, name=session["student_name"])


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# --------------------------------------------------------------------------
# Admin routes (simple, no auth - localhost demo only)
# --------------------------------------------------------------------------
@app.route("/admin")
def admin():
    db = get_db()
    students = db.execute("""
        SELECT s.id, s.name, s.roll_no,
               r.score, r.total, r.submitted_at, r.flag_count, r.terminated
        FROM students s
        LEFT JOIN exam_results r ON r.student_id = s.id
        ORDER BY s.id DESC
    """).fetchall()
    return render_template("admin.html", students=students)


FLAG_LABELS = {
    "tab_switch": ("🔀 Tab Switched / Minimized", "warn"),
    "window_blur": ("🪟 Window Lost Focus", "warn"),
    "fullscreen_exit": ("⛶ Exited Fullscreen", "warn"),
    "shortcut_blocked": ("⌨️ Blocked Shortcut Key", "warn"),
}


def describe_flag(flag_type):
    label, severity = FLAG_LABELS.get(flag_type, (flag_type, "warn"))
    return label, severity


@app.route("/admin/student/<int:student_id>")
def admin_student_detail(student_id):
    db = get_db()
    student = db.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    flags = db.execute(
        "SELECT * FROM flags WHERE student_id = ? ORDER BY timestamp ASC", (student_id,)
    ).fetchall()
    result = db.execute(
        "SELECT * FROM exam_results WHERE student_id = ?", (student_id,)
    ).fetchone()

    # Build a per-type breakdown (e.g. "Tab Switched: 3") so admins can
    # immediately see *why* a student was flagged, not just a raw count.
    breakdown = {}
    enriched_flags = []
    for f in flags:
        label, severity = describe_flag(f["flag_type"])
        breakdown[label] = breakdown.get(label, {"count": 0, "severity": severity})
        breakdown[label]["count"] += 1
        enriched_flags.append({
            "label": label,
            "severity": severity,
            "details": f["details"],
            "timestamp": f["timestamp"],
        })

    return render_template(
        "admin_detail.html",
        student=student,
        flags=enriched_flags,
        result=result,
        breakdown=breakdown,
    )


init_db()  # runs at import time so it also works under a serverless WSGI server

if __name__ == "__main__":
    print("=" * 60)
    print(" Online Exam Proctoring System")
    print(" Student portal : http://127.0.0.1:5000/login")
    print(" Admin dashboard: http://127.0.0.1:5000/admin")
    print("=" * 60)
    app.run(debug=True, port=5000)
