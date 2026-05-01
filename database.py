import sqlite3
import config


def get_conn():
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_conn()
    c = conn.cursor()

    # Пользователи
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id        INTEGER PRIMARY KEY,
            username       TEXT,
            first_name     TEXT,
            author_channel TEXT,
            reveal_credits INTEGER DEFAULT 0,
            created_at     DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Вопросы
    c.execute("""
        CREATE TABLE IF NOT EXISTS questions (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            author_id      INTEGER NOT NULL,
            asker_id       INTEGER NOT NULL,
            text           TEXT NOT NULL,
            msg_id         INTEGER,
            chat_id        INTEGER,
            answer         TEXT,
            answer_msg_id  INTEGER,
            answer_chat_id INTEGER,
            status         TEXT DEFAULT 'pending',
            created_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
            answered_at    DATETIME,
            FOREIGN KEY (author_id) REFERENCES users(user_id),
            FOREIGN KEY (asker_id)  REFERENCES users(user_id)
        )
    """)

    # Миграции для существующих БД
    migrations = [
        ("users",     "author_channel",  "TEXT"),
        ("users",     "reveal_credits",  "INTEGER DEFAULT 0"),
        ("questions", "msg_id",          "INTEGER"),
        ("questions", "chat_id",         "INTEGER"),
        ("questions", "answer_msg_id",   "INTEGER"),
        ("questions", "answer_chat_id",  "INTEGER"),
    ]
    for table, col, coltype in migrations:
        try:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {coltype}")
        except Exception:
            pass

    conn.commit()
    conn.close()


# ─── Users ───────────────────────────────────────────────────────────────

def upsert_user(user_id: int, username: str | None, first_name: str | None):
    conn = get_conn()
    conn.execute("""
        INSERT INTO users (user_id, username, first_name)
        VALUES (?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            username   = excluded.username,
            first_name = excluded.first_name
    """, (user_id, username, first_name))
    conn.commit()
    conn.close()


def get_user(user_id: int):
    conn = get_conn()
    row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return row


# ─── Author channel ───────────────────────────────────────────────────────

def set_author_channel(user_id: int, channel: str):
    conn = get_conn()
    conn.execute("""
        UPDATE users SET author_channel = ? WHERE user_id = ?
    """, (channel, user_id))
    conn.commit()
    conn.close()


def get_author_channel(user_id: int) -> str | None:
    conn = get_conn()
    row = conn.execute("SELECT author_channel FROM users WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return row["author_channel"] if row else None


def remove_author_channel(user_id: int):
    conn = get_conn()
    conn.execute("UPDATE users SET author_channel = NULL WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()


# ─── Reveal credits ──────────────────────────────────────────────────────

def get_reveal_credits(user_id: int) -> int:
    conn = get_conn()
    row = conn.execute("SELECT reveal_credits FROM users WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return (row["reveal_credits"] or 0) if row else 0


def add_reveal_credits(user_id: int, amount: int):
    conn = get_conn()
    conn.execute("""
        UPDATE users SET reveal_credits = COALESCE(reveal_credits, 0) + ? WHERE user_id = ?
    """, (amount, user_id))
    conn.commit()
    conn.close()


def spend_reveal_credit(user_id: int) -> bool:
    """Списывает 1 кредит. Возвращает True если успешно."""
    conn = get_conn()
    row = conn.execute("SELECT reveal_credits FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if not row or (row["reveal_credits"] or 0) < 1:
        conn.close()
        return False
    conn.execute("""
        UPDATE users SET reveal_credits = reveal_credits - 1 WHERE user_id = ?
    """, (user_id,))
    conn.commit()
    conn.close()
    return True


# ─── Questions ────────────────────────────────────────────────────────────

def add_question(author_id: int, asker_id: int, text: str,
                 msg_id: int = None, chat_id: int = None) -> int:
    conn = get_conn()
    cur = conn.execute("""
        INSERT INTO questions (author_id, asker_id, text, msg_id, chat_id)
        VALUES (?, ?, ?, ?, ?)
    """, (author_id, asker_id, text, msg_id, chat_id))
    q_id = cur.lastrowid
    conn.commit()
    conn.close()
    return q_id


def get_question(q_id: int):
    conn = get_conn()
    row = conn.execute("SELECT * FROM questions WHERE id = ?", (q_id,)).fetchone()
    conn.close()
    return row


def save_answer(q_id: int, answer: str, answer_msg_id: int = None, answer_chat_id: int = None):
    conn = get_conn()
    conn.execute("""
        UPDATE questions
        SET answer = ?, answer_msg_id = ?, answer_chat_id = ?,
            status = 'answered', answered_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (answer, answer_msg_id, answer_chat_id, q_id))
    conn.commit()
    conn.close()


def get_pending_questions(author_id: int):
    conn = get_conn()
    rows = conn.execute("""
        SELECT * FROM questions
        WHERE author_id = ? AND status = 'pending'
        ORDER BY created_at ASC
    """, (author_id,)).fetchall()
    conn.close()
    return rows