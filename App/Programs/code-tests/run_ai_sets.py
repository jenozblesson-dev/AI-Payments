"""Runs practice sets with the real AI model. Ask first if another project is using the model.

Start it in the project folder: python code-tests/run_ai_sets.py senders reasons explanations texts
Each run is saved for the Tests page, in app-data, and as a file in test-results. An older run is never overwritten. The explanations and the texts are judged by a person on the Tests page.
"""
import sys
from pathlib import Path
from statistics import median

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))
from app import practice  # noqa: E402
from app.database import Database  # noqa: E402
from app.exchange import save  # noqa: E402
from app.model import Model, ModelStopped  # noqa: E402
from app.runs import TestRuns, run_and_save  # noqa: E402

SETS = {"senders": practice.run_senders, "reasons": practice.run_reasons, "explanations": practice.run_explanations, "texts": practice.run_texts}


def to_mark(row):
    """An explanation or a text with its facts, for whoever marks it."""
    lines = ["", f"## {row['item']}", "", row["reason"], "", *(f"- {fact}: {value}" for fact, value in row["facts"])] if "facts" in row else []
    return lines + (["", f"**A right text says** (the AI did not see this): {row['right_text']}"] if "right_text" in row else [])


def run(name, model, runs, folder):
    found = run_and_save(runs, name, model, SETS[name])
    return found, save_file(found, folder)


def save_file(found, folder):
    """The run as a file that a person can read. An older one is never overwritten."""
    name, seconds = found["set"], sorted(row["seconds"] for row in found["results"] if row.get("seconds"))
    words = [f"# {name.capitalize()}: {found['right']} of {found['of']} right, pass mark {found['target']} of {found['set_size']}. {found['passed'] or 'Neither passed nor failed'}", "", f"Run {found['run']}, {found['real_date']}. {found['model']}. Rules version {found['rules_version']}."]
    words += [f"One answer took {median(seconds):.1f} seconds in the middle, and {seconds[-1]:.1f} at the longest."] if seconds else []
    words += ["", "| Item | Expected | What the tool did | Checked by code | Note |", "|---|---|---|---|---|"]
    words += [f"| {row['item']} | {row['expected']} | {row['actual']} | {'Pass' if row['passed'] else '**Fail**'} | {row['reason'].replace('|', '/')} |" for row in found["results"]]
    words += [line for row in found["results"] for line in to_mark(row)]
    file = file_of(found, folder)
    if file.exists():
        raise FileExistsError(file.name)
    save(file, "\n".join(words) + "\n")
    return file


def file_of(found, folder):
    return folder / f"{found['set']}-{found['real_date'].replace(' ', '-').replace(':', '')}-run{found['run']}.md"


def main(names):
    folder, data = PROJECT / "test-results", PROJECT / "app-data"
    folder.mkdir(exist_ok=True)
    data.mkdir(exist_ok=True)
    runs = TestRuns(Database(data / "payments.sqlite"))
    for name in names or SETS:
        try:
            found, file = run(name, Model(), runs, folder)
        except ModelStopped as why:
            sys.exit(f"{name}: the AI model stopped, so this run is saved as not finished. {why}")
        print(f"{name}: {found['right']} of {found['of']} right, pass mark {found['target']} of {found['set_size']}. {found['passed']}. {file.name}")
        for row in found["results"]:
            if not row["passed"]:
                print(f"  {row['item']}: expected {row['expected']}, but {row['actual']}. {row['reason']}")


if __name__ == "__main__":
    main(sys.argv[1:])
