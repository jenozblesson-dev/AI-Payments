"""Are the most important words there, and does a note say the right thing about same-day and first-time payments?
The AI writes every sentence. Code only looks if it says why a payment is unusual, or what happened at the bank.

The needed words of a reason stand in texts.json beside the words of the reason. A gap such as {payments} needs each number that stands there.
"""
import re
from string import Formatter

from app import differences as d
from app.texts import TEXTS

FIRST_TIME_FACT = "Payments to a bank account for the first time"
CODE = r"\b(?:[A-Z]{1,3}(?:-[A-Z0-9]+)+|FW\d{4})\b"
PAYMENT = r"\bP-\d{4,}\b"
AMOUNT = re.compile(r"\d[\d,]*\.\d\d")
AT_THE_BANK = {  # what a question to the bank must say about each kind of difference that the bank is asked about
    d.WORDS[d.TWICE]: r"\b(?:twice|two times)\b",
    d.WORDS[d.NOT_OURS]: r"(?:\bnot|n['’]t)\s+(?:\w+\s+)?(?:send|sent|make|made)\b",
    d.WORDS[d.OTHER_AMOUNT]: None,  # both amounts
    d.WORDS[d.OTHER_ACCOUNT]: r"\b(?:another|other|different|wrong)\s+(?:bank\s+)?account\b",
    d.WORDS[d.BANK_CHARGE]: r"\b(?:charge|interest)",
}
RECORD = r"(?:records?|figures?|details?|data|entry|entries)"
A_RECORD = re.compile(rf"\b(?:correct|updat|amend|fix)\w*\s+(?:\w+\s+){{0,2}}{RECORD}\b|\bput(?:ting)?\s+(?:\w+\s+){{0,2}}{RECORD}\s+right\b|\b{RECORD}\s+(?:is|are|be|was|were)\s+(?:\w+\s+)?(?:corrected|updated|amended|fixed|put right)\b", re.I)


def _pattern(words):
    """The words of a reason, with a named group in place of each gap."""
    return "".join(re.escape(before) + (f"(?P<{gap}>.+?)" if gap else "") for before, gap, *_ in Formatter().parse(words))


WE_SENT = re.compile(r"\bwe\s+(?:have\s+)?sent\b|\bwe['’]ve\s+sent\b", re.I)
SAME_DAY, FIRST_TIME = r"\bsame[- ]day\b", r"\bfirst[- ]time\b"
NONE_AT_ALL = r"\b(?:no|none|not|zero|0)\b"
FIGURES = {word: number for number, word in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())} | {"no": 0, "none": 0, "both": 2}
NUMBER = rf"(?:(?<![\d.,])\d+(?![\d.,]*\d)|\b(?:{'|'.join(FIGURES)}|all)\b)"
SO_MANY_SAME_DAY = rf"({NUMBER})(?:\s+of\s+(?:the\s+)?{NUMBER})?\s+(?:payments?\s+)?(?:(?:is|are)\s+)?(?:an?\s+)?same[- ]day\b"  # "2 same-day payments", "6 of 6 payments are same-day"
HIDDEN = "\x00x+\x00"  # a client's name, see _hidden
LISTED = rf"(?:{PAYMENT}|{HIDDEN})(?:\s+for\s+{HIDDEN})?"
LIST = rf"{LISTED}(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+){LISTED})*"
LIST_BEFORE = rf"(?<!\bin )(?<!\bwith )({LIST})\s+(?:both\s+|all\s+)?(?:are|have|were)\s+(?:\w+\s+){{0,2}}{SAME_DAY}"  # not "as in P-0052, and A and B have same-day payments"
LIST_BEHIND = rf"{SAME_DAY}(?:\s+(?!and\b|but\b|while\b)\w+){{0,3}}\s*:?\s*({LIST})(?=\s*(?:[.,;]|$|and\b|but\b|while\b))"  # not the number that begins the next part, as in "and P-0052 is unusual"
ENDS_A_PART = r"\band\b|\bbut\b|\bwhile\b|;"
REASONS = [(re.compile(_pattern(entry["text"])), text["needed"]) for text in TEXTS.values() if "needed" in text for entry in text["words"]]


def reasons_in(fact):
    """[(a reason, word for word, and its needed words)], in the order of the fact."""
    found = []
    for pattern, needed in REASONS:
        for reason in pattern.finditer(fact):
            words = [one.format(**reason.groupdict()) for one in needed]
            found.append((reason.start(), reason[0], [part for one in words for part in re.findall(CODE, one) or [one]]))
    return [(reason, needed) for _, reason, needed in sorted(found)]


def _all_in(needed, text):
    return all(words.casefold() in text.casefold() for words in needed)


def missing_in_a_sentence(text, fact):
    """The reasons that the sentence does not say, or only in part."""
    return [reason for reason, needed in reasons_in(fact) if not _all_in(needed, text)]


