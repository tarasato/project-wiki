"""Project Wiki in Hermes Agent: the command /project-wiki, which only reads, and the skills. No other agent reads this file.

What is typed means the same as in Claude Code: hooks/tool.ts has the same rules, and tests/words.ts holds both to them."""
import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
SECONDS = 60
MOST_TYPED = 300
AT_ONCE = threading.BoundedSemaphore(2)   # so many tools run at the same time, however many people ask
PATIENCE = 5   # seconds that a question waits for its turn
MOST_READ = 5000000   # bytes of what the tool printed: all of Hermes stands still while a pattern goes over them
# A chat takes 4096 letters in one message (Telegram, WhatsApp), and what its formatting adds counts too. A longer answer comes in parts.
PART = 3000

HELP = """`/project-wiki 12`: page 12 (`12/3`: its part 3)
`/project-wiki lock door`: every page that holds both words; also `find lock --kind research`
`/project-wiki tree`: the whole wiki; `tree 5`: todos 500 to 599; `tree research`: one kind of document
`/project-wiki open`: the open todos
`/project-wiki owner`: what waits for the owner; also `owner all`
`/project-wiki changed`: what is new today; also `changed --since 2030-03-04`
`/project-wiki decisions`: the newest decisions; also `decisions --todo 12`, `decisions --last 20`
`/project-wiki docs`: the documents; `docs NAME`: the headings of one
`/project-wiki show NAME`: a document or a day by a part of its name
`/project-wiki parked`: what lies on branches and is not finished"""

START = ("That is a skill, and it starts only when you ask for it. In Hermes in a terminal type /project-wiki:{0}. "
         "In a chat write to the agent: Load the skill project-wiki:{0} and do what it says.")
NO_WIKI = "This project has no wiki yet. /project-wiki init says how to make one."
NO_FOLDER = "Hermes has no folder for this chat. `terminal.cwd` in its config.yaml names one."
NO_REPOSITORY = "The folder of this chat is not in a git repository, and a wiki lives in one. In a chat `terminal.cwd` in Hermes' config.yaml names the folder."
NO_ANSWER = "project-wiki: the tool could not be started."
TOO_SLOW = "project-wiki: the tool took longer than %d seconds and was stopped." % SECONDS
TOO_LONG = "That is too long: at most %d letters." % MOST_TYPED
TOO_MANY = "project-wiki: other questions are being answered. Ask again in a moment."
FAILED = "project-wiki: the tool failed on this. In a terminal it says why."
NO_PATTERN = ("Patterns work only with the tool itself, in a terminal: some take hours, or all of the memory. "
              "`changed` takes a day (2030-03-04), a time in quotes (\"2030-03-04 10:20\") or the name of a commit.")
NOT_KNOWN = "project-wiki: the tool answered in a form that this version does not know."

# ---- what was typed

# Only these are passed on, and none of them writes. Behind the first three no word can follow, so "open the door" is looked for.
NO_WORDS = ("open", "changed", "parked")
READING = NO_WORDS + ("find", "tree", "owner", "decisions", "docs", "show")


def arguments_of(typed):
    """What was typed behind /project-wiki as arguments of the tool; none for the first page, "help" for the list of words."""
    words = [quoted or word for quoted, word in re.findall(r'"([^"]*)"|(\S+)', typed) if quoted or word]
    if not words:
        return []
    first, alone = words[0], len(words) == 1 or words[1].startswith("-")
    if alone and first in ("help", "find") or first.startswith("-"):
        return "help"
    page = re.fullmatch(r"#?(\d+(?:/\w+)?)", first, re.ASCII)
    if page and alone:
        return ["show", page.group(1)] + words[1:]
    if first not in READING or first in NO_WORDS and not alone:
        return ["find"] + words
    return words


# What `changed` may get. Git takes a pattern for the name of a commit too, `HEAD^{/x}` or `:/x`.
MOMENT = re.compile(r"(?:--(?:since|until)=)?(?:\d{4}-\d\d-\d\d(?: \d\d:\d\d)?|[\w./~^@+-]*)", re.ASCII)


def has_pattern(args):
    return any(word.split("=")[0] == "--grep" for word in args) or args[:1] == ["changed"] and not all(MOMENT.fullmatch(word) for word in args)


def skill_meant(typed):
    """`init` or `update` when that is what was typed. Both write, so the command only says how they are started."""
    word = re.fullmatch(r"\s*(?:(init)(?:\s.*)?|(update)\s*)", typed, re.DOTALL)
    return word and (word.group(1) or word.group(2))


