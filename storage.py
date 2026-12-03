"""SQLite storage for channels, webhooks, personas and custom lines."""
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS channels(
    channel_id    INTEGER PRIMARY KEY,
    guild_id      INTEGER NOT NULL,
    webhook_id    INTEGER,
    webhook_token TEXT,
    enabled       INTEGER NOT NULL DEFAULT 1,
    preset        TEXT    NOT NULL DEFAULT 'off_topic',
    topic         TEXT,
    language      TEXT    NOT NULL DEFAULT 'English',
    min_delay     INTEGER NOT NULL DEFAULT 45,
    max_delay     INTEGER NOT NULL DEFAULT 180,
    reply_chance  REAL    NOT NULL DEFAULT 0.7,
    typing        INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS personas(
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id    INTEGER NOT NULL,
    name        TEXT    NOT NULL,
    avatar_url  TEXT,
    personality TEXT    NOT NULL,
    UNIQUE(guild_id, name)
);
CREATE TABLE IF NOT EXISTS custom_lines(
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    channel_id INTEGER NOT NULL,
    text       TEXT    NOT NULL
);
"""

CHANNEL_SETTINGS = {
    "preset", "topic", "language", "min_delay", "max_delay",
    "reply_chance", "typing", "enabled",
}


class Store:
    def __init__(self, path: str = "chatter.db"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript(SCHEMA)
            self.db.commit()

    def _exec(self, sql: str, args: tuple = ()):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    def _all(self, sql: str, args: tuple = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def _one(self, sql: str, args: tuple = ()) -> dict | None:
        rows = self._all(sql, args)
        return rows[0] if rows else None

    # ---- channels ----
    def enable_channel(self, channel_id: int, guild_id: int):
        self._exec(
            "INSERT INTO channels(channel_id, guild_id, enabled) VALUES(?,?,1) "
            "ON CONFLICT(channel_id) DO UPDATE SET enabled=1",
            (channel_id, guild_id),
        )

    def get_channel(self, channel_id: int) -> dict | None:
        return self._one("SELECT * FROM channels WHERE channel_id=?", (channel_id,))

    def enabled_channels(self) -> list[dict]:
        return self._all("SELECT * FROM channels WHERE enabled=1")

    def guild_channels(self, guild_id: int) -> list[dict]:
        return self._all("SELECT * FROM channels WHERE guild_id=?", (guild_id,))

    def update_channel(self, channel_id: int, **fields):
        bad = set(fields) - CHANNEL_SETTINGS
        if bad:
            raise ValueError(f"Unknown settings: {bad}")
        cols = ", ".join(f"{k}=?" for k in fields)
        self._exec(f"UPDATE channels SET {cols} WHERE channel_id=?", (*fields.values(), channel_id))

    def set_webhook(self, channel_id: int, webhook_id: int | None, token: str | None):
        self._exec(
            "UPDATE channels SET webhook_id=?, webhook_token=? WHERE channel_id=?",
            (webhook_id, token, channel_id),
        )

    # ---- personas ----
    def personas(self, guild_id: int) -> list[dict]:
        return self._all("SELECT * FROM personas WHERE guild_id=? ORDER BY id", (guild_id,))

    def add_persona(self, guild_id: int, name: str, personality: str, avatar_url: str | None = None):
        self._exec(
            "INSERT INTO personas(guild_id, name, personality, avatar_url) VALUES(?,?,?,?) "
            "ON CONFLICT(guild_id, name) DO UPDATE SET personality=excluded.personality, "
            "avatar_url=excluded.avatar_url",
            (guild_id, name, personality, avatar_url),
        )

    def set_avatar(self, persona_id: int, url: str | None):
        self._exec("UPDATE personas SET avatar_url=? WHERE id=?", (url, persona_id))

    def remove_persona(self, guild_id: int, name: str) -> bool:
        cur = self._exec(
            "DELETE FROM personas WHERE guild_id=? AND lower(name)=lower(?)", (guild_id, name)
        )
        return cur.rowcount > 0

    def clear_personas(self, guild_id: int):
        self._exec("DELETE FROM personas WHERE guild_id=?", (guild_id,))

    # ---- custom lines ----
    def custom_lines(self, channel_id: int) -> list[str]:
        return [r["text"] for r in self._all(
            "SELECT text FROM custom_lines WHERE channel_id=? ORDER BY id", (channel_id,))]

    def add_line(self, channel_id: int, text: str):
        self._exec("INSERT INTO custom_lines(channel_id, text) VALUES(?,?)", (channel_id, text))

    def clear_lines(self, channel_id: int):
        self._exec("DELETE FROM custom_lines WHERE channel_id=?", (channel_id,))
