"""The record, for the Head of Compliance: who saw, approved, released or changed what, and when. It says if an entry was changed outside the tool."""
import json
from datetime import date
from html import escape
from urllib.parse import urlencode

from fastapi.responses import HTMLResponse

from app.needs_you import HEAD_OF_COMPLIANCE
from app.pages import message, moment, pounds, table
from app.texts import say
from app.web import NotFound

ON_A_PAGE = 100
NOT_SHOWN = ("ending",)  # digits of a bank account, which the Head of Compliance does not see


def add(app, web):
    web.tabs.append(("/record", "Record", lambda desk: desk.job == HEAD_OF_COMPLIANCE))

    @app.get("/record", response_class=HTMLResponse)
    def record(about: str = "", who: str = "", day: str = "", start: int = 0, desk=web.reader()):
        if desk.job != HEAD_OF_COMPLIANCE:
            raise NotFound(desk)
        return web.page(desk, "Record", record_page(desk, about.strip(), who, day, min(max(start, 0), 10 ** 9)), "/record")


def record_page(desk, about, who, day, start):
    record = desk.tool.record
    rows, total = record.search(about, who, day, ON_A_PAGE, start)
    people = "".join(f"<option{' selected' if one == who else ''}>{escape(one)}</option>" for one in record.people())
    html = whole(desk) + f"""<form method="get" action="/record" class="bar"><label>Payment, client, list or bank line<input name="about" value="{escape(about)}" placeholder="P-0002" size="16"></label>
<label>Who<select name="who"><option value="">Everybody</option>{people}</select></label>
<label>Day<input name="day" type="date" value="{escape(day if is_a_day(day) else '')}"></label><button>Show</button> <a href="/record">Show everything</a></form>
"""
    if not rows:
        return html + "<p>No entries.</p>\n"
    html += f"<p>{total:,} entr{'y' if total == 1 else 'ies'}, the newest first.</p>\n"
    html += table(["No.", "When", "Who", "What", "About", "Client", "More"], [[f"{row['row']}", f'<span class="nowrap">{moment(row["at"])}</span>', escape(row["who"]), escape(row["what"]), escape(row["item"] or ""), escape(row["client_id"]), escape(more(row["details"]))]
                                                                              for row in rows], "The record")
    for words, there, begin in (("Newer entries", start > 0, max(start - ON_A_PAGE, 0)), ("Older entries", start + len(rows) < total, start + ON_A_PAGE)):
        if there:
            html += f'<a class="button quiet" href="/record?{escape(urlencode({"about": about, "who": who, "day": day, "start": begin}))}">{words}</a>\n'
    used = versions(rows)
    return html + "".join(f'<p class="note">Company documents{f" for the entries {numbers}" if len(used) > 1 else ""}: {escape(words)}.</p>\n' for words, numbers in used)


def is_a_day(text):
    try:
        return bool(date.fromisoformat(text))
    except ValueError:
        return False


def whole(desk):
    """All fingerprints are worked out again each time the page opens."""
    changed = desk.tool.record.first_changed()
    return message(say("record_changed", desk.now, number=changed)) if changed else f"<p>{escape(say('record_whole', desk.now))}</p>\n"


def more(details):
    """The facts of one entry in words."""
    parts = []
    for name, value in details.items():
        if name in NOT_SHOWN or value in (None, "", False, []):
            continue
        if name == "pence":
            name, value = "amount", pounds(value)
        if isinstance(value, list):
            value = ("; " if any("," in f"{one}" for one in value) else ", ").join(f"{one}" for one in value)
        parts.append(f"{name.replace('_', ' ').capitalize()}: {'yes' if value is True else value}")
    return ". ".join(parts)


def versions(rows):
    """[(the documents and their versions, the entries that were made with them)], so that each entry can be followed back to its rules."""
    found = {}
    for row in rows:
        found.setdefault(row["documents"], []).append(row["row"])
    return [(", ".join(f"{number} version {version}" for number, version in json.loads(documents).items()), f"{min(numbers)} to {max(numbers)}") for documents, numbers in found.items()]