# ---- text of a project is data: in a chat it can neither hide anything nor send a file

ESCAPES = re.compile("\x1b(?:\\[[0-?]*[ -/]*[@-~]|\\][^\x07\x1b]*(?:\x07|\x1b\\\\)?|[@-Z\\\\-_])")
CONTROLS = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
HALVES = re.compile("[\ud800-\udfff]")
# Hermes sends the file or the picture that an answer names in one of these forms, so a sign without width breaks them: the answer stays text. Its two marks in
# brackets are among them because it takes them out before it looks, and what stood on both sides of one would then be a form that is whole.
SENDS = re.compile(r"media(?=:)|!(?=\[)|<(?=img)|\[\[(?=(?:as_document|audio_as_voice)\]\])|(?<![/:\w.])(?:~/|/|[A-Z]:[/\\])(?=[\w.-]\S*\.\w)", re.IGNORECASE)
BREAK = "\u200b"
# The folders in front of a name.
FOLDERS = re.compile(r"(?<![\w.:/\\~-])(?:[A-Z]:|~)?[/\\]{1,2}(?=[^\s/\\])(?:[^/\\:,;'\"\n]+[/\\])+", re.IGNORECASE)


def clean(text):
    text = CONTROLS.sub("", ESCAPES.sub("", re.sub("\r\n?", "\n", text)))
    return HALVES.sub("\ufffd", text.replace("\t", "  "))


def only_text(text):
    while True:   # what stands behind a break can be one of the forms because of it: `/C:/a.md`
        broken = SENDS.sub(lambda found: found.group() + BREAK, text)
        if broken == text:
            return text
        text = broken


def parts_of(text):
    """The text in parts of at most PART letters, cut between lines. A block of code that a cut goes through is closed and opened again."""
    parts, held, size, fence = [], [], 0, False
    for line in text.split("\n"):
        for at in range(0, len(line) or 1, PART):
            piece = line[at:at + PART]
            if size and size + len(piece) + 1 > PART:
                parts.append("\n".join(held + ["```"] * fence))
                held, size = ["```"] * fence, 0
            held.append(piece)
            size += len(piece) + 1
        if line.lstrip().startswith("```"):
            fence = not fence
    return parts + ["\n".join(held)]


def answer(text, typed, number):
    """The part of the text that is asked for, and where the others are."""
    parts = parts_of(clean(text).rstrip() or "Nothing.")
    number = min(max(number, 1), len(parts))
    shown = only_text(parts[number - 1])
    if number == len(parts):
        return shown
    again = only_text(" ".join(("/project-wiki %s --page %d" % (typed, number + 1)).split()))
    return "%s\n\nPart %d of %d. The next one: %s" % (shown, number, len(parts), again if "`" in again else "`%s`" % again)


# ---- the tool

class NoAnswer(Exception):
    """Its text is what the person is told."""


def top_of(folder):
    """The top of the work tree that this folder is in."""
    if not folder or not os.path.isdir(folder):
        raise NoAnswer(NO_FOLDER)
    top = os.path.realpath(folder)
    while not os.path.lexists(os.path.join(top, ".git")):
        if os.path.dirname(top) == top:
            raise NoAnswer(NO_REPOSITORY)
        top = os.path.dirname(top)
    return top


def stop(tool):
    """Ends the tool with all that it started, if it still runs: a git that never ends would stay for ever."""
    if tool.poll() is not None:
        return
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        if hasattr(os, "killpg"):
            os.killpg(tool.pid, signal.SIGKILL)   # it was started as the head of a group
        else:
            ends = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
            subprocess.run([ends, "/F", "/T", "/PID", str(tool.pid)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                           creationflags=subprocess.CREATE_NO_WINDOW)
    tool.kill()
    tool.wait()


def run(top, args):
    """(whether it went well, what the tool printed, its errors). It starts in the plugin's folder: Windows looks for a program in the current folder
    first, and a file that lies in the project is never to be run. It reads this one repository."""
    if not sys.executable:
        raise NoAnswer(NO_ANSWER)
    command = [sys.executable, "-I", "-B", "-X", "utf8", os.path.join(HERE, "tool", "wiki.py"), "--no-beside", "--root", top] + args
    # No git takes a repository above this one for it, and none brings anything from elsewhere: the last word is for a git that does not know the one before it.
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=os.pathsep.join((os.path.dirname(top), top)), GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="none")
    # Files and no pipes: a pipe stays open as long as anything that the tool started has it, and Hermes would wait for it.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            tool = subprocess.Popen(command, cwd=HERE, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, ValueError):
            raise NoAnswer(NO_ANSWER) from None
        try:
            code = tool.wait(SECONDS)
        except subprocess.TimeoutExpired:
            raise NoAnswer(TOO_SLOW) from None
        finally:
            stop(tool)
        said = []
        for file in (out, err):
            file.seek(0)
            text = file.read(MOST_READ).decode("utf-8", "replace")
            said.append(text + "\n\nThere is more, but no more than this is read." if file.read(1) else text)
    return code == 0, said[0], said[1]