def missing_in_a_note(text, fact):
    """{the number of an unusual payment: its reasons that do not stand behind it}. A reason counts only up to the number of the next unusual payment."""
    heads = list(re.finditer(rf"(?:^|(?<=\s))({CODE}) for ", fact))
    unusual, missing = {head[1] for head in heads}, {}
    for head, following in zip(heads, [*heads[1:], None]):
        number = head[1]
        for reason, needed in reasons_in(fact[head.end():following.start() if following else None]):
            ends = "|".join(re.escape(one) for one in sorted(unusual - {number, *needed}))
            behind = [text[place.end():] for place in re.finditer(rf"\b{re.escape(number)}\b", text)]
            if not any(_all_in(needed, re.split(ends, part)[0] if ends else part) for part in behind):
                missing.setdefault(number, []).append(reason)
    return missing


def _figure(word, of_all):
    return int(word) if word.isdigit() else of_all if word.casefold() == "all" else FIGURES[word.casefold()]


def _hide(sentences, hidden):
    for sentence in sentences:
        for name, sign in hidden.items():
            sentence = sentence.replace(name, sign)
        yield sentence


def _parts(sentences, about, hidden):
    """The parts of the sentences that speak about it. The "and" inside a client's name does not end a part, so each name is hidden first."""
    for sentence in _hide(sentences, hidden):
        yield from (part for part in re.split(ENDS_A_PART, sentence, flags=re.I) if re.search(about, part, re.I))


def same_day(facts):
    """The clients in the fact, once for each payment."""
    names = dict(facts)["Same-day payments"]
    return [] if names == "none" else names.split(", ")


def without_the_count(text, facts):
    """The text without the number of same-day payments, where it stands right before "same-day". The facts give only the names, so a note may count them."""
    many = len(same_day(facts))
    return re.sub(SO_MANY_SAME_DAY, lambda said: said[0][len(said[1]):] if _figure(said[1], None) == many else said[0], text, flags=re.I)


def same_day_is_right(sentences, facts):
    """Exactly the clients in the fact are called same-day, and as many as there are. The facts give only names, so no payment number is."""
    facts, right = dict(facts), same_day(facts)
    others = {who for who in _unusual(facts).values() if who not in right}
    about = [sentence for sentence in sentences if re.search(SAME_DAY, sentence, re.I)]
    parts = list(_parts(sentences, SAME_DAY, _hidden(facts)))
    lists = [names[1] for sentence in _hide(about, _hidden(facts)) for where in (LIST_BEFORE, LIST_BEHIND) for names in re.finditer(where, sentence, re.I)]
    if any(who in sentence for who in others for sentence in about) or any(re.search(PAYMENT, part) for part in [*parts, *lists]):
        return False
    if not right:
        return all(re.search(NONE_AT_ALL, part, re.I) for part in parts) and not any(_figure(said[1], 1) for sentence in about for said in re.finditer(SO_MANY_SAME_DAY, sentence, re.I))
    return all(any(who in sentence for sentence in about) for who in right) and all(_figure(said[1], int(facts["Payments on the list"])) == len(right) for sentence in about for said in re.finditer(SO_MANY_SAME_DAY, sentence, re.I))


def first_time_is_right(sentences, facts):
    """Only the number of the facts, and nobody's name: the facts do not say who it is."""
    facts, hidden = dict(facts), _hidden(dict(facts))
    first, of_all = int(facts[FIRST_TIME_FACT]), int(facts["Payments on the list"])
    for part in _parts(sentences, FIRST_TIME, hidden):
        if re.search(CODE, part) or any(sign in part for sign in hidden.values()):
            return False
        if not (first in [_figure(said, of_all) for said in re.findall(NUMBER, part, re.I)] if first else re.search(NONE_AT_ALL, part, re.I)):
            return False
    return True


def _unusual(facts):
    """{the number of each unusual payment: whose it is}"""
    return dict(re.findall(rf"(?:^|(?<=\s))({CODE}) for (.+?): ", facts["Unusual"]))


def _hidden(facts):
    """{the name of each client in the facts: a sign that takes its place}, the longest name first."""
    names = {*_unusual(facts).values(), *same_day(facts)}
    return {name: f"\x00{'x' * n}\x00" for n, name in enumerate(sorted(names, key=len, reverse=True), 1)}


def says_we_sent(text, facts):
    """A question to the bank about money that we did not send."""
    return dict(facts).get("What happened") in AT_THE_BANK and "We sent" not in dict(facts) and bool(WE_SENT.search(text))


def says_what_happened(text, facts):
    """Is it a question about something else, or does it say what happened? The bank gets a question only about these kinds."""
    facts = dict(facts)
    what = facts.get("What happened")
    if what not in AT_THE_BANK:
        return True
    if AT_THE_BANK[what]:
        return bool(re.search(AT_THE_BANK[what], text, re.I))
    return _all_in([AMOUNT.search(facts[name])[0] for name in ("We sent", "The money")], text)


def asks_for_a_record(text, facts):
    """Not in a question to a client, whose facts do not say what happened."""
    return "What happened" in dict(facts) and bool(A_RECORD.search(text))
