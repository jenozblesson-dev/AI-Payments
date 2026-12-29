"""Reads one file of the bank, and makes the 5 file checks. If one is not true, nothing from the file is used."""
import csv
import hashlib

from app.exact import pence
from app.texts import say

COLUMNS = {"Line": "line", "Date": "day", "In or out": "way", "Name of the other side": "name", "Sort code": "sort_code", "Account number": "account_number", "Reference": "reference", "Text from the bank": "text"}


class Refused(Exception):
    pass


def read(file):
    with open(file, newline="", encoding="utf-8") as opened:
        return list(csv.DictReader(opened))


def fingerprint(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def line_of(row):
    return {ours: row[theirs] or "" for theirs, ours in COLUMNS.items()} | {"pence": pence(row["Pounds"])}


def check(rows, account, day, last_closing, known):
    """account as the bank writes it: CLIENTS or FERNHAVEN. known(line number) says if we have a line. Gives (closing balance, lines)."""
    try:
        opening, *lines, closing = [line_of(row) for row in rows]
    except (ValueError, ArithmeticError, KeyError, TypeError):
        raise Refused(say("line_cannot_be_read", day)) from None
    if opening["line"] != "OPENING" or closing["line"] != "CLOSING":
        raise Refused(say("line_cannot_be_read", day))
    if any(known(line["line"]) for line in lines) or len({line["line"] for line in lines}) < len(lines):
        raise Refused(say("line_loaded_before", day))
    if {opening["name"], closing["name"]} != {account} or {opening["day"], closing["day"]} != {f"{day}"}:
        raise Refused(say("other_file", day))
    if any(line["day"] != f"{day}" or line["pence"] <= 0 or line["way"] not in ("In", "Out") or not line["line"] for line in lines):
        raise Refused(say("line_cannot_be_read", day))
    if opening["pence"] != last_closing or opening["pence"] + sum(signed(line) for line in lines) != closing["pence"]:
        raise Refused(say("file_does_not_add_up", day))
    return closing["pence"], lines


def signed(line):
    return line["pence"] if line["way"] == "In" else -line["pence"]
