"""Local accounts and revocable server-side sessions."""
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator

COOKIE_NAME = "decisiontrail_session"
SESSION_SECONDS = 12 * 60 * 60
ITERATIONS = 600_000


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password):
    salt = secrets.token_bytes(32)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${key.hex()}"


def password_matches(password, encoded):
    try:
        algorithm, iterations, salt, expected = encoded.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations))
        return hmac.compare_digest(actual.hex(), expected)
    except (ValueError, TypeError):
        return False


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value):
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address")
        return value


class Registration(Credentials):
    name: str = Field(min_length=1, max_length=80)
    setup_code: str = Field(default="", max_length=200)

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        if not value.strip():
            raise ValueError("Enter your name")
        return value.strip()

    @field_validator("password")
    @classmethod
    def valid_password(cls, value):
        if len(value) < 12:
            raise ValueError("Use at least 12 characters for your password")
        return value


class Auth:
    def __init__(self, store):
        self.store = store
        self.setup_path = store.path.parent / "owner-setup-code.txt"
        # Equal work for valid-format unknown-account login attempts.
        self.dummy_hash = password_hash(secrets.token_urlsafe(32))
        with store.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL, created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL,
                    expires_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS auth_limits (
                    bucket TEXT PRIMARY KEY, count INTEGER NOT NULL, window_start INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS auth_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
                if not db.execute("SELECT 1 FROM auth_settings WHERE key='setup_hash'").fetchone():
                    code = secrets.token_urlsafe(24)
                    self.setup_path.write_text(code, encoding="utf-8")
                    db.execute("INSERT INTO auth_settings VALUES ('setup_hash',?)", (digest(code),))

    def setup_required(self):
        with self.store.connection() as db:
            return db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0

    def throttle(self, key, limit=20, window=900):
        current = int(time.time())
        bucket = digest(key)
        blocked = False
        with self.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM auth_limits WHERE window_start<?", (current - 86400,))
            row = db.execute("SELECT * FROM auth_limits WHERE bucket=?", (bucket,)).fetchone()
            if not row or current - row["window_start"] >= window:
                db.execute("INSERT OR REPLACE INTO auth_limits VALUES (?,1,?)", (bucket, current))
            elif row["count"] >= limit:
                blocked = True
            else:
                db.execute("UPDATE auth_limits SET count=count+1 WHERE bucket=?", (bucket,))
        if blocked:
            raise HTTPException(429, "Too many attempts. Please try again in 15 minutes.", headers={"Retry-After": str(window)})

    @staticmethod
    def public_user(row):
        return {key: row[key] for key in ("id", "name", "email")}

    def register(self, data):
        encoded = password_hash(data.password)
        user_id = str(uuid4())
        first = False
        try:
            with self.store.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                first = db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
                if first:
                    setup = db.execute("SELECT value FROM auth_settings WHERE key='setup_hash'").fetchone()
                    if not setup or not hmac.compare_digest(digest(data.setup_code.strip()), setup[0]):
                        raise HTTPException(403, "Enter the setup code from this installation to create the first account.")
                db.execute("INSERT INTO users VALUES (?,?,?,?,?)", (user_id, data.name, data.email, encoded, int(time.time())))
                if first:
                    # The setup-code holder is the only account allowed to adopt legacy data.
                    db.execute("UPDATE meetings SET owner_id=? WHERE owner_id IS NULL", (user_id,))
                    db.execute("DELETE FROM auth_settings WHERE key='setup_hash'")
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Unable to create an account with these details. Try signing in.")
        if first:
            self.setup_path.unlink(missing_ok=True)
        return {"id": user_id, "name": data.name, "email": data.email}

    def login(self, data):
        with self.store.connection() as db:
            row = db.execute("SELECT * FROM users WHERE email=?", (data.email,)).fetchone()
        valid = password_matches(data.password, row["password_hash"] if row else self.dummy_hash)
        if not row or not valid:
            raise HTTPException(401, "Email or password is incorrect.")
        return self.public_user(row)

    def new_session(self, user_id, previous=None):
        token = secrets.token_urlsafe(32)
        with self.store.connection() as db:
            db.execute("DELETE FROM sessions WHERE expires_at<=?", (int(time.time()),))
            if previous:
                db.execute("DELETE FROM sessions WHERE token_hash=?", (digest(previous),))
            db.execute("INSERT INTO sessions VALUES (?,?,?)", (digest(token), user_id, int(time.time()) + SESSION_SECONDS))
        return token

    def current_user(self, token):
        if not token or len(token) > 200:
            return None
        with self.store.connection() as db:
            row = db.execute("SELECT u.id,u.name,u.email FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token_hash=? AND s.expires_at>?", (digest(token), int(time.time()))).fetchone()
        return self.public_user(row) if row else None

    def logout(self, token):
        if token:
            with self.store.connection() as db:
                db.execute("DELETE FROM sessions WHERE token_hash=?", (digest(token),))
