import csv
import hashlib
import io
import random
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

_PASSWORD_SALT = "edutrack_salt"
_VALID_OPTIONS = {"A", "B", "C", "D"}
_SCORE_FIELDS = [
    "dgtx1_hk1",
    "dgtx2_hk1",
    "dgtx3_hk1",
    "dggk_hk1",
    "dgck_hk1",
    "dgtx1_hk2",
    "dgtx2_hk2",
    "dgtx3_hk2",
    "dggk_hk2",
    "dgck_hk2",
]

SCORE_FIELDS = list(_SCORE_FIELDS)


def _sqlite_timestamp_converter(value: bytes) -> Any:
    text = value.decode("utf-8").strip()
    if not text:
        return None
    cleaned = text.replace("Z", "")
    try:
        return datetime.fromisoformat(cleaned)
    except ValueError:
        try:
            return datetime.strptime(cleaned, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return cleaned


sqlite3.register_converter("timestamp", _sqlite_timestamp_converter)


def _sha256(password: str) -> str:
    value = f"{_PASSWORD_SALT}:{password}".encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def hash_password(password: str) -> str:
    return f"sha256${_sha256(password)}"


def verify_password(password: str, hashed: str) -> bool:
    if hashed.startswith("sha256$"):
        return _sha256(password) == hashed.split("$", 1)[1]
    return _sha256(password) == hashed


def _normalize_correct_option(value: Any) -> str:
    if value is None:
        return "A"
    string_value = str(value).strip().upper()
    if string_value in _VALID_OPTIONS:
        return string_value
    if string_value:
        first = string_value[0]
        if first in _VALID_OPTIONS:
            return first
    return "A"


def _normalize_question_row(raw_row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    cleaned: Dict[str, Any] = {}
    for key, value in raw_row.items():
        if key is None:
            continue
        trimmed_key = key.strip()
        if not trimmed_key:
            continue
        if isinstance(value, str):
            cleaned[trimmed_key] = value.strip()
        else:
            cleaned[trimmed_key] = value

    question_text = str(cleaned.get("Câu hỏi", "")).strip()
    if not question_text:
        return None

    chapter_raw = cleaned.get("Chương(1/2/3/4/5/6)") or cleaned.get("Chương") or 1
    try:
        chapter = int(str(chapter_raw).strip())
    except (TypeError, ValueError):
        chapter = 1
    chapter = max(1, min(6, chapter))

    type_value = (
        cleaned.get("Loại(Bắt buộc / ôn tập)")
        or cleaned.get("Loại(Bắt buộc/ôn tập)")
        or cleaned.get("Loại")
        or "Bắt buộc"
    )
    question_type = "Bắt buộc" if str(type_value).strip().lower().startswith("b") else "ôn tập"

    difficulty = (
        cleaned.get("Độ khó(dễ/trung bình/khó)")
        or cleaned.get("Độ khó")
        or cleaned.get("Difficulty")
        or None
    )
    if isinstance(difficulty, str):
        difficulty = difficulty.strip() or None

    source_value = cleaned.get("Nguồn") or cleaned.get("Source") or "CSV"
    if isinstance(source_value, str):
        source_value = source_value.strip() or "CSV"

    return {
        "question_text": question_text,
        "option_a": str(cleaned.get("Đáp án A", "")).strip(),
        "option_b": str(cleaned.get("Đáp án B", "")).strip(),
        "option_c": str(cleaned.get("Đáp án C", "")).strip(),
        "option_d": str(cleaned.get("Đáp án D", "")).strip(),
        "correct_option": _normalize_correct_option(cleaned.get("Đáp án đúng(A/B/C/D)") or cleaned.get("Đáp án đúng") or "A"),
        "chapter": chapter,
        "question_type": question_type,
        "difficulty": difficulty,
        "source": source_value,
    }


def _read_questions_from_csv(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"Không tìm thấy tệp {path}")
    with path.open("r", encoding="utf-8") as csvfile:
        reader = csv.DictReader(csvfile)
        return [normalized for raw_row in reader if (normalized := _normalize_question_row(raw_row))]


def _question_payload(row: Dict[str, Any]) -> Tuple[Any, ...]:
    return (
        row["question_text"],
        row["option_a"],
        row["option_b"],
        row["option_c"],
        row["option_d"],
        row["correct_option"],
        row["chapter"],
        row["question_type"],
        row["difficulty"],
        row["source"],
    )


def _bulk_upsert_question_rows(cur: sqlite3.Cursor, rows: List[Dict[str, Any]]) -> Tuple[int, int]:
    if not rows:
        return (0, 0)
    cur.execute("SELECT id, question_text FROM questions;")
    existing: Dict[str, int] = {}
    for result in cur.fetchall():
        if isinstance(result, sqlite3.Row):
            existing[result["question_text"]] = result["id"]
        else:
            row_id, question_text = result
            existing[question_text] = row_id
    to_insert: List[Tuple[Any, ...]] = []
    to_update: List[Tuple[Any, ...]] = []
    for row in rows:
        payload = _question_payload(row)
        existing_id = existing.get(row["question_text"])
        if existing_id:
            to_update.append(payload + (existing_id,))
        else:
            to_insert.append(payload)
    if to_insert:
        cur.executemany(
            """
            INSERT INTO questions(
                question_text, option_a, option_b, option_c, option_d,
                correct_option, chapter, question_type, difficulty, source
            ) VALUES (?,?,?,?,?,?,?,?,?,?);
            """,
            to_insert,
        )
    if to_update:
        cur.executemany(
            """
            UPDATE questions SET
                question_text=?, option_a=?, option_b=?, option_c=?, option_d=?,
                correct_option=?, chapter=?, question_type=?, difficulty=?, source=?
            WHERE id=?;
            """,
            to_update,
        )
    return (len(to_insert), len(to_update))


def _simplify_header(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value)
    ascii_value = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    ascii_value = ascii_value.replace("đ", "d").replace("Đ", "D")
    ascii_value = ascii_value.lower()
    ascii_value = re.sub(r"[^a-z0-9]+", "_", ascii_value)
    return ascii_value.strip("_")


_SCORE_KEY_MAP: Dict[str, str] = {
    "student_code": "student_code",
    "mahocsinh": "student_code",
    "ma_hoc_sinh": "student_code",
    "mahs": "student_code",
    "class_name": "class_name",
    "lop": "class_name",
    "lop_hoc": "class_name",
    "namhoc": "school_year",
    "nam_hoc": "school_year",
    "school_year": "school_year",
    "full_name": "full_name",
    "ho_ten": "full_name",
    "ten_hoc_sinh": "full_name",
}
for field in _SCORE_FIELDS:
    _SCORE_KEY_MAP[field] = field
    _SCORE_KEY_MAP[field.replace("_", "")] = field


def _resolve_score_key(header: str) -> Optional[str]:
    simplified = _simplify_header(header)
    return _SCORE_KEY_MAP.get(simplified)


def _normalize_score_row(raw_row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    normalized: Dict[str, Any] = {}
    for key, value in raw_row.items():
        if key is None:
            continue
        resolved = _resolve_score_key(str(key))
        if not resolved:
            continue
        if value is None:
            cleaned = ""
        else:
            cleaned = str(value).strip()
        normalized[resolved] = cleaned
    code = normalized.get("student_code", "").strip()
    if not code:
        return None
    normalized["student_code"] = code
    if "class_name" in normalized:
        normalized["class_name"] = normalized["class_name"].strip()
    if "school_year" in normalized:
        normalized["school_year"] = normalized["school_year"].strip()
    return normalized


def _read_scores_from_handle(handle: Iterable[str]) -> List[Dict[str, Any]]:
    reader = csv.DictReader(handle)
    rows: List[Dict[str, Any]] = []
    for raw in reader:
        normalized = _normalize_score_row(raw)
        if normalized:
            rows.append(normalized)
    return rows


def _read_scores_from_csv(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"Không tìm thấy tệp {path}")
    with path.open("r", encoding="utf-8") as handle:
        return _read_scores_from_handle(handle)


def _read_scores_from_bytes(content: bytes) -> List[Dict[str, Any]]:
    text = content.decode("utf-8-sig")
    handle = io.StringIO(text)
    return _read_scores_from_handle(handle)


def _parse_score_value(raw_value: Any) -> Tuple[Optional[float], Optional[str]]:
    if raw_value is None:
        return (None, None)
    if isinstance(raw_value, (int, float)):
        value = float(raw_value)
    else:
        text = str(raw_value).strip()
        if not text:
            return (None, None)
        text = text.replace(",", ".")
        try:
            value = float(text)
        except ValueError:
            return (None, "Không thể chuyển sang số")
    if value < 0 or value > 10:
        return (None, "Điểm nằm ngoài khoảng 0-10")
    return (round(value, 2), None)


def _prepare_score_import(
    rows: List[Dict[str, Any]],
    school_year: Optional[str] = None,
    class_name: Optional[str] = None,
) -> Dict[str, Any]:
    students = {row["student_code"]: row for row in list_students()}
    updates: List[Dict[str, Any]] = []
    preview_rows: List[Dict[str, Any]] = []
    missing_codes: set[str] = set()
    skipped_codes: set[str] = set()
    errors: List[str] = []

    for row in rows:
        code = row["student_code"]
        student = students.get(code)
        if not student:
            missing_codes.add(code)
            continue
        if class_name and student.get("class_name") != class_name:
            skipped_codes.add(code)
            continue
        target_year = school_year or row.get("school_year")
        if not target_year:
            skipped_codes.add(code)
            continue

        score_payload: Dict[str, Optional[float]] = {}
        row_error_messages: List[str] = []
        for field in _SCORE_FIELDS:
            value, err = _parse_score_value(row.get(field))
            if err:
                row_error_messages.append(f"{field}: {err}")
                score_payload[field] = None
            else:
                score_payload[field] = value
        if row_error_messages:
            errors.append(f"{code}: {', '.join(row_error_messages)}")
            continue

        preview_row = {
            "student_code": code,
            "full_name": student.get("full_name"),
            "class_name": student.get("class_name"),
            "school_year": target_year,
        }
        for field, value in score_payload.items():
            preview_row[field] = value

        updates.append(
            {
                "student_id": student["id"],
                "student_code": code,
                "full_name": student.get("full_name"),
                "class_name": student.get("class_name"),
                "school_year": target_year,
                "scores": score_payload,
            }
        )
        preview_rows.append(preview_row)

    return {
        "updates": updates,
        "preview": preview_rows,
        "missing": sorted(missing_codes),
        "skipped": sorted(skipped_codes),
        "errors": errors,
    }


def _apply_score_updates(updates: List[Dict[str, Any]]) -> int:
    for item in updates:
        upsert_score(item["student_id"], item["school_year"], item["scores"])
    return len(updates)

DB_PATH = Path(__file__).resolve().parent / "edutrack.db"
QUIZ_CSV_PATH = Path(__file__).resolve().parent / "quiz_sample.csv"


def ensure_database() -> None:
    """Create database file, tables, and seed sample data when empty."""
    db_exists = DB_PATH.exists()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        if not db_exists:
            create_tables(conn)
            seed_sample_data(conn)
        else:
            # Tables may be missing if schema changed; recreate idempotently
            create_tables(conn)
            seed_sample_data(conn)


@contextmanager
def get_connection(readonly: bool = False) -> Iterable[sqlite3.Connection]:
    """Context manager returning SQLite connection."""
    ensure_database()
    uri = f"file:{DB_PATH}?mode={'ro' if readonly else 'rw'}"
    conn = sqlite3.connect(uri, uri=True, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        if not readonly:
            conn.commit()
    finally:
        conn.close()


def create_tables(conn: sqlite3.Connection) -> None:
    """Create database tables if they do not yet exist."""
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('admin','teacher')),
            full_name TEXT,
            email TEXT UNIQUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY,
            student_code TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            class_name TEXT NOT NULL,
            dob DATE,
            email TEXT UNIQUE,
            phone TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS student_users (
            id INTEGER PRIMARY KEY,
            student_id INTEGER NOT NULL UNIQUE REFERENCES students(id) ON DELETE CASCADE,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            last_login_at TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY,
            question_text TEXT NOT NULL,
            option_a TEXT NOT NULL,
            option_b TEXT NOT NULL,
            option_c TEXT NOT NULL,
            option_d TEXT NOT NULL,
            correct_option TEXT NOT NULL CHECK (correct_option IN ('A','B','C','D')),
            chapter INTEGER NOT NULL CHECK (chapter BETWEEN 1 AND 6),
            question_type TEXT NOT NULL CHECK (question_type IN ('Bắt buộc','ôn tập')),
            difficulty TEXT CHECK (difficulty IN ('dễ','trung bình','khó')),
            source TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS quizzes (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT,
            chapter_hint INTEGER,
            quiz_type TEXT CHECK (quiz_type IN ('Bắt buộc','ôn tập','mixed')),
            difficulty_hint TEXT CHECK (difficulty_hint IN ('dễ','trung bình','khó')),
            time_limit_seconds INTEGER,
            created_by_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            is_published INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS quiz_questions (
            quiz_id INTEGER NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
            question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE RESTRICT,
            order_no INTEGER NOT NULL,
            points REAL NOT NULL DEFAULT 1,
            PRIMARY KEY (quiz_id, question_id),
            UNIQUE (quiz_id, order_no)
        );

        CREATE TABLE IF NOT EXISTS quiz_attempts (
            id INTEGER PRIMARY KEY,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            quiz_id INTEGER NOT NULL REFERENCES quizzes(id) ON DELETE RESTRICT,
            started_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            submitted_at TIMESTAMP,
            duration_seconds INTEGER,
            score REAL NOT NULL DEFAULT 0,
            correct_count INTEGER NOT NULL DEFAULT 0,
            total_questions INTEGER NOT NULL,
            passed INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS attempt_answers (
            attempt_id INTEGER NOT NULL REFERENCES quiz_attempts(id) ON DELETE CASCADE,
            question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE RESTRICT,
            selected_option TEXT CHECK (selected_option IN ('A','B','C','D')),
            is_correct INTEGER NOT NULL,
            answered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (attempt_id, question_id)
        );

        CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            date DATE NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('present','absent','excused')),
            note TEXT,
            marked_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (student_id, date)
        );

        CREATE TABLE IF NOT EXISTS attendance_requests (
            id INTEGER PRIMARY KEY,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            start_date DATE NOT NULL,
            end_date DATE NOT NULL,
            reason TEXT,
            status TEXT NOT NULL CHECK (status IN ('pending','approved','rejected')),
            reviewer_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            reviewed_at TIMESTAMP,
            attachment_path TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS scores (
            id INTEGER PRIMARY KEY,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            school_year TEXT NOT NULL,
            dgtx1_hk1 REAL CHECK (dgtx1_hk1 BETWEEN 0 AND 10),
            dgtx2_hk1 REAL CHECK (dgtx2_hk1 BETWEEN 0 AND 10),
            dgtx3_hk1 REAL CHECK (dgtx3_hk1 BETWEEN 0 AND 10),
            dggk_hk1 REAL CHECK (dggk_hk1 BETWEEN 0 AND 10),
            dgck_hk1 REAL CHECK (dgck_hk1 BETWEEN 0 AND 10),
            dgtx1_hk2 REAL CHECK (dgtx1_hk2 BETWEEN 0 AND 10),
            dgtx2_hk2 REAL CHECK (dgtx2_hk2 BETWEEN 0 AND 10),
            dgtx3_hk2 REAL CHECK (dgtx3_hk2 BETWEEN 0 AND 10),
            dggk_hk2 REAL CHECK (dggk_hk2 BETWEEN 0 AND 10),
            dgck_hk2 REAL CHECK (dgck_hk2 BETWEEN 0 AND 10),
            UNIQUE (student_id, school_year)
        );

        CREATE INDEX IF NOT EXISTS idx_questions_chapter_type ON questions(chapter, question_type);
        CREATE INDEX IF NOT EXISTS idx_quiz_attempts_student ON quiz_attempts(student_id, submitted_at);
        CREATE INDEX IF NOT EXISTS idx_attendance_student_date ON attendance(student_id, date);
        CREATE INDEX IF NOT EXISTS idx_scores_student_year ON scores(student_id, school_year);
        """
    )


def seed_sample_data(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM users;")
    if cur.fetchone()[0] == 0:
        seed_users(cur)
    cur.execute("SELECT COUNT(*) FROM students;")
    if cur.fetchone()[0] == 0:
        seed_students(cur)
    cur.execute("SELECT COUNT(*) FROM questions;")
    if cur.fetchone()[0] == 0:
        seed_questions(cur)
    else:
        cur.execute("SELECT COUNT(*) FROM questions WHERE question_type='ôn tập';")
        if cur.fetchone()[0] == 0 and QUIZ_CSV_PATH.exists():
            rows = _read_questions_from_csv(QUIZ_CSV_PATH)
            _bulk_upsert_question_rows(cur, rows)
    cur.execute("SELECT COUNT(*) FROM quizzes;")
    if cur.fetchone()[0] == 0:
        seed_quizzes(cur)
    cur.execute("SELECT COUNT(*) FROM quiz_attempts;")
    if cur.fetchone()[0] == 0:
        seed_attempts(cur)
    cur.execute("SELECT COUNT(*) FROM attendance;")
    if cur.fetchone()[0] == 0:
        seed_attendance(cur)
    cur.execute("SELECT COUNT(*) FROM scores;")
    if cur.fetchone()[0] == 0:
        seed_scores(cur)


def seed_users(cur: sqlite3.Cursor) -> None:
    users = [
        ("admin", hash_password("admin123"), "admin", "Nguyễn Minh Quân", "admin@school.vn"),
        ("teacher1", hash_password("teacher123"), "teacher", "Trần Thị Hạnh", "hanh.tran@school.vn"),
        ("teacher2", hash_password("teacher123"), "teacher", "Phạm Văn Long", "long.pham@school.vn"),
    ]
    cur.executemany(
        "INSERT INTO users(username, password_hash, role, full_name, email) VALUES (?,?,?,?,?);",
        users,
    )


def seed_students(cur: sqlite3.Cursor) -> None:
    classes = ["10A1", "10A2", "10A3"]
    base_date = datetime(2008, 1, 15)
    students = []
    student_users = []
    for idx in range(1, 31):
        class_name = classes[(idx - 1) % len(classes)]
        student_code = f"{class_name}_{idx:03d}"
        full_name = random.choice([
            "Nguyễn An", "Trần Bình", "Lê Chi", "Phạm Dương", "Hoàng Giang",
            "Vũ Hạnh", "Đặng Khôi", "Bùi Linh", "Đỗ Minh", "Phan Ngọc",
            "Ngô Oanh", "Dương Phát", "Tăng Quỳnh", "Tô Sơn", "Huỳnh Trang",
            "Đinh Uyên", "Lương Vũ", "Tạ Hoài", "Trương Kim", "Lý Sơn",
        ]) + f" {idx}"
        dob = (base_date + timedelta(days=idx * 10)).date()
        email = f"{student_code.lower()}@student.school.vn"
        phone = f"09{random.randint(10000000, 99999999)}"
        students.append((student_code, full_name, class_name, dob.isoformat(), email, phone))
    cur.executemany(
        "INSERT INTO students(student_code, full_name, class_name, dob, email, phone) VALUES (?,?,?,?,?,?);",
        students,
    )
    cur.execute("SELECT id, student_code FROM students;")
    rows = cur.fetchall()
    for row in rows:
        username = row[1]
        student_users.append((row[0], username, hash_password("student123")))
    cur.executemany(
        "INSERT INTO student_users(student_id, username, password_hash) VALUES (?,?,?);",
        student_users,
    )


def seed_questions(cur: sqlite3.Cursor) -> None:
    if QUIZ_CSV_PATH.exists():
        rows = _read_questions_from_csv(QUIZ_CSV_PATH)
        if rows:
            _bulk_upsert_question_rows(cur, rows)
            return
    questions = []
    base_questions = [
        ("Khái niệm về hệ điều hành là gì?", "Phần mềm hệ thống", "Phần mềm ứng dụng", "Phần cứng", "Cả ba", "A", 1, "Bắt buộc", "dễ", "Manual"),
        ("Thiết bị nào thuộc bộ nhớ ngoài?", "RAM", "ROM", "USB", "Cache", "C", 2, "ôn tập", "dễ", "Manual"),
    ]
    questions.extend(base_questions)

    cur.executemany(
        """
        INSERT INTO questions(
            question_text, option_a, option_b, option_c, option_d,
            correct_option, chapter, question_type, difficulty, source
        ) VALUES (?,?,?,?,?,?,?,?,?,?);
        """,
        questions,
    )


def seed_quizzes(cur: sqlite3.Cursor) -> None:
    cur.execute("SELECT id FROM users ORDER BY id LIMIT 1;")
    user_id = cur.fetchone()[0]
    quizzes = [
        ("Bài kiểm tra chương 1", "Kiểm tra kiến thức cơ bản chương 1", 1, "Bắt buộc", "dễ", 900, user_id, 1),
        ("Ôn tập chương 2", "Luyện tập tổng hợp chương 2", 2, "ôn tập", "trung bình", 900, user_id, 1),
    ]
    cur.executemany(
        """
        INSERT INTO quizzes(name, description, chapter_hint, quiz_type, difficulty_hint,
                            time_limit_seconds, created_by_user_id, is_published)
        VALUES (?,?,?,?,?,?,?,?);
        """,
        quizzes,
    )
    cur.execute("SELECT id, chapter FROM questions LIMIT 40;")
    question_rows = cur.fetchall()
    cur.execute("SELECT id FROM quizzes;")
    quiz_ids = [row[0] for row in cur.fetchall()]
    for quiz_id in quiz_ids:
        random.shuffle(question_rows)
        for order_no, row in enumerate(question_rows[:10], start=1):
            cur.execute(
                "INSERT OR IGNORE INTO quiz_questions(quiz_id, question_id, order_no, points) VALUES (?,?,?,1);",
                (quiz_id, row[0], order_no),
            )


def seed_attempts(cur: sqlite3.Cursor) -> None:
    cur.execute("SELECT id FROM students;")
    student_ids = [row[0] for row in cur.fetchall()]
    cur.execute("SELECT id FROM quizzes;")
    quiz_ids = [row[0] for row in cur.fetchall()]
    if not quiz_ids:
        return
    attempts = []
    answers = []
    now = datetime.utcnow()
    attempt_id = 1
    for student_id in student_ids[:20]:
        quiz_id = random.choice(quiz_ids)
        start_time = now - timedelta(days=random.randint(1, 14), minutes=random.randint(5, 30))
        duration = random.randint(300, 900)
        submitted = start_time + timedelta(seconds=duration)
        cur.execute("SELECT question_id FROM quiz_questions WHERE quiz_id=? ORDER BY order_no;", (quiz_id,))
        selected_questions = [row[0] for row in cur.fetchall()]
        total = len(selected_questions)
        correct_count = 0
        for qid in selected_questions:
            cur.execute("SELECT correct_option FROM questions WHERE id=?;", (qid,))
            correct_option = cur.fetchone()[0]
            chosen = random.choice(["A", "B", "C", "D"])
            is_correct = int(chosen == correct_option)
            correct_count += is_correct
            answers.append((attempt_id, qid, chosen, is_correct, submitted.isoformat()))
        score = round((correct_count / total) * 10, 2) if total else 0
        attempts.append((attempt_id, student_id, quiz_id, start_time.isoformat(), submitted.isoformat(), duration, score, correct_count, total, int(score >= 5)))
        attempt_id += 1
    cur.executemany(
        """
        INSERT INTO quiz_attempts(id, student_id, quiz_id, started_at, submitted_at,
                                  duration_seconds, score, correct_count, total_questions, passed)
        VALUES (?,?,?,?,?,?,?,?,?,?);
        """,
        attempts,
    )
    cur.executemany(
        """
        INSERT INTO attempt_answers(attempt_id, question_id, selected_option, is_correct, answered_at)
        VALUES (?,?,?,?,?);
        """,
        answers,
    )


def seed_attendance(cur: sqlite3.Cursor) -> None:
    cur.execute("SELECT id FROM students;")
    student_ids = [row[0] for row in cur.fetchall()]
    cur.execute("SELECT id FROM users WHERE role='teacher' LIMIT 1;")
    teacher_id = cur.fetchone()[0]
    today = datetime.utcnow().date()
    records = []
    for day_offset in range(1, 15):
        date_value = today - timedelta(days=day_offset)
        for student_id in student_ids:
            status = random.choices(["present", "absent", "excused"], weights=[0.85, 0.1, 0.05])[0]
            note = "" if status == "present" else "Ghi chú"
            records.append((student_id, date_value.isoformat(), status, note, teacher_id))
    cur.executemany(
        """
        INSERT OR IGNORE INTO attendance(student_id, date, status, note, marked_by_user_id)
        VALUES (?,?,?,?,?);
        """,
        records,
    )


def seed_scores(cur: sqlite3.Cursor) -> None:
    cur.execute("SELECT id FROM students;")
    student_ids = [row[0] for row in cur.fetchall()]
    year = "2024-2025"
    records = []
    for student_id in student_ids:
        scores = [round(random.uniform(5, 9), 1) for _ in range(10)]
        records.append((student_id, year, *scores))
    cur.executemany(
        """
        INSERT INTO scores(student_id, school_year,
                           dgtx1_hk1, dgtx2_hk1, dgtx3_hk1, dggk_hk1, dgck_hk1,
                           dgtx1_hk2, dgtx2_hk2, dgtx3_hk2, dggk_hk2, dgck_hk2)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?);
        """,
        records,
    )


# CRUD helper functions -----------------------------------------------------

def fetch_all(query: str, params: Iterable[Any] = ()) -> List[Dict[str, Any]]:
    with get_connection(True) as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]


def fetch_one(query: str, params: Iterable[Any]) -> Optional[Dict[str, Any]]:
    with get_connection(True) as conn:
        row = conn.execute(query, params).fetchone()
        return dict(row) if row else None


def execute(query: str, params: Iterable[Any]) -> int:
    with get_connection() as conn:
        cur = conn.execute(query, params)
        return cur.lastrowid


def execute_many(query: str, param_list: Iterable[Iterable[Any]]) -> None:
    with get_connection() as conn:
        conn.executemany(query, param_list)


# User and authentication helpers ------------------------------------------

def create_user(username: str, password: str, role: str, full_name: str, email: Optional[str] = None) -> int:
    password_hash = hash_password(password)
    return execute(
        "INSERT INTO users(username, password_hash, role, full_name, email) VALUES (?,?,?,?,?);",
        (username, password_hash, role, full_name, email),
    )


def verify_user_credentials(username: str, password: str) -> Optional[Dict[str, Any]]:
    with get_connection(True) as conn:
        row = conn.execute("SELECT * FROM users WHERE username=?;", (username,)).fetchone()
    if row and verify_password(password, row["password_hash"]):
            return dict(row)
    return None


def verify_student_credentials(username: str, password: str) -> Optional[Dict[str, Any]]:
    with get_connection(True) as conn:
        row = conn.execute(
            """
            SELECT su.*, s.full_name, s.class_name
            FROM student_users su
            JOIN students s ON s.id = su.student_id
            WHERE su.username=?;
            """,
            (username,),
        ).fetchone()
    if row and verify_password(password, row["password_hash"]):
            return dict(row)
    return None


# Student management --------------------------------------------------------

def list_students(class_filter: Optional[str] = None) -> List[Dict[str, Any]]:
    if class_filter:
        return fetch_all(
            "SELECT * FROM students WHERE class_name=? ORDER BY full_name;",
            (class_filter,),
        )
    return fetch_all("SELECT * FROM students ORDER BY class_name, full_name;")


def add_student(student: Dict[str, Any]) -> int:
    student_id = execute(
        "INSERT INTO students(student_code, full_name, class_name, dob, email, phone, is_active) VALUES (?,?,?,?,?,?,?);",
        (
            student["student_code"],
            student["full_name"],
            student["class_name"],
            student.get("dob"),
            student.get("email"),
            student.get("phone"),
            student.get("is_active", 1),
        ),
    )
    execute(
        "INSERT OR REPLACE INTO student_users(student_id, username, password_hash) VALUES (?,?,?);",
        (
            student_id,
            student.get("username", student["student_code"]),
            hash_password(student.get("password", "student123")),
        ),
    )
    return student_id


def update_student(student_id: int, updates: Dict[str, Any]) -> None:
    fields = [
        ("student_code", updates.get("student_code")),
        ("full_name", updates.get("full_name")),
        ("class_name", updates.get("class_name")),
        ("dob", updates.get("dob")),
        ("email", updates.get("email")),
        ("phone", updates.get("phone")),
        ("is_active", updates.get("is_active")),
    ]
    set_clause = ",".join(f"{field}=?" for field, value in fields if value is not None)
    params = [value for _, value in fields if value is not None]
    if not set_clause:
        return
    params.append(student_id)
    execute(f"UPDATE students SET {set_clause} WHERE id=?;", params)


def delete_student(student_id: int) -> None:
    execute("DELETE FROM students WHERE id=?;", (student_id,))


# Question and quiz management ---------------------------------------------

def list_questions(chapter: Optional[int] = None, question_type: Optional[str] = None) -> List[Dict[str, Any]]:
    conditions: List[str] = []
    params: List[Any] = []
    if chapter:
        conditions.append("chapter=?")
        params.append(chapter)
    if question_type:
        conditions.append("question_type=?")
        params.append(question_type)
    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    return fetch_all(f"SELECT * FROM questions {where_clause} ORDER BY created_at DESC;", params)


def import_questions_from_csv(csv_path: Path) -> int:
    rows = _read_questions_from_csv(csv_path)
    if not rows:
        return 0
    with get_connection() as conn:
        cur = conn.cursor()
        inserted, updated = _bulk_upsert_question_rows(cur, rows)
    return inserted + updated


def import_scores_from_csv(csv_path: Path, school_year: Optional[str] = None, class_name: Optional[str] = None) -> Dict[str, Any]:
    rows = _read_scores_from_csv(csv_path)
    prepared = _prepare_score_import(rows, school_year, class_name)
    updated = _apply_score_updates(prepared["updates"])
    return {
        "updated": updated,
        "missing": prepared["missing"],
        "skipped": prepared["skipped"],
        "errors": prepared["errors"],
    }


def prepare_scores_from_bytes(content: bytes, school_year: Optional[str] = None, class_name: Optional[str] = None) -> Dict[str, Any]:
    rows = _read_scores_from_bytes(content)
    return _prepare_score_import(rows, school_year, class_name)


def apply_score_import(prepared: Dict[str, Any]) -> Dict[str, Any]:
    updated = _apply_score_updates(prepared.get("updates", []))
    return {
        "updated": updated,
        "missing": prepared.get("missing", []),
        "skipped": prepared.get("skipped", []),
        "errors": prepared.get("errors", []),
    }


def create_quiz(data: Dict[str, Any], question_ids: List[int]) -> int:
    quiz_id = execute(
        """
        INSERT INTO quizzes(name, description, chapter_hint, quiz_type, difficulty_hint,
                            time_limit_seconds, created_by_user_id, is_published)
        VALUES (?,?,?,?,?,?,?,?);
        """,
        (
            data["name"],
            data.get("description"),
            data.get("chapter_hint"),
            data.get("quiz_type"),
            data.get("difficulty_hint"),
            data.get("time_limit_seconds"),
            data["created_by_user_id"],
            data.get("is_published", 0),
        ),
    )
    mapping = [
        (quiz_id, question_id, idx + 1, 1)
        for idx, question_id in enumerate(question_ids)
    ]
    execute_many(
        "INSERT INTO quiz_questions(quiz_id, question_id, order_no, points) VALUES (?,?,?,?);",
        mapping,
    )
    return quiz_id


def record_quiz_attempt(student_id: int, quiz_id: int, answers: Dict[int, str], duration_seconds: int) -> int:
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT question_id, points FROM quiz_questions WHERE quiz_id=? ORDER BY order_no;", (quiz_id,))
        questions = cur.fetchall()
        total_questions = len(questions)
        correct_count = 0
        total_score = 0.0
        answer_rows = []
        for row in questions:
            qid = row[0]
            cur.execute("SELECT correct_option FROM questions WHERE id=?;", (qid,))
            correct_option = cur.fetchone()[0]
            selected = answers.get(qid, "")
            is_correct = int(selected.upper() == correct_option)
            if is_correct:
                correct_count += 1
                total_score += row[1]
            answer_rows.append((qid, selected.upper() or None, is_correct))
        score_10_scale = round((correct_count / total_questions) * 10, 2) if total_questions else 0
        started_at = datetime.utcnow() - timedelta(seconds=duration_seconds)
        cur.execute(
            """
            INSERT INTO quiz_attempts(student_id, quiz_id, started_at, submitted_at,
                                      duration_seconds, score, correct_count, total_questions, passed)
            VALUES (?,?,?,?,?,?,?,?,?);
            """,
            (
                student_id,
                quiz_id,
                started_at.isoformat(),
                datetime.utcnow().isoformat(),
                duration_seconds,
                score_10_scale,
                correct_count,
                total_questions,
                int(score_10_scale >= 5),
            ),
        )
        attempt_id = cur.lastrowid
        for qid, selected, is_correct in answer_rows:
            cur.execute(
                "INSERT INTO attempt_answers(attempt_id, question_id, selected_option, is_correct) VALUES (?,?,?,?);",
                (attempt_id, qid, selected, is_correct),
            )
        return attempt_id


# Quiz helpers --------------------------------------------------------------

def list_quizzes(published_only: bool = False) -> List[Dict[str, Any]]:
    query = "SELECT * FROM quizzes"
    params: List[Any] = []
    if published_only:
        query += " WHERE is_published=1"
    query += " ORDER BY created_at DESC"
    return fetch_all(query, params)


def get_quiz(quiz_id: int) -> Optional[Dict[str, Any]]:
    return fetch_one("SELECT * FROM quizzes WHERE id=?;", (quiz_id,))


def get_quiz_questions(quiz_id: int) -> List[Dict[str, Any]]:
    return fetch_all(
        """
        SELECT qq.order_no, qq.points, q.*
        FROM quiz_questions qq
        JOIN questions q ON q.id = qq.question_id
        WHERE qq.quiz_id=?
        ORDER BY qq.order_no;
        """,
        (quiz_id,),
    )


def student_attempts(student_id: int) -> List[Dict[str, Any]]:
    return fetch_all(
        """
        SELECT qa.*, q.name
        FROM quiz_attempts qa
        JOIN quizzes q ON q.id = qa.quiz_id
        WHERE qa.student_id=?
        ORDER BY qa.submitted_at DESC;
        """,
        (student_id,),
    )


# Attendance ----------------------------------------------------------------

def upsert_attendance(records: List[Dict[str, Any]]) -> None:
    with get_connection() as conn:
        cur = conn.cursor()
        for record in records:
            cur.execute(
                """
                INSERT INTO attendance(student_id, date, status, note, marked_by_user_id)
                VALUES (?,?,?,?,?)
                ON CONFLICT(student_id, date) DO UPDATE SET
                    status=excluded.status,
                    note=excluded.note,
                    marked_by_user_id=excluded.marked_by_user_id,
                    created_at=CURRENT_TIMESTAMP;
                """,
                (
                    record["student_id"],
                    record["date"],
                    record["status"],
                    record.get("note", ""),
                    record.get("marked_by_user_id"),
                ),
            )


def list_attendance(start_date: str, end_date: str, class_filter: Optional[str] = None) -> List[Dict[str, Any]]:
    query = [
        """
        SELECT a.*, s.full_name, s.class_name
        FROM attendance a
        JOIN students s ON s.id = a.student_id
        WHERE date BETWEEN ? AND ?
        """
    ]
    params: List[Any] = [start_date, end_date]
    if class_filter:
        query.append("AND s.class_name=?")
        params.append(class_filter)
    query.append("ORDER BY a.date DESC, s.class_name, s.full_name;")
    return fetch_all(" ".join(query), params)


def submit_attendance_request(student_id: int, start_date: str, end_date: str, reason: str, attachment_path: Optional[str] = None) -> int:
    return execute(
        """
        INSERT INTO attendance_requests(student_id, start_date, end_date, reason, status, attachment_path)
        VALUES (?,?,?,?, 'pending', ?);
        """,
        (student_id, start_date, end_date, reason, attachment_path),
    )


def list_attendance_requests(status: Optional[str] = None) -> List[Dict[str, Any]]:
    query = [
        """
        SELECT ar.*, s.full_name, s.class_name
        FROM attendance_requests ar
        JOIN students s ON s.id = ar.student_id
        """
    ]
    params: List[Any] = []
    if status:
        query.append("WHERE ar.status=?")
        params.append(status)
    query.append("ORDER BY ar.created_at DESC;")
    return fetch_all(" ".join(query), params)


def update_attendance_request(request_id: int, status: str, reviewer_user_id: Optional[int]) -> None:
    execute(
        """
        UPDATE attendance_requests
        SET status=?, reviewer_user_id=?, reviewed_at=CURRENT_TIMESTAMP
        WHERE id=?;
        """,
        (status, reviewer_user_id, request_id),
    )


# Scores --------------------------------------------------------------------

def upsert_score(student_id: int, school_year: str, data: Dict[str, Any]) -> None:
    values = [data.get(field) for field in _SCORE_FIELDS]
    execute(
        """
        INSERT INTO scores(student_id, school_year,
            dgtx1_hk1, dgtx2_hk1, dgtx3_hk1, dggk_hk1, dgck_hk1,
            dgtx1_hk2, dgtx2_hk2, dgtx3_hk2, dggk_hk2, dgck_hk2)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(student_id, school_year) DO UPDATE SET
            dgtx1_hk1=excluded.dgtx1_hk1,
            dgtx2_hk1=excluded.dgtx2_hk1,
            dgtx3_hk1=excluded.dgtx3_hk1,
            dggk_hk1=excluded.dggk_hk1,
            dgck_hk1=excluded.dgck_hk1,
            dgtx1_hk2=excluded.dgtx1_hk2,
            dgtx2_hk2=excluded.dgtx2_hk2,
            dgtx3_hk2=excluded.dgtx3_hk2,
            dggk_hk2=excluded.dggk_hk2,
            dgck_hk2=excluded.dgck_hk2;
        """,
        (student_id, school_year, *values),
    )


def list_scores(class_filter: Optional[str] = None, school_year: Optional[str] = None) -> List[Dict[str, Any]]:
    query = [
        """
        SELECT sc.*, st.full_name, st.class_name
        FROM scores sc
        JOIN students st ON st.id = sc.student_id
        WHERE 1=1
        """
    ]
    params: List[Any] = []
    if class_filter:
        query.append("AND st.class_name=?")
        params.append(class_filter)
    if school_year:
        query.append("AND sc.school_year=?")
        params.append(school_year)
    query.append("ORDER BY st.class_name, st.full_name;")
    return fetch_all(" ".join(query), params)


def get_student_score(student_id: int, school_year: str) -> Optional[Dict[str, Any]]:
    return fetch_one(
        """
        SELECT sc.*, st.full_name, st.class_name
        FROM scores sc
        JOIN students st ON st.id = sc.student_id
        WHERE student_id=? AND school_year=?;
        """,
        (student_id, school_year),
    )


# Analytics -----------------------------------------------------------------

def quiz_performance_summary() -> List[Dict[str, Any]]:
    return fetch_all(
        """
        SELECT q.chapter, q.question_type,
               AVG(CASE WHEN aa.is_correct THEN 1.0 ELSE 0.0 END) AS accuracy,
               COUNT(DISTINCT qa.id) AS attempts
        FROM attempt_answers aa
        JOIN questions q ON q.id = aa.question_id
        JOIN quiz_attempts qa ON qa.id = aa.attempt_id
        GROUP BY q.chapter, q.question_type
        ORDER BY q.chapter;
        """
    )


def attendance_summary() -> List[Dict[str, Any]]:
    return fetch_all(
        """
        SELECT date,
               SUM(CASE WHEN status='present' THEN 1 ELSE 0 END) AS present,
               SUM(CASE WHEN status='absent' THEN 1 ELSE 0 END) AS absent,
               SUM(CASE WHEN status='excused' THEN 1 ELSE 0 END) AS excused
        FROM attendance
        GROUP BY date
        ORDER BY date;
        """
    )


def class_comparison_summary() -> List[Dict[str, Any]]:
    return fetch_all(
        """
        SELECT st.class_name,
               AVG(sc.dgck_hk1) AS avg_ck1,
               AVG(sc.dgck_hk2) AS avg_ck2
        FROM scores sc
        JOIN students st ON st.id = sc.student_id
        GROUP BY st.class_name;
        """
    )


def leaderboard(limit: int = 10) -> List[Dict[str, Any]]:
    return fetch_all(
        """
        SELECT st.full_name, st.class_name,
               AVG(qa.score) AS avg_score
        FROM quiz_attempts qa
        JOIN students st ON st.id = qa.student_id
        GROUP BY st.id
        ORDER BY avg_score DESC
        LIMIT ?;
        """,
        (limit,),
    )
