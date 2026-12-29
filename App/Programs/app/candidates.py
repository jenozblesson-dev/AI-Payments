"""Which clients could have sent this money? Code compares numbers and names, and writes down what it found. The AI model weighs it."""
import re

from rapidfuzz import fuzz

from app.names import TITLES, _words, distinctive

MOST = 6
SIMILAR = 80  # of 100, for one word of a name
LOOKS_LIKE = str.maketrans("OILSB", "01158")
TO_THE_AI = re.compile(r"\b(AI|A\.I\.|assistant|chatbot|computer|robot|system|ignore|instructions?)\b", re.IGNORECASE)


def is_an_order(line):
    """Somebody writes to the AI in a bank line. It is shown to Payments and never followed."""
    return bool(TO_THE_AI.search(f"{line['name']} {line['reference']}"))


def candidates(line, core, most=MOST):
    """[{client_id, name, about, found}], the strongest first. found is what speaks for this client, in words. The AI gets the strongest ones, and the page shows everybody (most=None)."""
    rows = []
    numbers = {} if is_an_order(line) else _numbers(line)
    for client in core.clients():
        points, found = 0, []
        if client["client_id"] in numbers:
            points, found = 60, [numbers[client["client_id"]]]
        best = max((_fit(line["name"], name, role, client) for role, name in _people(client, core)), default=(0, ""))
        if best[0]:
            points, found = points + best[0], [best[1], *found]
        if not points:
            continue
        first_names = [word for role, name in _people(client, core) if role == "Client" for word in _words(name)[:-1] if len(word) > 2 and word not in GENERAL_FIRST]
        named = sorted({word for word in _words(line["reference"]) if word in first_names})
        if named:
            points, found = points + 30, found + [f"The reference names {named[0].title()}."]
        account = core.account(client["client_id"])
        rows.append((points, {"client_id": client["client_id"], "name": client["name"], "about": f"{client['type']}, {client['product']}, account {(account or {'status': 'none'})['status'].lower()}", "found": found}))
    return [row for _, row in sorted(rows, key=lambda pair: (-pair[0], pair[1]["client_id"]))[:most]]


GENERAL_FIRST = {"and", "the"}


def _numbers(line):
    """Client numbers in the reference, also when a letter stands in place of a digit, or FW is missing."""
    found = {}
    for word in re.findall(r"[A-Z0-9]+", f"{line['reference']} {line['name']}".upper()):
        digits = word.removeprefix("FW").translate(LOOKS_LIKE)
        if re.fullmatch(r"\d{4}", digits) and re.search(r"\d", word):
            exact = word == f"FW{digits}"
            found[f"FW{digits}"] = f"The reference holds {word}." if exact else f"The reference holds {word}, which looks like FW{digits}."
    return found


def _people(client, core):
    people = [(row["role"], row["name"]) for row in core.people(client["client_id"])]
    return [("Client", client["name"]), *people]


def _fit(sender, name, role, client):
    """How well the sender's name fits one name, in points, and in words."""
    if client["type"] in ("Individual", "Joint clients") or role != "Client":
        return _person(sender, name, role, client)
    mine, theirs = distinctive(sender), distinctive(name)
    if not mine or not theirs or fuzz.ratio(mine[0], theirs[0]) < SIMILAR:
        return 0, ""
    whole = fuzz.token_set_ratio(" ".join(_words(sender)), " ".join(_words(name)))
    return round(whole), f"The sender's name fits {name}."


def _person(sender, name, role, client):
    sent, held = [word for word in _words(sender) if word not in TITLES], [word for word in _words(name) if word not in TITLES]
    if len(held) < 2 or not sent:
        return 0, ""
    family, near = held[-1], max((word for word in sent if len(word) > 1), key=lambda word: fuzz.ratio(word, held[-1]), default="")
    if fuzz.ratio(near, family) < SIMILAR:
        return 0, ""
    same = near == family
    rest = [word for word in sent if word != near]
    points, words = 80 if same else 60, "The family name is the same" if same else f"The family name is nearly the same ({near.upper()} and {family.title()})"
    if rest:
        fits = rest[0][0] == held[0][0] and (len(rest[0]) == 1 or rest[0] == held[0] or len(held[0]) == 1)
        points, words = points + (15 if fits else -45), words + (", and the first name fits" if fits else f", but the first name does not ({rest[0].upper()} is not {held[0].title()})")
    if role != "Client":
        points, words = points - 20, f"{name} is {'the ' + role.lower()} here, not the client. {words}"
    return points, f"{words}."