def ask(top, args):
    """What the tool says. A failure names no folder of the machine: a chat may have readers who are not to know them."""
    if not AT_ONCE.acquire(timeout=PATIENCE):
        raise NoAnswer(TOO_MANY)
    try:
        good, out, err = run(top, args)
    finally:
        AT_ONCE.release()
    if re.match(r"\S+: no wiki in ", err):
        raise NoAnswer(NO_WIKI)
    if re.search(r"^Traceback \(most recent call last\):", err, re.MULTILINE):
        raise NoAnswer(FAILED)
    err = re.sub(r"\Athe wiki of .*/\r?\n", "", err)   # which repository of a workspace is meant is said to agents, who then work in it
    if not good:
        home = os.path.expanduser("~")
        for folder, name in ((HERE + os.sep, ""), (top, os.path.basename(top) or top), (home, "~" if os.path.dirname(home) != home else home)):
            err = err.replace(folder, name).replace(folder.replace(os.sep, "/"), name)   # git on Windows writes /
        err = FOLDERS.sub("", err)
    return good, out, err


def first_page(top):
    good, out, err = ask(top, ["list", "--json"])
    try:
        listing = json.loads(out)
        counts = " · ".join("%d %s" % (count, status) for status, count in listing["counts"].items() if count) if listing["format"] == 1 else None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise NoAnswer(NOT_KNOWN if good else only_text(clean(err).strip()[:PART]) or NO_ANSWER) from None
    if counts is None:
        raise NoAnswer(NOT_KNOWN)
    return "%s\n\n%s" % (counts or "The wiki is empty.", HELP)


def reply(typed, folder):
    """The answer to /project-wiki with these words behind it, in a session with this folder."""
    if len(typed) > MOST_TYPED:
        return TOO_LONG
    typed = clean(typed).replace(BREAK, "")   # it comes along when a path is copied from an answer
    page = re.search(r"(?:^|\s)--page[\s=]+(\d{1,4})\s*$", typed, re.ASCII)
    typed, number = (typed[:page.start()], int(page.group(1))) if page else (typed, 1)
    skill = skill_meant(typed)
    if skill:
        return START.format(skill)
    args = arguments_of(typed)
    if args == "help":
        return HELP
    if has_pattern(args):
        return NO_PATTERN
    try:
        top = top_of(folder)
        if not args:
            return first_page(top)
        _, out, err = ask(top, args)
        return answer("\n".join(part for part in (out.rstrip(), err.rstrip()) if part), typed, number)
    except NoAnswer as e:
        return str(e)


# ---- Hermes

# The line for each skill in the list that every session of Hermes carries; it shows 60 letters of one.
LISTED = {"pages": "The project's own wiki: read before planning or a todo."}
# The other skills are started by a person alone. This keeps them out of that list; they load by their names all the same.
NOT_LISTED = {"metadata": {"hermes": {"fallback_for_tools": ["skill_view"]}}}


def described(path):
    """The description in the head of a SKILL.md."""
    with open(path, encoding="utf-8") as f:
        found = re.search(r"^description: *(.*)$", f.read(), re.MULTILINE)
    return found.group(1).strip().strip("\"'") if found else ""


def register(ctx):
    def handler(typed, **_):
        return reply(typed or "", ctx.session_cwd())   # never os.getcwd(): that is the folder of the gateway

    ctx.register_command("project-wiki", handler, description="The project's wiki: its todos, research, designs, decisions and log",
                         args_hint="[12 | words | tree | open | owner | changed ...]")
    skills = Path(HERE, "skills")
    for path in sorted(skills.glob("*/SKILL.md")) if skills.is_dir() else []:
        name = path.parent.name
        ctx.register_skill(name, path, LISTED.get(name) or described(path), {} if name in LISTED else NOT_LISTED)
