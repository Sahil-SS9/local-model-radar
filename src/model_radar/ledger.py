"""SQLite ledger of everything the radar has seen, sorted, been sent or been told."""
import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
  key TEXT PRIMARY KEY, kind TEXT, source TEXT, title TEXT, url TEXT, author TEXT, created_at TEXT,
  first_seen REAL NOT NULL, last_seen REAL NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS dispositions (
  key TEXT PRIMARY KEY, disposition TEXT NOT NULL, result TEXT NOT NULL, sorted_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS forwards (
  id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT NOT NULL, key TEXT, note TEXT, at REAL NOT NULL,
  caught INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS marks (key TEXT NOT NULL, verdict TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS suggestions (
  opportunity TEXT NOT NULL, fingerprint TEXT NOT NULL, issued_at REAL NOT NULL, category TEXT NOT NULL,
  rep_key TEXT NOT NULL, legacy INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (opportunity, fingerprint));
"""


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self):
        self.db.close()

    def upsert_item(self, item, now):
        """Insert a new item (returns True) or record another sighting of a known one (returns False)."""
        key = item["key"]
        row = self.db.execute("SELECT data FROM items WHERE key=?", (key,)).fetchone()
        if row is None:
            data = dict(item, seen_via=[item.get("source")] if item.get("source") else [])
            self.db.execute(
                "INSERT INTO items(key,kind,source,title,url,author,created_at,first_seen,last_seen,data) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (key, item.get("kind"), item.get("source"), item.get("title"), item.get("url"), item.get("author"),
                 item.get("created_at"), now, now, json.dumps(data, sort_keys=True)))
            self.db.commit()
            return True
        old = json.loads(row["data"])
        via = sorted({v for v in list(old.get("seen_via") or []) + [item.get("source")] if v})
        if item.get("kind") == "model" and old.get("kind") != "model":
            old = dict(item)  # a full model record replaces a bare pointer (e.g. an X link)
        elif item.get("kind") == "model":
            for k in ("likes", "downloads"):  # traction moves: keep the latest sighting
                if item.get(k) is not None:
                    old[k] = item[k]
        old["seen_via"] = via
        self.db.execute("UPDATE items SET last_seen=?, kind=?, title=?, data=? WHERE key=?",
                        (now, old.get("kind"), old.get("title"), json.dumps(old, sort_keys=True), key))
        self.db.commit()
        return False

    def first_seen(self, key):
        row = self.db.execute("SELECT first_seen FROM items WHERE key=?", (key,)).fetchone()
        return None if row is None else row["first_seen"]

    def get_item(self, key):
        row = self.db.execute("SELECT data FROM items WHERE key=?", (key,)).fetchone()
        return None if row is None else json.loads(row["data"])

    def items_of_kinds(self, kinds):
        marks = ",".join("?" for _ in kinds)
        rows = self.db.execute(f"SELECT data FROM items WHERE kind IN ({marks})", tuple(kinds)).fetchall()
        return [json.loads(r["data"]) for r in rows]

    def set_disposition(self, key, result, now):
        self.db.execute("INSERT OR REPLACE INTO dispositions(key,disposition,result,sorted_at) VALUES (?,?,?,?)",
                        (key, result["disposition"], json.dumps(result, sort_keys=True), now))
        self.db.commit()

    def get_disposition(self, key):
        row = self.db.execute("SELECT result FROM dispositions WHERE key=?", (key,)).fetchone()
        return None if row is None else json.loads(row["result"])

    def count_dispositions_since(self, disposition, since_ts):
        row = self.db.execute("SELECT COUNT(*) AS n FROM dispositions WHERE disposition=? AND sorted_at>=?",
                              (disposition, since_ts)).fetchone()
        return row["n"]

    def add_forward(self, url, key, note, at, caught):
        self.db.execute("INSERT INTO forwards(url,key,note,at,caught) VALUES (?,?,?,?,?)",
                        (url, key, note, at, 1 if caught else 0))
        self.db.commit()

    def forwards(self):
        rows = self.db.execute("SELECT url,key,note,at,caught FROM forwards ORDER BY id").fetchall()
        return [dict(r, caught=bool(r["caught"])) for r in rows]

    def mark(self, key, verdict, at):
        self.db.execute("INSERT INTO marks(key,verdict,at) VALUES (?,?,?)", (key, verdict, at))
        self.db.commit()

    def marks(self):
        return [dict(r) for r in self.db.execute("SELECT key,verdict,at FROM marks ORDER BY rowid").fetchall()]

    def add_suggestion(self, opportunity, fingerprint, issued_at, category, rep_key, legacy=False):
        """Record a genuinely issued suggestion. Uniqueness on (opportunity, fingerprint): returns True if new."""
        try:
            self.db.execute("INSERT INTO suggestions(opportunity,fingerprint,issued_at,category,rep_key,legacy) "
                            "VALUES (?,?,?,?,?,?)",
                            (opportunity, fingerprint, issued_at, category, rep_key, 1 if legacy else 0))
            self.db.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def suggestions_since(self, since_ts, now_ts=None):
        sql = "SELECT opportunity,fingerprint,issued_at,category,rep_key,legacy FROM suggestions WHERE issued_at>?"
        args = [since_ts]
        if now_ts is not None:
            sql += " AND issued_at<=?"
            args.append(now_ts)
        return [dict(r) for r in self.db.execute(sql + " ORDER BY issued_at", tuple(args)).fetchall()]

    def commit_run(self, decisions, issued, now_ts, last_run=None, meta=None):
        """R1 review fix 4: the publication boundary — suggestions, final dispositions and meta in ONE
        transaction, called only after the outputs have been rendered, validated and written."""
        with self.db:
            for c in issued:
                try:
                    self.db.execute(
                        "INSERT INTO suggestions(opportunity,fingerprint,issued_at,category,rep_key,legacy) "
                        "VALUES (?,?,?,?,?,0)",
                        (c["opportunity"], c["fingerprint"], now_ts, c["category"], c["key"]))
                except sqlite3.IntegrityError:
                    pass
            for d in decisions:
                res = d["result"]
                self.db.execute("INSERT OR REPLACE INTO dispositions(key,disposition,result,sorted_at) "
                                "VALUES (?,?,?,?)",
                                (d["key"], res["disposition"], json.dumps(res, sort_keys=True), now_ts))
            for k, v in (meta or {}).items():
                self.db.execute("INSERT OR REPLACE INTO meta(k,v) VALUES (?,?)", (k, v))
            if last_run is not None:
                self.db.execute("INSERT OR REPLACE INTO meta(k,v) VALUES ('last_run', ?)", (last_run,))

    def suggestions(self):
        return [dict(r) for r in self.db.execute(
            "SELECT opportunity,fingerprint,issued_at,category,rep_key,legacy FROM suggestions ORDER BY issued_at"
        ).fetchall()]

    def dispositions_all(self):
        rows = self.db.execute("SELECT key,disposition,sorted_at FROM dispositions").fetchall()
        return [dict(r) for r in rows]

    def meta_get(self, k, default=None):
        row = self.db.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return default if row is None else row["v"]

    def meta_set(self, k, v):
        self.db.execute("INSERT OR REPLACE INTO meta(k,v) VALUES (?,?)", (k, v))
        self.db.commit()
