"""Runs every code test, several files at the same time: python code-tests/run_all.py
With names, it runs only those files: python code-tests/run_all.py test_book test_sums

A file that stops before its first test, or that does not end, is a failed one."""
import os
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FOLDER = Path(__file__).parent
MEMORY = Path("/dev/shm")  # the tests write many small files. In memory this is faster, where a computer has such a folder
ENV = os.environ | ({"TMPDIR": str(MEMORY)} if MEMORY.is_dir() else {})
LONGEST = 15 * 60  # seconds for one file of tests


def run(file):
    """(the name, how many tests ran, why each skipped test was skipped, what went wrong)"""
    try:
        done = subprocess.run([sys.executable, str(file), "-v"], capture_output=True, text=True, encoding="utf-8", env=ENV, timeout=LONGEST)
    except subprocess.TimeoutExpired:
        return file.stem, 0, [], "did not end"
    ran, skipped = re.search(r"^Ran (\d+) test", done.stderr, re.MULTILINE), re.findall(r"\.\.\. skipped (?:'(.*)'|\"(.*)\")$", done.stderr, re.MULTILINE)
    if not ran:  # it stopped. The line of its first test shows if it had begun
        return file.stem, 0, [], f"{'did not end' if re.search(r'^test\w* \(', done.stderr, re.MULTILINE) else 'did not start'}\n{done.stderr[-2000:]}"
    wrong = done.stderr[done.stderr.find("\n=====") + 1:] or "did not start" if done.returncode else ""  # only what is wrong, without the list of all tests
    return file.stem, int(ran[1]), [one or other for one, other in skipped], wrong


def report(results):
    """What the command prints. run_with_rules.py reads it."""
    lines = [f"===== {name}\n{wrong}" for name, _, _, wrong in results if wrong]
    skipped = Counter(why for _, _, reasons, _ in results for why in reasons)
    lines += [f"Skipped, {why}: {count} test{'' if count == 1 else 's'}" for why, count in sorted(skipped.items())]
    failed = [name for name, _, _, wrong in results if wrong]
    total = f"{sum(count for _, count, _, _ in results)} tests in {len(results)} files" + (f", {skipped.total()} skipped" if skipped else "")
    return "\n".join([*lines, f"{total}. " + (f"FAILED: {', '.join(failed)}" if failed else "All passed.")])


if __name__ == "__main__":
    files = [FOLDER / f"{name}.py" for name in sys.argv[1:]] or sorted(FOLDER.glob("test_*.py"))
    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(run, files))
    print(report(found))
    sys.exit(any(wrong for *_, wrong in found))
