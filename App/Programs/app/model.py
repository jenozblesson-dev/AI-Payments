"""Asks the AI model on this laptop, through Ollama, in the same way as the CRM. The model's name is in the CRM's settings file, and nowhere else."""
import http.client
import json
import threading
import time
import urllib.request

from app.crm import FULL_NUMBER
from app.rules import PROJECT, SETTINGS

OF_THE_CRM = PROJECT.parent / "CRM" / "settings.json"
TRIES = 3  # the first answer, and two corrections


class ModelStopped(Exception):
    """Ollama is not running, or did not answer. The tool goes on without it."""


class NoUsableAnswer(Exception):
    """The model answered, but the answer did not fit after all tries."""


def settings():
    """Until the CRM's file is on this computer, the same two values stand in our settings.json."""
    file = json.loads(OF_THE_CRM.read_text(encoding="utf-8")) if OF_THE_CRM.exists() else SETTINGS["until_the_crm_is_here"]
    return {"model": file["model"], "address": file["address"]}


def ollama(body):
    """Sends a request to Ollama on this laptop. It never goes to the internet."""
    request = urllib.request.Request(settings()["address"] + "/api/chat", headers={"Content-Type": "application/json"}, data=json.dumps(body).encode())
    no_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with no_proxy.open(request, timeout=300) as answer:
            return json.load(answer)
    except (OSError, http.client.HTTPException, ValueError) as error:  # it is not there, or its answer broke off
        raise ModelStopped(f"{error}") from error


def installed(name):
    """The mark of this version of the model, or "" when Ollama is not running or does not have it. No question is asked."""
    no_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with no_proxy.open(settings()["address"] + "/api/tags", timeout=10) as answer:
            return next((one["digest"] for one in json.load(answer)["models"] if one["name"] == name), "")
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return ""


def form(**fields):
    """The form that the model must fill in."""
    return {"type": "object", "properties": fields, "required": list(fields)}


def choice(options):
    return {"type": "string", "enum": list(options)}


class Model:
    one_at_a_time = threading.Lock()  # for the real data, the test copy and the practice sets together

    def __init__(self, send=ollama):
        self.send, self.full_numbers = send, 0  # full_numbers counts the texts with a full account number. There must be none

    @property
    def pretend(self):
        """A test gave its own answers. Such a run measures nothing."""
        return self.send is not ollama

    @property
    def name(self):
        return settings()["model"]

    def there(self):
        """The mark of the model when it can be asked, or ""."""
        return "pretend" if self.send is not ollama else installed(self.name)

    def ask(self, text, fields, check, most_words=200):
        """Asks until check() accepts the filled in form. check() gives the problem in words, or nothing. Gives the answer and the seconds."""
        self.full_numbers += bool(FULL_NUMBER.search(text))
        talk, began = [{"role": "user", "content": text}], None
        for _ in range(TRIES):
            with self.one_at_a_time:
                began = began or time.monotonic()  # waiting for another question is not counted
                said = self.send({"model": self.name, "messages": talk, "stream": False, "think": False, "keep_alive": "30m", "format": fields,
                                   "options": {"temperature": 0, "seed": 1, "num_ctx": 4096, "num_predict": most_words}})
            try:
                reply = said["message"]["content"]
            except (KeyError, TypeError) as error:  # not the form of Ollama's answers, so it broke off
                raise ModelStopped("the answer broke off") from error
            try:
                answer = json.loads(reply)
                problem = check(answer)
            except (ValueError, KeyError, TypeError, AttributeError):
                answer, problem = None, "This is not a complete answer in the form that was asked."
            if not problem:
                return answer, round(time.monotonic() - began, 1)
            talk += [{"role": "assistant", "content": reply}, {"role": "user", "content": f"{problem} Please answer again."}]
        raise NoUsableAnswer(problem)
