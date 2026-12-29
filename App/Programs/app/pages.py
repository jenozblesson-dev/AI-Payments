"""The frame of every page and its common parts. The look is the same in all staff tools: base.css, staff.css and staff.js are shared files."""
import re
from datetime import date, datetime
from html import escape
from pathlib import Path

from app.dates import in_words, when_in_words
from app.exact import money, pounds  # noqa: F401, the pages take them from here

NOT_KNOWN_YET = "not known yet"
STATIC = Path(__file__).parent / "static"
MADE_UP = "Made-up company, data and bank. Personal project."
TOOL = "Payments"
WHAT_FOR = "Every payment checked, sent and matched"
FIND = "Find a payment, a client or a number"
# The browser itself refuses anything from another address, so nothing can come from the internet
SEEN = re.compile(r'>[^<]+|aria-label="[^"]*"')
ONLY_OURS = "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"


def page(title, body, account=None, tabs=(), tab="", banner="", heading="", waiting=None, words=None):
    """waiting says how many things wait behind a line of the menu. words is what stands in the search; None: this person has no search."""
    who = f'{escape(account["person"])}<span>{escape(account["job"])}</span>' if account else ""
    out = '<form method="post" action="/sign-out"><button class="quiet">Sign out</button></form>'
    find = f"""<form class="find" action="/payments"><input type="search" name="find" value="{escape(words)}" aria-label="{FIND}" placeholder="{FIND}"><button>Find</button></form>
""" if words is not None else ""
    links = "".join(f'<a href="{address}"{' aria-current="page"' if address == tab else ""}>{escape(name)}{_count((waiting or {}).get(address))}</a>\n' for address, name in tabs)
    menu = f"""<nav class="menu" id="pages" aria-label="Pages">{links}<div class="me"><strong>{escape(account["person"])}</strong><br><span class="note">{escape(account["job"])}</span>{out}</div></nav>
""" if account else ""
    return _visible_name(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title><link rel="stylesheet" href="/static/base.css"><link rel="stylesheet" href="/static/staff.css"><link rel="stylesheet" href="/static/payments.css"><link rel="icon" href="/static/logo-green.svg"><script src="/static/staff.js" defer></script></head><body>
<a class="skip" href="#main">Go to the content</a>
{banner}<header><a class="brand" href="/"><span class="logo"></span><span><strong>Fernhaven Wealth</strong><span>{TOOL}</span></span></a>
{find}{f'<div class="who">{who}</div>{out}<button id="open" type="button" aria-expanded="false" aria-controls="pages">Menu</button>' if account else ""}</header>
<div class="desk{"" if account else " alone"}">
{menu}<main id="main" tabindex="-1">
<h1>{escape(heading or title)}</h1>
{body}</main></div>
<footer>{MADE_UP}</footer></body></html>""")


def _visible_name(html):
    """The admin system is called "Policy admin" on all pages. Its old name stays in the saved words, in the rules and in the facts for the AI, so
    nothing that was measured changes. Only what a person reads is changed, never the value of a button."""
    return SEEN.sub(lambda found: found[0].replace("Core admin", "Policy admin").replace("core admin", "policy admin"), html)


def _count(number):
    return f'<span class="count">{number}<span class="unseen"> waiting</span></span>' if number else ""


def panel(over, main, said="", acts=""):
    """The one green panel of a page. said and acts are already safe HTML."""
    return (f'<section class="green"><p class="over">{escape(over)}</p><p class="main">{escape(main)}</p>\n' + (f"<p>{said}</p>\n" if said else "") + (f'<div class="acts">{acts}</div>' if acts else "") + "</section>\n")


def way(steps):
    """The steps of something, from top to bottom: [(done or not, words)]. The first one that is not done is the one of now."""
    now = next((place for place, (done, _) in enumerate(steps) if not done), None)
    kinds = [' class="done"' if done else ' class="now" aria-current="step"' if place == now else "" for place, (done, _) in enumerate(steps)]
    return '<ol class="way">' + "".join(f'<li{kind}>{escape(text)}{'<span class="unseen">, done</span>' if done else ""}</li>\n' for kind, (done, text) in zip(kinds, steps)) + "</ol>\n"


def sign_in(wrong=""):
    """The same page in every tool, agreed on 29 December 2026. It has styles of its own, and loads nothing else."""
    said = f'<p class="wrong" role="alert">{escape(wrong)}</p>\n' if wrong else ""
    return f"""<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign in - {TOOL}</title>
<link rel="stylesheet" href="/static/sign-in.css"><link rel="icon" href="/static/logo-green.svg">
</head>
<body>
<div class="back" aria-hidden="true"><svg viewBox="80 40 132 180"><path class="stem" d="M92 212V96C92 66 112 48 146 48H204C204 78 184 96 152 96H122V212Z"/><path class="fern" d="M134 158C134 132 150 116 176 116H190C190 142 174 158 148 158Z"/></svg></div>
<div class="top"><svg viewBox="0 0 256 256" aria-hidden="true"><rect width="256" height="256" rx="58" fill="#1f5b3f"/><g transform="translate(-14 -2)"><path d="M92 212V96C92 66 112 48 146 48H204C204 78 184 96 152 96H122V212Z" fill="#fff"/><path d="M134 158C134 132 150 116 176 116H190C190 142 174 158 148 158Z" fill="#8fd0ae"/></g></svg><strong>Fernhaven Wealth</strong></div>
<main class="gate first"><div class="hello"><h2>{WHAT_FOR}</h2></div><form class="leaf" method="post" action="/sign-in">
<h1>{TOOL}</h1>
{said}<label>Sign-in name<input name="name" required autofocus autocomplete="username"></label>
<div class="pass"><label>Password<input id="password" name="password" type="password" required autocomplete="current-password"></label><button type="button" id="show" hidden>Show</button></div>
<button class="go">Sign in</button>
</form></main>
<footer class="foot"><p>Made-up company and data. Personal project.</p></footer>
<script src="/static/sign-in.js"></script>
</body>
</html>"""


def table(heading, rows, label="", numbers=()):
    """The cells in the rows are already safe HTML. The columns named in numbers are right-aligned. A wide list gets a label, and then the
    keyboard can scroll it. A short one stays a table on a phone."""
    right = [' class="n"' if place in numbers else "" for place in range(len(heading))]
    heads = "".join(f'<th scope="col"{align}>{escape(h)}</th>' for h, align in zip(heading, right))
    body = "".join("<tr>" + "".join(f"<td{align}>{cell}</td>" for cell, align in zip(row, right)) + "</tr>\n" for row in rows)
    region = f' tabindex="0" role="region" aria-label="{escape(label)}"' if label else ""
    return f'<div class="wide"{region}><table class="list{" short" if len(heading) < 4 else ""}"><thead><tr>{heads}</tr></thead>\n<tbody>{body}</tbody></table></div>\n'


def facts(rows):
    """Names and values. The values are already safe HTML."""
    return '<dl class="facts">' + "".join(f"<dt>{escape(name)}</dt><dd>{value}</dd>\n" for name, value in rows) + "</dl>\n"


def message(text):
    return f'<p class="message" role="alert">{escape(text)}</p>\n' if text else ""


def day(text):
    """2027-01-04 becomes 4 January 2027. None is a day after the end of the list of bank holidays."""
    if text is None:
        return NOT_KNOWN_YET
    return in_words(date.fromisoformat(str(text)[:10]))


def moment(text):
    """2027-01-04 13:05 becomes 4 January 2027 at 13:05. An old record can hold only the day."""
    if len(text) == 10:
        return day(text)
    return when_in_words(datetime.fromisoformat(text))


def button(address, text, quiet=False, **hidden):
    """One button that does one thing."""
    fields = "".join(f'<input type="hidden" name="{name}" value="{escape(str(value))}">' for name, value in hidden.items())
    return f'<form method="post" action="{address}">{fields}<button{" class=quiet" if quiet else ""}>{escape(text)}</button></form>\n'
