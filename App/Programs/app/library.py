"""The version of each company document that this tool's rules come from. The library itself is only read.
"""
import re
import zipfile
from pathlib import Path

import openpyxl
from pypdf import PdfReader

from app.rules import DOCUMENTS

PROJECT = Path(__file__).resolve().parent.parent
PHONE_LIST = "02"  # it gives only an extension, so a new version stops no payment
FOLDERS = (PROJECT.parent / "Shared" / "Library",)


def _table_text(file):
    """The first words of a document, one cell or line after the other. Every document starts with the same small table."""
    if file.suffix == ".docx":
        with zipfile.ZipFile(file) as word:
            body = word.read("word/document.xml").decode("utf-8")
        return re.sub(r"<[^>]+>", "", re.sub(r"</w:p>", "\n", body))
    if file.suffix == ".xlsx":
        book = openpyxl.load_workbook(file, read_only=True)
        text = "\n".join(f"{row[0]}\n{row[1]}" for row in book.worksheets[0].iter_rows(values_only=True, max_row=6, max_col=2))
        book.close()
        return text
    if file.suffix == ".pdf":
        return PdfReader(file).pages[0].extract_text()
    return file.read_text(encoding="utf-8")


def version_of(file, number):
    text = _table_text(file)
    if file.suffix == ".xlsx":
        return re.search(r"Version\n(.+)", text)[1].strip()
    if file.suffix == ".md":
        return re.search(rf"\| {number} \| ([^|]+) \|", text)[1].strip()
    return re.search(rf"Who can see it\s+{number}\s+(\S+)", text)[1]


class Library:
    def __init__(self, folders=FOLDERS):
        self.folders, self.known = folders, {}

    def _file(self, number):
        return next((file for folder in self.folders for file in sorted(folder.glob(f"{number} *"))), None)

    def changed(self):
        """[(document number, the version that is there now)] for each document that is not the one behind rules.json. Each one stops the release."""
        return [found for found in map(self._other_version, DOCUMENTS) if found and found[0] != PHONE_LIST]

    def new_phone_list(self):
        """(number, version) when the extensions should be checked."""
        return self._other_version(PHONE_LIST)

    def _other_version(self, number):
        file = self._file(number)
        if not file:
            return number, "missing"
        key = (file, file.stat().st_mtime_ns)
        if key not in self.known:
            self.known[key] = version_of(file, number)
        return (number, self.known[key]) if self.known[key] != DOCUMENTS[number] else None
