"""All messages, warnings, tasks and prepared questions, from texts.json. A number of a rule in a text comes from rules.json."""
import json

from app import rules

TEXTS = json.loads((rules.PROJECT / "texts.json").read_text(encoding="utf-8"))


def say(name, day, /, **parts):
    """The text that counts on this day. parts fill the other gaps, such as an amount or a payment number."""
    text = TEXTS[name]
    return rules.on_day(text["words"], day)["text"].format(**{rule: rules.in_words(rule, day) for rule in text["uses"]} | parts)
