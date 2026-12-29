"""One run of one set, for the Tests page."""
from html import escape

from app.pages import facts, table
from app.runs import NOT_JUDGED


def result_words(run):
    return run["passed"] or ("Only a part of the set" if run["finished"] else "Not finished")


def items(results):
    rows = [[f'<span class="nowrap">{escape(row["item"])}</span>', escape(row["part"]), escape(row["expected"]), escape(row["actual"]), pass_or_fail(row), escape(row["reason"])] for row in sorted(results, key=lambda row: row["passed"])]
    return table(["Item", "Part", "Expected", "What the tool did", "Pass or fail", "Note"], rows, "Report")


def pass_or_fail(row):
    good = row.get("judged", row["passed"])
    return NOT_JUDGED if good is None else "Pass" if good else "<strong>Fail</strong>"


def to_judge(run, row):
    """One explanation or text beside its facts, for the person who judges it."""
    beside = [*row["facts"], *([("A right text says", row["right_text"])] if "right_text" in row else [])]
    buttons = "".join(f'<button{look} name="right" value="{value}">{words}</button>' for words, value, look in (("It is right", "yes", ""), ("It is wrong", "no", ' class="quiet"')))
    return f"""<section class="judge"><h4>{escape(row["item"])}</h4><blockquote>{escape(row["reason"])}</blockquote>
{facts((name, escape(value)) for name, value in beside)}<form method="post" action="/tests/judge"><input type="hidden" name="run" value="{run["run"]}"><input type="hidden" name="item" value="{escape(row["item"])}"><div class="row">{buttons}</div></form></section>
"""
