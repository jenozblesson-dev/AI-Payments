"""The record: one entry for each step. Entries can only be added, and each one is linked to the one before it.

An entry is saved together with the step itself, so a step is never recorded twice or forgotten.

The database keeps the last number that was given, so a gap at the end is noticed too, also after the next entry.
A limit: this number is in the same file. Somebody who deletes the last entries and also sets this number back leaves no trace.
"""
import hashlib
import json

from app.rules import DOCUMENTS

FIRST = "0" * 64
FIELDS = ("at", "who", "what", "item", "client_id", "details", "documents", "before")
TABLES = (
    f"CREATE TABLE IF NOT EXISTS record (row INTEGER PRIMARY KEY AUTOINCREMENT, {', '.join(f'{field} TEXT' for field in FIELDS)}, code TEXT NOT NULL UNIQUE)",
    "CREATE TRIGGER IF NOT EXISTS record_no_change BEFORE UPDATE ON record BEGIN SELECT RAISE(ABORT, 'an entry cannot be changed'); END",
    "CREATE TRIGGER IF NOT EXISTS record_no_delete BEFORE DELETE ON record BEGIN SELECT RAISE(ABORT, 'an entry cannot be deleted'); END",
)
CODE = "The tool"


def _code(entry):
    return hashlib.sha256(json.dumps([entry[field] for field in FIELDS], ensure_ascii=False).encode()).hexdigest()


class Record:
    def __init__(self, database):
        self.database = database
        database.make(*TABLES)

    def add(self, db, at, who, what, item="", client_id="", **details):
        """db is the change that also saves the step. Never give a full account number to this function."""
        last = db.execute("SELECT code FROM record ORDER BY row DESC LIMIT 1").fetchone()
        entry = {"at": f"{at:%Y-%m-%d %H:%M}", "who": who, "what": what, "item": item, "client_id": client_id or "",
                 "details": json.dumps(details, ensure_ascii=False, default=str), "documents": json.dumps(DOCUMENTS), "before": last[0] if last else FIRST}
        db.execute(f"INSERT INTO record ({', '.join(FIELDS)}, code) VALUES ({', '.join('?' * (len(FIELDS) + 1))})", [*entry.values(), _code(entry)])

    def entries(self, item=None, what=None):
        rows = self.database.rows("SELECT * FROM record WHERE (? IS NULL OR item = ?) AND (? IS NULL OR what = ?) ORDER BY row", [item, item, what, what])
        return [row | {"details": json.loads(row["details"])} for row in rows]

    def search(self, about, who, day, most, start):
        """The newest first, and how many there are. "About" is a whole number of a payment, client, list, difference or bank line, also inside the facts of an entry."""
        about = about.upper()
        where = "(? = '' OR item = ? OR client_id = ? OR instr(details, ?) > 0) AND (? = '' OR who = ?) AND (? = '' OR substr(at, 1, 10) = ?)"
        values = [about, about, about, json.dumps(about), who, who, day, day]
        total = self.database.rows(f"SELECT COUNT(*) AS number FROM record WHERE {where}", values)[0]["number"]
        rows = self.database.rows(f"SELECT * FROM record WHERE {where} ORDER BY row DESC LIMIT ? OFFSET ?", [*values, most, start])
        return [row | {"details": json.loads(row["details"])} for row in rows], total

    def people(self):
        return [row["who"] for row in self.database.rows("SELECT DISTINCT who FROM record ORDER BY who")]

    def first_changed(self):
        """The number of the first entry that was changed, or that follows a deleted one. None when the record is whole."""
        before, last = FIRST, 0
        for row in self.database.rows("SELECT * FROM record ORDER BY row"):
            if row["row"] != last + 1 or row["before"] != before or _code(row) != row["code"]:
                return row["row"]
            before, last = row["code"], row["row"]
        kept = self.database.rows("SELECT seq FROM sqlite_sequence WHERE name = 'record'")
        return last + 1 if (kept[0]["seq"] if kept else 0) != last else None  # entries at the end were deleted
