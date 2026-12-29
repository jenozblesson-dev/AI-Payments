"""The tool's own file. Everything inside one change is saved together, or nothing is."""
import sqlite3
from contextlib import closing, contextmanager


class Database:
    def __init__(self, file):
        self.file = file

    def _open(self):
        db = sqlite3.connect(self.file, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def change(self):
        """Only one change at a time. A second window waits until the first one is finished."""
        with closing(self._open()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    def rows(self, order, values=()):
        with closing(self._open()) as db:
            return [dict(row) for row in db.execute(order, values)]

    def make(self, *tables):
        with self.change() as db:
            for table in tables:
                db.execute(table)
