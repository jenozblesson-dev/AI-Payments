"""Is the sender of money the client? Fixed rules, letter for letter: the full name, or initials and family name (booking check 2)."""
import re

TITLES = {"mr", "mrs", "ms", "miss", "mx", "dr", "sir", "lady", "dame", "lord", "prof", "professor", "rev"}
SAME_WORDS = {"limited": "ltd", "company": "co", "&": "and"}


def _words(name):
    return [SAME_WORDS.get(word, word) for word in re.findall(r"[^\W_]+(?:['’-][^\W_]+)*|&", name.casefold())]


def _person(name):
    return [word for word in _words(name) if word not in TITLES]


def is_client(sender, names):
    """names: every name of this client in core admin. For joint clients one of them is enough, a company or a trust has only its own name."""
    return any(_fits(sender, name, strict=True) for name in names)


def could_be(sender, names):
    """For a hint only, never for booking: the family name is the same, and the first letter does not speak against it."""
    return any(_fits(sender, name, strict=False) for name in names)


def _fits(sender, name, strict):
    if _words(sender) == _words(name):
        return True
    sent, held = _person(sender), _person(name)
    if len(sent) < 2 or len(held) < 2 or sent[-1] != held[-1]:
        return False
    if sent == held:
        return True
    if strict and len(sent) != len(held):  # G HOLLINSHEAD is not enough for Grace M Hollinshead
        return False
    return all(a == b or (len(a) == 1 or len(b) == 1) and a[0] == b[0] for a, b in zip(sent[:-1], held[:-1]))


# Hints for the AI model: words that say nothing about who somebody is

GENERAL = TITLES | {"the", "and", "ltd", "co", "ab", "plc", "llp", "trust", "tst", "trustees", "family", "holdings", "services", "serv", "supplies", "company", "group", "sons", "motors", "bank", "mr", "account", "acct"}


def distinctive(name):
    return [word for word in _words(name) if len(word) > 2 and word not in GENERAL]
