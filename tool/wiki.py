#!/usr/bin/env python3
"""project-wiki: the wiki of a project inside its own git repository. A page a todo; what is made from the pages is made here.

  python3 wiki.py new "title" (--asked "2030-03-04 10:20" | --from "source") < text    a new page with the next free number
  python3 wiki.py set N[/K] key value [key value ...]                                  keys of the head; "" takes a key out
  python3 wiki.py part N K (--add "title" [--waits W] | --done [--commits H,H] | --page [--lane X])
  python3 wiki.py reading N "title" --side S --who W --read "what, at which commit" --verdict V < text    a reading as a page, whole, and its line
  python3 wiki.py doc "title" --kind research [--todos 12,14] [--source S]... < text    a new document with its head
  python3 wiki.py show N[/K] [--head | --refs [--all]]    the page, its part and reading pages, its commits; --head: the state without the text;
                                               --refs: where else N is named; of a number below 100 without the word todo only with --all
  python3 wiki.py show NAME [--head]           a document, a day of decisions/ or log/, or a short file, by its path or a part of its name; --head: headings
  python3 wiki.py find WORD... [--kind K] [--json]    every page that holds all the words, those with them in the title first
  python3 wiki.py tree [WHAT]                  the wiki as a tree; `tree 5`: the pages 500 to 599; `tree research`, `tree decisions`: that branch whole
  python3 wiki.py list --json                  all of it as data, for other programs
  python3 wiki.py path N[/K]                   where the page lies
  python3 wiki.py link N[/K] --in FILE         the link to write into FILE (a path from the top of this repository)
  python3 wiki.py open                         every open todo, a line each
  python3 wiki.py owner [open|sent|owed|all]   what only the owner's word moves; with a word the others
  python3 wiki.py parked [--lane X]            what is written and not on the branch
  python3 wiki.py decisions [--todo N] [--grep W] [--last K]    the entries of decisions/, newest last; a single one whole
  python3 wiki.py changed [--since S] [--until S]    what changed since a day, "D T" or a commit (without it: today): new todos, status, parts,
                                               decisions, log, commits; up to the work tree, or to a second S
  python3 wiki.py docs [NAME]                  the documents with their size; with a part of a name: the headings of that one with their lines
  python3 wiki.py decide "title" --at "D T" --todos 12,14|none < text    an entry in the day's decisions
  python3 wiki.py log KIND "title" < text      an entry in today's log
  python3 wiki.py index FILE                   the made FILE (the list of open todos, the index of the documents, ...) as the pages give it now, to the screen
  python3 wiki.py pin                          writes the made files again; one that was changed by hand is left, saved whole and named
  python3 wiki.py check [--pin]                before every push and after every rebase: what the commits here would bring that is wrong;
                                               --pin: all that is wrong since the start
  python3 wiki.py subject OLD NEW              the last commit says todo NEW in its subject, not OLD: `subject 12 13`, `subject 12/3 12/4`; `check` prints it
                                               where it is needed
  python3 wiki.py pre-push                     the same for git's hook `pre-push`: only a push to the branch is asked
  python3 wiki.py init [--folder wiki] [--branch B] [--docs DIR] [--open-list FILE] [--utc-offset +02:00]    a new wiki; writes over nothing
  python3 wiki.py update                       brings the project's copy of this file and its how-to to this version
  python3 wiki.py sortcheck N                  for a page with `layout: migrated`, whose text came whole from an older list: whether all of that still stands in it

N/K is the page of part K of todo N. Reads the files as they lie on disk, `check` those of HEAD. Exit 0: done; 1: a finding, or a stop with one line
`wiki.py: <why>`; 2: wrong use. Needs only Python 3.9 and git.

With --root DIR in front of the command it works on the repository at DIR; without it on the one above the folder that this file lies in. Where DIR has no wiki
and exactly one repository in its first level, a submodule or a clone, has one, it works on that one and says so on standard error.

"The branch" is the one that counts as finished, as the remote has it: origin/main unless settings.json says another. The settings lie in the wiki's folder,
which is the first-level folder whose settings.json has the key `project_wiki`; every other key has a default (`Settings`).

How it is laid out: a tree is a mapping from path to text (`Tree`), read from a folder (`read_folder`) or from a revision
(`read_revision`), and everything below works on that mapping, so that it can hold two trees at once and one that lies in no repository.
"""
import argparse
import collections
import contextlib
import datetime
import difflib
import functools
import hashlib
import itertools
import json
import os
import posixpath
import re
import select
import shlex
import signal
import stat
import subprocess
import sys
import time
import unicodedata
import urllib.parse
try:
    import fcntl
except ImportError:
    fcntl = None
try:
    import msvcrt   # the lock of Windows
except ImportError:
    msvcrt = None

sys.dont_write_bytecode = True   # no __pycache__ beside this file: it would stand in every `git status`

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ME = os.path.basename(__file__)
VERSION = "1.2.0"
# {version: the first 12 digits of the sha256 of its file} of every older version: `update` knows by it whether a copy was changed by hand. At a release write
# in what this prints for the version before: git show v1.0.0:tool/wiki.py | sha256sum | cut -c1-12
RELEASED = {"1.0.0": "6fe08de6d4ef", "1.1.0": "4d86b4956c1b"}

KEYS = ("status", "lane", "id", "note", "title", "waits_for", "asked", "binds", "parked", "owed", "part", "reading", "layout")
STRINGS = ("note", "title", "asked", "parked", "owed")
NUMBERS = ("id", "reading")
LISTS = ("waits_for", "binds")
STATES = ("todo", "designed", "in-progress", "partly", "done", "dropped")
CLOSED = ("done", "dropped")
HEADS = ("Task", "Conditions", "Parts", "Record", "Record 2", "Limits", "Options", "Readings", "See also", "Before the migration")

WORD = r"[A-Za-z0-9][A-Za-z0-9_./-]*"
KEY = r"(?:\d{1,9}[a-z]?|[a-z]\d{0,9})"   # 3, 3b, b, b2
HASH = r"(?:[0-9a-f]{64}|[0-9a-f]{7,40})"   # 64 digits: a repository of sha256


class Stop(Exception):
    """Why something cannot be done or read. `line` is the line of the file it is about, 0 for none."""

    def __init__(self, why, line=0):
        super().__init__(why)
        self.line = line


class NoWiki(Stop):
    """The repository has no settings of a wiki."""


class WrongUse(Exception):
    """The command was called in a way it does not have: exit 2."""


# ---- the settings of a project

FORMAT = 1   # of settings.json; a tool that does not know it stops
DEFAULTS = {
    "name": "here",                                # what this repository is called beside the others, in the output and in a subject: `Todo 5 (here)`
    "remote": "origin", "branch": "main",          # what counts as finished
    "docs": "",                                    # the folder of the documents; "": docs/ in the wiki
    "open_list": "TODO.md", "open_list_line": "",  # the made list of open todos, and a line of the project's own at its top
    "front_page": "",                              # a second front page at the top of the repository, e.g. STATUS.md
    "no_code": ["CHANGELOG.md", "README.md"],      # files, and folders with a / at the end, that are no code, beside the wiki and the documents
    "utc_offset": "",                              # of every time in the wiki, as +02:00; "": the machine's own
    "channel": "",                                 # where the owner writes: `**Owner, <channel> D T**`
    "translate": "",                               # his words in this script (Greek, Cyrillic ...) need a line `Translation: "`
    "beside": [],                                  # repositories beside this one, whose commits the pages name: {"name", "path", "env", "todos"}
    "turn": False,                                 # who pushes code waits for a turn first; `check` then says of each push whether it needs one
    "bare_numbers": False,                         # in the plan, the lanes and owner.md a number of three digits or more names a todo without the word
    "tool": "",                                    # the project's copy of this file; "": wiki.py in the wiki
    "start": "",                                   # the file whose commit the checks count from; "": start.json in the wiki
}
BRANCH_NAME = r"[A-Za-z0-9][A-Za-z0-9_./-]*"
Beside = collections.namedtuple("Beside", "name path env todos")
Beside.__doc__ = """A repository beside this one. `path` is where it lies, from the top of this one; "": it is the one that has this one as a submodule. `env` is the
environment variable that says another place. `todos`: its commits name todos of this one as `Todo N (<name of this one>)`; else it is only asked for hashes."""


def is_gits(path):
    """Whether a part of the path is git's own folder, by any name that some system takes for it: .GIT, `.git `, GIT~1, one with a letter nobody sees."""
    seen = "".join(c for c in path if unicodedata.category(c) != "Cf").lower()
    return any(re.fullmatch(r"\.git[. ]*|git~\d+[. ]*", part) for part in seen.split("/"))


def inner_path(key, path):
    """A path of the settings, which stays inside the repository. All but those of `no_code` stand in commands that are printed, so they hold nothing that
    a shell would take for more than a name."""
    good = isinstance(path, str) and re.fullmatch(r"[^\\:*?\"<>|\x00-\x1f]+", path) and posixpath.normpath(path) == path
    if not good or path == "." or path.startswith(("/", "..", "-")) or is_gits(path):
        raise Stop("%s: %r is no path inside this repository, written with /" % (key, path))
    if key != "no_code" and re.search(r"[\s$`;&'!(){}\[\]#~]", path):
        raise Stop("%s: %r has a blank, or a character that a shell reads as more than a name" % (key, path))
    return path


class Settings:
    """What stands in <folder>/settings.json, with the defaults, and what follows from it: the names of files and the patterns that hold them."""

    def __init__(self, folder="wiki", said=None):
        said = dict(said or {"project_wiki": FORMAT})
        if said.pop("project_wiki", None) != FORMAT:
            raise Stop("project_wiki: not %d, which is all that this version (of %s) reads" % (FORMAT, ME))
        for key, value in said.items():
            if key not in DEFAULTS:
                raise Stop("unknown key %s" % key)
            if type(value) is not type(DEFAULTS[key]):
                raise Stop("%s: %r is no %s" % (key, value, {str: "string", bool: "true or false", list: "list"}[type(DEFAULTS[key])]))
        said = dict(DEFAULTS, **said)
        for key in ("name", "remote", "branch"):   # words that go to git: nothing it could take for an option or for an address
            if not re.fullmatch(BRANCH_NAME if key == "branch" else r"[A-Za-z0-9][A-Za-z0-9_.-]*", said[key]):
                raise Stop("%s: %r is no name" % (key, said[key]))
        self.folder, self.name = inner_path("folder", folder), said["name"]
        self.turn, self.bare_numbers = said["turn"], said["bare_numbers"]
        self.remote, self.branch, self.counted = said["remote"], said["branch"], said["remote"] + "/" + said["branch"]
        self.docs = inner_path("docs", said["docs"] or self.at("docs"))
        if self.docs == self.folder:
            raise Stop("docs: the documents need a folder of their own")
        self.open_list, self.front = inner_path("open_list", said["open_list"]), said["front_page"] and inner_path("front_page", said["front_page"])
        self.tool = inner_path("tool", said["tool"] or self.at("wiki.py"))
        self.start = inner_path("start", said["start"] or self.at("start.json"))
        for key in ("open_list_line", "channel", "translate"):
            if said[key]:
                check_string(key, said[key])
        self.open_line, self.channel, self.translate = said["open_list_line"], said["channel"], said["translate"]
        if said["utc_offset"] and not re.fullmatch(r"[+-](?:0\d|1[0-4]):[0-5]\d", said["utc_offset"]):
            raise Stop("utc_offset: %r is not of the form +02:00" % said["utc_offset"])
        self.zone = datetime.datetime.strptime(said["utc_offset"], "%z").tzinfo if said["utc_offset"] else None
        self.no_code = said["no_code"]
        for p in self.no_code:
            inner_path("no_code", p[:-1] if isinstance(p, str) and p.endswith("/") else p)
        self.beside = [self.read_beside(b) for b in said["beside"]]
        self.patterns()

    @staticmethod
    def read_beside(b):
        known = {"name": "", "path": "", "env": "", "todos": False}
        good = isinstance(b, dict) and not set(b) - set(known) and all(type(v) is type(known[k]) for k, v in b.items())
        if not good or not re.fullmatch(WORD, b.get("name", "")):
            raise Stop('beside: not of the form {"name": "server", "path": "../server", "env": "SERVER_DIR", "todos": true}: %r' % (b,))
        return Beside(**dict(known, **b))

    def at(self, path):
        """A path in the wiki, from the top of the repository."""
        return self.folder + "/" + path

    def patterns(self):
        top, docs, start = re.escape(self.folder + "/"), re.escape(self.docs + "/"), posixpath.dirname(self.start)
        some = lambda paths: "|".join(re.escape(p) for p in paths)
        self.index, self.allow, self.howto = self.docs + "/INDEX.md", self.at("check-allow.txt"), self.at("HOWTO.md")
        self.owner, self.plan = self.at("owner.md"), self.at("plan.md")
        self.short = (self.at("lanes.md"), self.plan, self.owner)
        self.top_files = [p for p in (self.open_list, self.front) if p]
        self.front_pages = self.top_files[1:] + [self.at("README.md")]
        self.page = re.compile(top + r"(\d{2,})xx/([^/]+)\.md")
        self.made = re.compile(some(self.top_files + [self.index, self.at("README.md"), self.at("waiting.md")]) + "|" + top + r"\d{2,}xx/README\.md")
        # What is never changed: old files that were brought in, the start, and what lies beside it in a folder of its own.
        beside_start = [start + "/"] if start not in ("", self.folder) else []
        self.history = re.compile(some([self.at("archive/")] + beside_start) + "|" + re.escape(self.start) + r"\Z")
        self.days = re.compile(top + "(?:decisions|log)/")
        self.day_file = re.compile(self.days.pattern + r"[^/]+\.md")
        self.asked_for = re.compile("%s|%s|%s|%s" % (self.day_file.pattern, some(self.short), re.escape(self.at("archive/")) + r".+\.(?:md|txt)",
                                                     "(?:%s)" % (some(beside_start) or r"\Z.") + r"[^/]+\.tsv"))
        self.lost = re.compile(r"(?!%s|%s|%s)%s(?:.*/)?\d{4,}-[^/]*$" % (docs, self.history.pattern, self.days.pattern, top))
        self.docs_named = re.compile(r"(?<![\w/])%s[A-Za-z0-9_./-]+\.md\b" % docs)
        self.not_code = re.compile("|".join([top, docs] + [re.escape(p) + ("" if p.endswith("/") else "$") for p in self.top_files + self.no_code]))
        self.subject = re.compile(r"todos? (%s)(?: \(%s\))?" % (NUMBER_LIST, re.escape(self.name)), re.IGNORECASE)
        # Whoever changes these words: `pin` first; then change them, take the made files away and `pin` again. A line 1 with other words was changed by hand.
        self.line_1 = "Made by %s from the pages under %s/ (sum %%s). Do not edit: write into the page of the todo, see %s." % (
            self.tool, self.folder, self.howto)
        self.line_2 = "As of the last pin. For now: %s open. One todo by its number, done or not: %s show N." % (self.tool, self.tool)
        self.line_2_docs = "For the lines of a document: %s docs NAME." % self.tool


def settings_in(root, must=True):
    """The settings of the project at `root`: those of the one first-level folder that has a settings.json with the key `project_wiki`."""
    found = []
    for folder in sorted(os.listdir(root)):
        path = os.path.join(root, folder, "settings.json")
        if folder.startswith(".") or os.path.islink(os.path.join(root, folder)) or not os.path.isfile(path):
            continue
        text = read_file(path)
        if '"project_wiki"' not in text:
            continue
        try:
            found.append(Settings(folder, json.loads(text.lstrip("\ufeff"))))
        except (ValueError, RecursionError) as e:
            raise Stop("%s/settings.json: no JSON: %s" % (folder, e)) from None
        except (Stop, TypeError) as e:
            raise Stop("%s/settings.json: %s" % (folder, e)) from None
    if len(found) > 1:
        raise Stop("two wikis in %s: %s" % (root, ", ".join(s.folder + "/settings.json" for s in found)))
    if not found and must:
        raise NoWiki("no wiki in %s: make one with: python3 %s --root %s init" % (root, shlex.quote(os.path.abspath(__file__)), shlex.quote(root)))
    return found[0] if found else None


def project_at(root):
    """(the top of the project, its settings) for a `root` that somebody named: where it has no wiki itself, the one repository in its first level that has
    one, a submodule or a clone. No link is followed."""
    settings, below = settings_in(root, must=False), []
    if settings:
        return root, settings
    for folder in sorted(os.listdir(root)):
        path = os.path.join(root, folder)
        if not os.path.islink(path) and os.path.lexists(os.path.join(path, ".git")) and not os.path.islink(os.path.join(path, ".git")):
            try:
                inner = settings_in(path, must=False)
            except Stop as e:
                inner = e   # a wiki too: if it is the only one, its fault is what there is to say
            except OSError:
                continue   # a folder that may not be read is none that can be meant
            if inner:
                below.append((folder, path, inner))
    if len(below) > 1:
        raise Stop("more than one repository in %s has a wiki: %s: start in one of them, or name it with --root" % (root, ", ".join(b[0] + "/" for b in below)))
    if not below:
        return root, settings_in(root)
    folder, path, inner = below[0]
    if isinstance(inner, Stop):
        raise Stop("%s/%s" % (folder, inner))
    print("the wiki of %s/" % folder, file=sys.stderr)
    return path, inner


S = None   # the settings that everything below works by


def use(settings):
    global S
    S = settings


# ---- the repositories, git

Place = collections.namedtuple("Place", "root beside branch")
Place.__doc__ = """The repository at `root` with those beside it: {name: path}, None for one that is not there. `branch` is the revision that
counts as finished: the branch as the remote has it; HEAD while this clone has nothing of the remote, since then nobody else has a commit of it."""
Commit = collections.namedtuple("Commit", "hash date subject")


def place_of(root, others=True):
    """Without `others` the repositories beside it count as not there."""
    beside, branch = {}, S.counted
    for b in S.beside:
        path = os.environ.get(b.env) if b.env else None
        path = path or (os.path.join(root, b.path) if b.path else repository_above(root))
        beside[b.name] = os.path.normpath(path) if path and others and os.path.exists(os.path.join(path, ".git")) else None
    try:
        if not is_shallow(root) and not git(root, "for-each-ref", "--count=1", "refs/remotes/" + S.remote).strip():
            branch = "HEAD"
    except (Stop, OSError):
        pass   # no repository, or no git: who asks for commits says so
    return Place(os.path.abspath(root), beside, branch)


def has_commit(repo):
    return bool(git(repo, "rev-list", "-1", "--all").strip())


def repository_above(root):
    """The repository that has this one as a submodule, or None. A linked work tree lies elsewhere, but its file .git names where it belongs."""
    above, link = os.path.dirname(os.path.abspath(root)), os.path.join(root, ".git")
    if os.path.exists(os.path.join(above, ".gitmodules")):
        return above
    m = re.match(r"gitdir: (.+)/\.git/modules/", read_file(link)) if os.path.isfile(link) else None
    return os.path.normpath(os.path.join(root, m.group(1))) if m else None


def git_env():
    """The environment for git. Inside a hook git sets GIT_DIR and its like, and they would beat `-C`."""
    return {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX")}


# What the settings of a machine would change in what is read here; and nothing that they name is run.
PLAIN = ("log.showSignature=false", "log.follow=false", "log.diffMerges=separate", "i18n.logOutputEncoding=UTF-8", "color.ui=false", "core.fsmonitor=false")
PLAIN_GIT = [w for s in PLAIN for w in ("-c", s)]


def git_bytes(repo, *args, stdin=b""):
    r = subprocess.run(["git", "-C", repo] + PLAIN_GIT + list(args), input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=git_env())
    if r.returncode:
        said = r.stderr.decode("utf-8", "replace").strip().split("\n")[0]
        word = next(a for a in args if a != "-c" and "=" not in a)
        raise Stop("git %s in %s: %s" % (word, repo, said or "exit %d" % r.returncode))
    return r.stdout


def git(repo, *args):
    """What `git -C repo args` prints. Stops when git does."""
    return git_bytes(repo, *args).decode("utf-8", "surrogateescape")


def git_or(repo, other, *args):
    """What git prints, or `other` when it stops."""
    try:
        return git(repo, *args)
    except Stop:
        return other


def git_dir(root):
    """The folder in which git keeps what belongs to this work tree; "" where there is no repository or no git."""
    try:
        return git_or(root, "", "rev-parse", "--absolute-git-dir").strip()
    except OSError:
        return ""


def commits(repo, rev=None, *limits):
    """Every commit of `rev` (without it: of the branch), newest first; one git process. `limits` are more words for git, like --since."""
    out = git(repo, "log", "--format=%H%x00%ad%x00%s", "--date=format:%Y-%m-%d %H:%M", *limits, rev or S.counted, "--")
    return [Commit(*line.split("\0", 2)) for line in out.split("\n") if line]


def commit_of(repo, rev):
    """The full hash of a commit, by any name git knows."""
    try:
        return git(repo, "rev-parse", "--verify", "--quiet", rev + "^{commit}").strip()
    except Stop:
        raise Stop("no commit %s in %s" % (rev, repo)) from None


def read_blobs(repo, names):
    """The texts of these blobs (a hash, or `revision:path`) with one git process; None for one that is not there."""
    out, at, texts = git_bytes(repo, "cat-file", "--batch", stdin=as_bytes("".join(n + "\n" for n in names))), 0, []
    for _ in names:   # each answer is "<hash> blob <size>\n<the bytes>\n", or "<name> missing\n"
        start = out.index(b"\n", at) + 1
        if out[at:start].endswith(b" missing\n"):
            texts.append(None)
            at = start
            continue
        at = start + int(out[at:start].split(b" ")[2])
        texts.append(out[start:at].decode("utf-8", "surrogateescape"))
        at += 1
    return texts


REFSPEC = "+refs/heads/%s:refs/remotes/%s/%s"   # said whole: a clone of one branch alone keeps no other one by itself


def fetch_branch(repo):
    """Brings the branch up to date as the remote has it. False when it could not within 20 s; it never asks for a password."""
    env = git_env()
    ssh = env.get("GIT_SSH_COMMAND") or git_or(repo, "", "config", "--get", "core.sshCommand").strip()   # in the order in which git looks
    ssh = ssh or ("" if env.get("GIT_SSH") else "ssh")
    if ssh and "plink" not in ssh.lower():   # that one has no such option
        env["GIT_SSH_COMMAND"] = ssh + " -o BatchMode=yes"
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        quiet = subprocess.DEVNULL
        call = ["git", "-C", repo, "fetch", "-q", S.remote, REFSPEC % (S.branch, S.remote, S.branch)]
        return subprocess.run(call, stdin=quiet, stdout=quiet, stderr=quiet, env=env, timeout=20).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def has_remote(repo):
    try:
        return S.remote in git(repo, "remote").split("\n")
    except Stop:
        return True   # no repository: the fetch says so


# ---- a tree of files

def as_bytes(text):
    """The bytes of a text that was read here; what was no UTF-8 comes out as it was."""
    return text.encode("utf-8", "surrogateescape")


def size(text):
    return len(as_bytes(text))


PATIENCE = 5   # seconds


def patiently(do):
    """Does it. Windows refuses a file for as long as another program has it open, a reader or one that looks for viruses: there it is tried again
    for a while."""
    end = time.monotonic() + PATIENCE
    while True:
        try:
            return do()
        except PermissionError:
            if os.name != "nt" or time.monotonic() >= end:
                raise
            time.sleep(0.05)


def read_file(path):
    with patiently(lambda: open(path, encoding="utf-8", errors="surrogateescape", newline="")) as f:
        return f.read()


class Tree(dict):
    """path -> text of the wiki's files and of those made from them. `paths` holds every path the tree has, also of files that are not read: of a
    revision all of them, of a folder those of the wiki and the documents. A byte that is no UTF-8 is kept as a lone surrogate, so that a sum
    or a comparison still sees the file as it is."""

    def __init__(self, *args):
        super().__init__(*args)
        self.paths = set(self)


def is_read(path):
    """Whether the text of this path belongs in a tree."""
    if path.startswith(S.docs + "/"):
        return path.endswith(".md")
    return path in S.top_files or path.startswith(S.folder + "/")


def read_folder(root):
    """The tree that lies in the folder `root`."""
    tree = Tree()
    found, real = [f for f in S.top_files if os.path.isfile(os.path.join(root, f))], os.path.realpath(root)
    for top in [S.folder] + ([] if S.docs.startswith(S.folder + "/") else [S.docs]):
        for folder, below, files in os.walk(os.path.join(root, top)):
            below[:] = [d for d in below if not d.startswith(".")]   # .obsidian, .trash
            files = [os.path.join(folder, f) for f in files if not f.startswith(".")]
            found += [os.path.relpath(f, root).replace(os.sep, "/") for f in files if os.path.isfile(f)]   # no link that points at nothing
    tops = tuple(os.path.join(os.path.realpath(os.path.join(root, top)), "") for top in (S.folder, S.docs))

    def is_ours(path):
        """No link leads out of the repository or into .git, and a file that is one leads to a page or a document: not to an .env that git ignores."""
        whole = os.path.join(root, path)
        target = os.path.realpath(whole)
        if not target.startswith(os.path.join(real, "")) or is_gits(os.path.relpath(target, real).replace(os.sep, "/")):
            return False
        return not os.path.islink(whole) or target.endswith(".md") and target.startswith(tops)
    found = list(filter(is_ours, found))
    tree.paths = set(found)
    for path in sorted(filter(is_read, found)):
        text = read_file(os.path.join(root, path))
        # git may check files out with the line ends of Windows (core.autocrlf, also in a folder that Linux reads) and commits them without. What is history
        # has sums of its bytes, and is changed only where git does it for every file.
        tree[path] = plain_ends(text) if os.linesep == "\r\n" or not S.history.match(path) else text
    return tree


TEXTS = {}   # blob -> its text: the trees that one command compares have nearly all of them in common


def read_revision(repo, rev):
    """The tree of a revision, with two git processes however many pages it has."""
    tree, blobs = Tree(), []
    for entry in git(repo, "ls-tree", "-r", "-z", rev).split("\0"):
        if entry:
            what, path = entry.split("\t", 1)
            tree.paths.add(path)
            if what.split(" ")[1] == "blob" and is_read(path):
                blobs.append((path, what.split(" ")[2]))
    new = sorted({blob for _, blob in blobs} - set(TEXTS))
    texts = read_blobs(repo, new)
    if None in texts:   # git was not to fetch them, or could not
        raise Stop("this clone was made without all the old texts, and they did not come: git fetch --refetch --no-filter brings them")
    TEXTS.update(zip(new, texts))
    tree.update((path, TEXTS[blob]) for path, blob in blobs)
    return tree


def write_files(root, files):
    """Writes {path: text} below `root`, each to a temporary name first, so that nobody ever reads half a file."""
    done, places = [], {path: os.path.split(os.path.normpath(os.path.join(os.path.realpath(root), path))) for path in files}
    for path, (folder, _) in places.items():
        if os.path.realpath(folder) != folder:   # what lies there was not read, and it may be outside this repository
            raise Stop("%s lies behind a link: not written" % path)
    for path, text in files.items():
        folder, name = places[path]
        part, is_mine = os.path.join(folder, ".%s.%s.tmp" % (name, os.urandom(8).hex())), False
        try:
            os.makedirs(folder, exist_ok=True)
            # "x": only a file that is not there yet. A link that lies there, brought by the repository, would lead the text to where it points.
            with open(part, "x", encoding="utf-8", errors="surrogateescape", newline="") as f:
                is_mine = True
                f.write(text)
            patiently(lambda: os.replace(part, os.path.join(folder, name)))
        except BaseException as e:
            if is_mine and os.path.exists(part):
                os.remove(part)
            if isinstance(e, OSError):
                raise Stop("%s cannot be written: %s%s" % (path, e.strerror, "; written before it: " + ", ".join(done) if done else "")) from None
            raise
        done.append(path)


WAIT = 30   # seconds: `new` may hold the lock for the 20 of its fetch


@contextlib.contextmanager
def only_writer(root):
    """One command at a time reads and writes the wiki at `root`; without it the second of two would write over what the first one wrote.
    The lock is on the folder. Windows locks only files: there it is on one of git's own folder, which no commit sees."""
    held = None
    if fcntl:
        held, lock, taken = os.open(root, os.O_RDONLY), lambda: fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB), BlockingIOError
    elif msvcrt and git_dir(root):
        held = os.open(os.path.join(git_dir(root), "project-wiki.lock"), os.O_RDWR | os.O_CREAT, 0o666)
        lock, taken = lambda: msvcrt.locking(held, msvcrt.LK_NBLCK, 1), OSError
    end = time.monotonic() + WAIT
    try:
        while held is not None:
            try:
                lock()
                break
            except taken:
                if time.monotonic() >= end:
                    raise Stop("another command has been writing here for %d s: nothing written, try again" % WAIT) from None
                time.sleep(0.05)
        yield
    finally:
        if held is not None:
            os.close(held)   # and with it the lock goes


# ---- the head of a page

TURNS = re.compile("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def check_string(key, s):
    if not isinstance(s, str) or not 1 <= len(s) <= 400:
        raise Stop("value of %s: not a string of 1 to 400 characters" % key)
    if "|" in s:
        raise Stop("value of %s: a pipe" % key)
    if any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in s):   # control, no UTF-8, the two line breaks of Unicode
        raise Stop("value of %s: a control character or a line break" % key)
    if TURNS.search(s):
        raise Stop("value of %s: a sign that nobody sees and that turns the direction of the text" % key)
    if key == "note" and re.search(r"[\[\]]", s):
        raise Stop("value of note: a square bracket")   # the made list of open todos puts the note between two


def check_value(key, v):
    """Stops when `v` is no value the head may carry under `key`."""
    if key in STRINGS:
        return check_string(key, v)
    if key in LISTS and (not isinstance(v, list) or not v):
        raise Stop("value of %s: no list, or an empty one" % key)
    if key == "binds":
        for s in v:
            check_string(key, s)
        return None
    for s in v if key == "waits_for" else [v]:
        if key in NUMBERS and not re.fullmatch(r"[1-9][0-9]*", str(s)):
            raise Stop("value of %s: %r is no number" % (key, s))
        if not re.fullmatch(WORD, str(s)):
            raise Stop("value of %s: %r is no word" % (key, s))
    if key == "status" and v not in STATES:
        raise Stop("value of status: %r is none of %s" % (v, ", ".join(STATES)))
    if key == "part" and not re.fullmatch(KEY, v):
        raise Stop("value of part: %r is no key of a part" % v)
    if key == "layout" and v != "migrated":
        raise Stop("value of layout: %r is not migrated" % v)
    return None


def write_value(key, v):
    if key == "waits_for":
        return "[%s]" % ", ".join(v)
    return json.dumps(v, ensure_ascii=False) if key in STRINGS or key == "binds" else str(v)


def write_head(head):
    """The head as text, both lines `---` with it. Stops on what a head may not carry."""
    for key in head:
        if key not in KEYS:
            raise Stop("unknown key %s" % key)
        check_value(key, head[key])
    return "---\n%s---\n" % "".join("%s: %s\n" % (k, write_value(k, head[k])) for k in KEYS if k in head)


def read_value(key, text):
    if key in STRINGS or key == "binds":
        return json.loads(text)
    if key == "waits_for":
        return text[1:-1].split(", ")
    return int(text) if key in NUMBERS else text


def read_head(text):
    """-> (head, the text behind it). A head is good when writing it again gives the same bytes; that one rule refuses another order,
    single quotes, comments and stray blanks."""
    end = text.find("\n---\n", 3)
    if not text.startswith("---\n") or end < 0:
        raise Stop("no head", 1)
    head, written = {}, text[4:end]
    for n, line in enumerate(written.split("\n"), 2):
        key, colon, value = line.partition(": ")
        if not colon or key not in KEYS:
            raise Stop("unknown key, or no line `key: value`: %s" % line[:60], n)
        if key in head:
            raise Stop("the key %s stands twice" % key, n)
        try:
            head[key] = read_value(key, value)
            check_value(key, head[key])
        except (ValueError, RecursionError):
            raise Stop("value of %s: not in the written form: %s" % (key, value[:60]), n) from None
        except Stop as e:
            raise Stop(str(e), n) from None
        if write_value(key, head[key]) != value:
            raise Stop("value of %s: not in the written form: %s" % (key, value[:60]), n)
    if write_head(head) != "---\n%s\n---\n" % written:
        raise Stop("the keys of the head are not in their order: %s" % ", ".join(k for k in KEYS if k in head), 1)
    return head, text[end + 5:]


# ---- text brought in from an older file (a page with `layout: migrated`), whose broken lines are joined again; and what of a text is outside fences

FENCE = re.compile(r" *(`{3,}|~{3,})([^`]*)$")


def continues(line):
    """Whether a line belongs to the one before it: it begins with exactly one blank."""
    return len(line) > 1 and line[0] == " " and line[1] != " "


def join(lines):
    """Lines that were broken, as the old lines again."""
    out = []
    for line in lines:
        if out and continues(line):
            out[-1] += line
        else:
            out.append(line)
    return out


def fenced(lines):
    """-> (for each line whether it stands in a fence, the index of a fence that is never closed or -1)"""
    out, mark, opened = [], "", -1
    for n, line in enumerate(lines):
        m = FENCE.match(line)
        out.append(bool(mark or m))
        if not mark and m:
            mark, opened = m.group(1), n
        elif mark and m and m.group(1).startswith(mark) and not m.group(2).strip():
            mark, opened = "", -1
    return out, opened


Span = collections.namedtuple("Span", "line text starts")
Span.__doc__ = """One line of text, or a broken one joined again. `line` is the number of its first line in the file; `starts` [(offset in the text,
number of the line)] says where each of its lines begins."""


def spans(text, first=1, fences=False):
    """The text outside fences (with `fences` also what is inside) as Spans. `first` is the number of the text's first line in its file."""
    out, lines, apart = [], text.split("\n"), True   # apart: nothing stands before the line that it could belong to
    for n, (line, fence) in enumerate(zip(lines, fenced(lines)[0]), first):
        if fence and not fences:
            apart = True
        elif continues(line) and not apart and not fence:
            before = out[-1]
            before.starts.append((len(before.text), n))
            out[-1] = before._replace(text=before.text + line)
        else:
            out.append(Span(n, line, [(0, n)]))
            apart = line == "" or fence
    return out


def line_at(span, offset):
    """The number of the line that holds this offset of the span's text."""
    return max(n for start, n in span.starts if start <= offset)


def plain_lines(text, first=1):
    """[(line number, text)]: the text outside fences, broken old text joined under the number of its first line. `first` is the number
    of the text's first line in its file (`Page.first` for a body)."""
    return [(s.line, s.text) for s in spans(text, first)]


# ---- names

NAME = re.compile(r"(\d{4,})-(?:p(%s)-|r(\d+)-)?.+" % KEY)


def words_of_title(title):
    """What of a title can stand in the name of a file; "" when nothing can."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", title) if not unicodedata.combining(c))   # an e with an accent is an e
    s = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    if len(s) > 32:
        s = s[:s.rfind("-", 0, 33)] if "-" in s[8:33] else s[:32]
    return s


def slug(title):
    """The name of a page from its title."""
    s = words_of_title(title)
    return "todo-" + s if re.match(r"(?:p%s|r\d+)-" % KEY, s) else s or "todo"   # "P2P trading" would be read as the page of part 2p


def page_path(number, title, part=None, reading=None):
    """The path of a new page."""
    kind = "p%s-" % part if part else "r%s-" % reading if reading else ""
    return S.at("%02dxx/%04d-%s%s.md" % (number // 100, number, kind, slug(title)))


def is_page(path):
    m = S.page.fullmatch(path)
    return bool(m) and m.group(2) != "README"


def is_reading(path):
    return is_page(path) and name_says(path)[2] is not None


def as_target(path):
    """A path as the target of a link: what Markdown would read as more than a letter of it stands as %20 and its like."""
    return re.sub(r"[ ()<>%#?`\\]", lambda c: urllib.parse.quote(c.group()), path)


def link_to(path, source, text):
    """The Markdown link to `path` as it is written in the file `source`; both are paths from the top of the repository."""
    return "[%s](%s)" % (text, as_target(posixpath.relpath(path, posixpath.dirname(source) or ".")))


TARGET = r"(?:<([^<>\n]+)>|((?:[^()\s<>]|\([^()\s<>]*\))+))"   # <with blanks>, or without them and with brackets in pairs
LINK = re.compile(r"\]\(" + TARGET)


def linked_path(source, target):
    """The path that a link in the file `source` points at, without what stands behind a `#`. `/docs/x.md` begins at the top of the repository."""
    file = urllib.parse.unquote(target.partition("#")[0])
    return posixpath.normpath(posixpath.join("" if file.startswith("/") else posixpath.dirname(source), file.lstrip("/"))) if file else source


def links_of(page):
    """The paths that the lines of a page link to."""
    return {linked_path(page.path, m.group(1) or m.group(2)) for span in spans(page.body) for m in LINK.finditer(span.text)}


# ---- the body of a page

Part = collections.namedtuple("Part", "key done title waits commits page line at end")
Part.__doc__ = """A line under Parts. `done` is True, False, or None when the part has a page of its own: then that page's head has the state and
`page` is the link's target. `line` is its line in the file; block[at:end] is the line with what is indented under it."""
ENDING = r"(?: \u00b7 commits: (?P<commits>`%s`(?:, `%s`)*))?" % (HASH, HASH)
BOX = re.compile(r"- \[(?P<box>[ x])\] part (?P<key>%s): (?P<title>.+?)(?: \u00b7 waits: (?P<waits>%s(?:, %s)*))?%s" % (KEY, WORD, WORD, ENDING))
OWN_PAGE = re.compile(r"- part (?P<key>%s): \[(?P<title>.+)\]\((?P<page>[^()\s]+\.md)\)%s" % (KEY, ENDING))


def read_part(line):
    """One line of Parts -> Part, or None."""
    box, own = BOX.fullmatch(line), OWN_PAGE.fullmatch(line)
    m = box or own
    if not m or re.search(r" \u00b7 (?:waits|commits): ", m.group("title")):
        return None
    waits = (box.group("waits") or "").split(", ") if box else []
    return Part(m.group("key"), box.group("box") == "x" if box else None, m.group("title"), [w for w in waits if w],
                re.findall(HASH, m.group("commits") or ""), own.group("page") if own else None, 0, 0, 0)


def write_part(part):
    """The line of a part. Stops when it would not be read as this part again."""
    if part.page:
        line = "- part %s: [%s](%s)" % (part.key, part.title, part.page)
    else:
        line = "- [%s] part %s: %s" % ("x" if part.done else " ", part.key, part.title)
    line += " \u00b7 waits: " + ", ".join(part.waits) if part.waits else ""
    line += " \u00b7 commits: " + ", ".join("`%s`" % h for h in part.commits) if part.commits else ""
    check_string("title", part.title)
    if read_part(line) != part._replace(line=0, at=0, end=0):
        raise Stop("no line of a part: %s" % line[:120])
    return line


class Page:
    """A page that was read: `path`, `head` (key -> value), `body` (its text behind the head, as it was), `first` (the line of the file the
    body begins at), `blocks` (head of the body -> its lines), `starts` (head -> the line of the file of the first of them), `parts`."""

    def __init__(self, path, head, body):
        self.path, self.head, self.body, self.first = path, head, body, len(head) + 3
        self.blocks, self.starts = read_blocks(body, self.first)
        self.parts = read_parts(self.blocks.get("Parts", []), self.starts.get("Parts", 0))

    @property
    def label(self):
        """12, 12/2 for the page of part 2, 12/r1 for reading 1."""
        h = self.head
        return "%d%s" % (h["id"], "/" + h["part"] if "part" in h else "/r%d" % h["reading"] if "reading" in h else "")

    def text(self):
        """The page as it is written, from `head` and `blocks`."""
        return write_head(self.head) + write_blocks(self.blocks)


def read_blocks(body, first):
    lines, blocks, starts, last = body.split("\n"), {}, {}, None
    fence, opened = fenced(lines)
    if opened >= 0:
        raise Stop("a fence that is never closed", first + opened)
    for n, line in enumerate(lines):
        if line.startswith("## ") and not fence[n]:
            name = line[3:]
            if name not in HEADS or name in blocks:
                raise Stop("the head %s: %s" % (line[:60], "a second time" if name in blocks else "not one of a page"), first + n)
            if last and HEADS.index(name) < HEADS.index(last):
                raise Stop("the head %s: it stands before ## %s" % (line, last), first + n)
            last, blocks[name], starts[name] = name, [], first + n + 1
        elif last:
            blocks[last].append(line)
        elif line:
            raise Stop("text before the first head", first + n)
    for name, block in blocks.items():
        while block and not block[-1]:
            block.pop()
        while block and not block[0]:
            del block[0]
            starts[name] += 1
    return blocks, starts


def write_blocks(blocks):
    return "".join("\n## %s\n\n%s\n" % (h, "\n".join(blocks[h])) for h in HEADS if blocks.get(h))


def read_parts(block, first):
    out, fence = [], fenced(block)[0]
    for n, line in enumerate(block):
        if fence[n] or not re.match(r"- (?:\[|part )", line):
            continue
        part = read_part(line)
        if not part:
            raise Stop("a line of Parts that is no part: %s" % line[:80], first + n)
        if part.key in [p.key for p in out]:
            raise Stop("part %s stands twice" % part.key, first + n)
        end = n + 1
        while end < len(block) and (not block[end] or block[end].startswith(" ")):
            end += 1
        while not block[end - 1]:
            end -= 1
        out.append(part._replace(line=first + n, at=n, end=end))
    return out


def read_page(path, text):
    """The page at `path`, or a Stop with the line: everything check 1 asks of one page."""
    if text.startswith("\ufeff"):
        raise Stop("a byte order mark", 1)
    for n, line in enumerate(text.split("\n"), 1):
        if "\r" in line:
            raise Stop("a carriage return: the lines of a page end in \\n alone", n)
        if re.search("[\ud800-\udfff]", line):
            raise Stop("a byte that is no UTF-8", n)
    head, body = read_head(text)
    needed = ("id", "title") if "reading" in head else ("status", "id", "title")
    missing = [k for k in needed if k not in head]
    if missing:
        raise Stop("the head has no %s" % " and no ".join(missing), 1)
    if "part" in head and "reading" in head:
        raise Stop("the head has both part and reading", 1)
    name, number = NAME.fullmatch(posixpath.basename(path)[:-3]), head["id"]
    if not name:
        raise Stop("the name of the file is not NNNN-<name>.md", 1)
    if name.group(1) != "%04d" % number or S.page.fullmatch(path).group(1) != "%02d" % (number // 100):
        raise Stop("id %d does not fit the name or the folder of the file" % number, 1)
    if name.group(2) != head.get("part") or name.group(3) != (str(head["reading"]) if "reading" in head else None):
        want = "%04d-p%s-" % (number, head["part"]) if "part" in head else "%04d-r%d-" % (number, head["reading"]) if "reading" in head else ""
        raise Stop("part or reading in the head does not fit the name of the file, which has to begin with %s" % (want or "%04d-<name>, and no part or reading in it" % number), 1)
    return Page(path, head, body)


def fence(lines):
    """Lines in a fence of `text` that none of them can close."""
    longest = max([len(m) for m in re.findall(r"(?m)^ *(`{3,})", "\n".join(lines))] + [2])
    mark = "`" * (longest + 1)
    return [mark + "text"] + lines + [mark]


def reading_page(number, k, title, first, text):
    """(path, text) of a reading page: `first` says who read what and when, then the reading as it came, in a fence."""
    path = page_path(number, title, reading=k)
    return path, read_page(path, write_head({"id": number, "title": title, "reading": k}) + write_blocks({"Record": [first, ""] + fence(text.split("\n"))})).text()


READ_BY = re.compile(r"(?m)^Side: (.*?)\. Reader: (.*?)\. Date: (\d{4}-\d\d-\d\d)\. Read: ")


def reading_line(page, path, k, title, source, verdict):
    """The line of a reading under Readings of its todo."""
    return "- %s, %s: %s" % (link_to(path, page.path, "reading %d: %s" % (k, title)), source, verdict)


# ---- all pages of a tree

class Pages:
    """The pages of a tree: `todos` {N: Page}, `parts` {(N, K): Page}, `readings` {(N, k): Page}, `of` {N: [all of its pages]}, `faults` [(path, line, why)] of
    pages that cannot be read, `twice` {label: [paths]} of what has two pages (the first one counts)."""

    def __init__(self, tree, read=None):
        read = read or read_page   # the checker gives one that reads the same page once
        self.todos, self.parts, self.readings, self.of, self.faults, self.twice = {}, {}, {}, {}, [], {}
        for path in sorted(p for p in tree if is_page(p)):
            try:
                page = read(path, tree[path])
            except Stop as e:
                self.faults.append((path, e.line, str(e)))
                continue
            number, head = page.head["id"], page.head
            group, key = ((self.parts, (number, head["part"])) if "part" in head else
                          (self.readings, (number, head["reading"])) if "reading" in head else (self.todos, number))
            if key in group:
                self.twice.setdefault(page.label, [group[key].path]).append(path)
            else:
                group[key] = page
                self.of.setdefault(number, []).append(page)

    def problems(self):
        """One line for each page that cannot be read and each number with two pages."""
        return ["%s:%d: %s" % f for f in self.faults] + ["%s has two pages: %s" % (n, ", ".join(p)) for n, p in self.twice.items()]

    def pages(self):
        """Every page: by number, a todo's own first, then its parts, then its readings."""
        both = lambda group: sorted(group.items(), key=lambda x: (x[0][0], part_order(x[0][1])))
        every = [(n, 0, p) for n, p in sorted(self.todos.items())]
        every += [(k[0], 1, p) for k, p in both(self.parts)] + [(k[0], 2, p) for k, p in both(self.readings)]
        return [p for _, _, p in sorted(every, key=lambda x: x[:2])]

    def open_pages(self):
        """The pages of the todos that are neither done nor dropped, by number."""
        return [p for _, p in sorted(self.todos.items()) if p.head["status"] not in CLOSED]

    def progress(self, number):
        """(closed parts, all parts) of a todo, None without parts. A part with a page of its own has its state there."""
        state = self.part_states(number)
        return (sum(state.values()), len(state)) if state else None

    def parts_of(self, number):
        """{key: (`open`, `ticked` or `dropped`, title)} of every part of a todo. A part with a page of its own has its state there."""
        out = {p.key: ("ticked" if p.done else "open", p.title) for p in self.todos[number].parts}
        out.update((p.head["part"], ({"done": "ticked", "dropped": "dropped"}.get(p.head["status"], "open"), p.head["title"])) for p in self.part_pages(number))
        return out

    def part_states(self, number):
        """{key: whether it is closed} of every part of a todo."""
        return {key: state != "open" for key, (state, _) in self.parts_of(number).items()}

    def pages_of(self, number):
        """The page of a todo, its part pages and its reading pages."""
        return sorted(self.of.get(number, []), key=lambda p: ("reading" in p.head, "part" in p.head, part_order(p.head.get("reading", p.head.get("part")))))

    def part_pages(self, number):
        return [p for p in self.pages_of(number) if "part" in p.head]

    def find(self, number, part=None):
        """The page of a todo or of one of its parts. Stops when there is none, when it cannot be read and when there are two."""
        label = "%d/%s" % (number, part) if part else str(number)
        if label in self.twice:
            raise Stop("%s has two pages: %s" % (label, ", ".join(self.twice[label])))
        page = self.parts.get((number, part)) if part else self.todos.get(number)
        if page:
            return page
        for path, line, why in self.faults:
            if name_says(path) == (number, part, None):
                raise Stop("%s:%d: %s" % (path, line, why))
        if part and number in self.todos and part in [p.key for p in self.todos[number].parts]:
            raise Stop("part %s of %d has no page of its own: it is a line under Parts of %s" % (part, number, self.todos[number].path))
        raise Stop("no page %s" % label)

    def largest(self):
        """The largest number in use; a page that cannot be read counts by its name. 0 when there is no page."""
        return max(list(self.todos) + [n for n, _ in list(self.parts) + list(self.readings)] + [name_says(f[0])[0] for f in self.faults] + [0])


def name_says(path):
    """(number, part, reading) as the name of a file says it; the head has the last word."""
    m = NAME.fullmatch(posixpath.basename(path)[:-3])
    return (int(m.group(1)), m.group(2), m.group(3)) if m else (0, None, None)


def part_order(key):
    """3 before 3b before 20 before a."""
    m = re.match(r"(\d+)(.*)", str(key))
    return (0, int(m.group(1)), m.group(2)) if m else (1, 0, key)


# ---- numbers in words, and the subjects of commits

ONE = r"(?!\d{4}-\d\d-\d\d)\d{1,18}(?!\d)"   # a date ends a list: "todo 12, 2030-03-04"; more digits are no number of a todo
NUMBER_LIST = ONE + r"(?:\s*(?:(?:,|/|and|to|-|\u2013)\s*)+" + ONE + r")*"   # one way alone to read each blank: with two, a row of dashes takes hours
SAID = re.compile(r"\b[Tt]odos? (" + NUMBER_LIST + r")")
PART_KEY = KEY + r"(?![A-Za-z0-9])"
SUBJECT_PART = re.compile(r"[^:]{0,24}?\bpart(s?) (" + PART_KEY + r"(?:(?:, | and | ?- ?| to )" + PART_KEY + r")*)")
Named = collections.namedtuple("Named", "start end numbers written")


def numbers_in(text):
    """The numbers of a list: "2 / 5 / 31-33" -> {2, 5, 31, 32, 33}. A range of 100 or more is taken for two numbers."""
    out, before, is_range = set(), None, False
    for word in re.findall(r"\d+|to\b|[-\u2013,/]|and", text):
        if word.isdigit():
            n = int(word)
            out |= set(range(before, n + 1)) if is_range and before < n < before + 100 else {n}
            before, is_range = n, False
        else:
            is_range = word in ("to", "-", "\u2013") and before is not None
    return out


MEASURES = "TB|GB|MB|KB|kB|bytes|bits|ns|us|ms|km|cm|mm|kg|mg|px|dpi|Hz|kHz|MHz|GHz|kW|MW|GW|kWh|kJ|MJ|GJ|FPS|fps|dB|EUR|USD"
UNITS = MEASURES + "|min|s|h|m|hours|minutes|seconds|days|weeks|blocks|lines|words|files|tests|runs|times"


def todos_named(text):
    """Where a text names todos in words ("todo 12", "todos 7 and 8", "todo 31-33"): [Named(start, end, numbers, how many are written)].
    Give it joined text (`join`, `plain_lines`), or a broken line hides a number. A number with a unit is none: "the file todo 40 KB",
    "todo 12, 300 lines long"; but "todo 12 blocks todo 14" is one."""
    out = []
    for m in SAID.finditer(text):
        written = re.findall(r"\d+", m.group(1))
        if re.match(" (?:%s)\\b" % (UNITS if len(written) > 1 else MEASURES), text[m.end():m.end() + 10]):
            out.append(Named(m.start(), m.end(), numbers_in(m.group(1)[:-len(written.pop())]), len(written)))
        else:
            out.append(Named(m.start(), m.end(), numbers_in(m.group(1)), len(written)))
    return [n for n in out if n.numbers]


TODOS_LINE = re.compile(r"Todos: (" + NUMBER_LIST + r")\.")


def alone(number):
    """The pattern of a number that stands alone: not in a decimal, a time, a date, a path or a hash, not the number of a message, not before a unit."""
    channel = "(?<!%s )" % re.escape(S.channel) if S.channel else ""
    return r"(?<![\w.,:/#%-])" + channel + "(?<!message )" + str(number) + r"(?![\w%:]|[.,-]\d| ?%| (?:" + UNITS + r")\b)"


def named_in(text):
    """What `todos_named` finds, and the line `Todos: 12, 14.` of a decision."""
    if "odo" not in text:   # nearly every line, and a plain look is far quicker than the two patterns
        return []
    m = TODOS_LINE.fullmatch(text)
    return todos_named(text) + ([Named(m.start(), m.end(), numbers_in(m.group(1)), 1)] if m else [])


def find_number(span, number):
    """{line: (whether it stands there in words, the offset)} of the lines of a span that name todo `number`: "todo 12", or 12 alone."""
    out, words = {}, named_in(span.text)
    in_words = {at for named in words for at in range(named.start, named.end)}
    for named in words:
        if number in named.numbers:
            out.setdefault(line_at(span, named.start), (True, named.start))
    for m in re.finditer(alone(number), span.text) if str(number) in span.text else ():
        if m.start() not in in_words:
            out.setdefault(line_at(span, m.start()), (False, m.start()))
    return out


def around(text, at, most=200):
    """At most `most` characters of the text around an offset."""
    if len(text.strip()) <= most:
        return text.strip()
    room = most - 8
    start = max(0, min(at - room // 3, len(text) - room))
    return ("... " if start else "") + text[start:start + room].strip() + (" ..." if start + room < len(text) else "")


def refs(tree, wiki, number):
    """Where a todo is named outside its own pages: [(path, line, whether in words, the text around it)]."""
    own = {p.path for p in wiki.pages_of(number)}
    out = []
    for path in sorted(p for p in tree if (is_page(p) or S.asked_for.fullmatch(p)) and p not in own):
        text = tree[path]
        if path.endswith(".tsv"):
            text = re.sub(r"(?m)^\d+\t", "", text)   # its first column is a line of the old file, never a todo
        for span in spans(text, fences=True):
            out += [(path, line, words, around(span.text, at)) for line, (words, at) in sorted(find_number(span, number).items())]
    return out


def subject_names(subject):
    """(numbers, keys of parts) a commit's subject names: "Todo 12 (here) parts b, d: ..." -> ({12}, ["b", "d"]). One that names several
    todos names no part."""
    m = S.subject.match(subject)
    if not m:
        return set(), []
    numbers, part = numbers_in(m.group(1)), SUBJECT_PART.match(subject[m.end():])
    if not part or len(numbers) > 1:
        return numbers, []
    keys, is_range = [], False
    for word in re.findall(KEY + r"(?![a-z])|-|\bto\b|,|\band\b", part.group(2)):
        if not re.fullmatch(KEY, word):
            is_range = word in ("-", "to")
            continue
        if is_range and keys[-1].isdigit() and word.isdigit() and int(word) < int(keys[-1]) + 100:
            keys += [str(k) for k in range(int(keys[-1]) + 1, int(word))]
        keys.append(word)
        is_range = False
    return numbers, keys if part.group(1) else keys[:1]


def new_subject(subject, old, new, name=None):
    """The subject with `new` in place of `old`, each a todo and keys of parts: (12, ["3"]); as it is when it does not name `old`. With several keys in `new`
    all that stands in front of the colon is written again. `name`: of a repository beside this one, where only `Todo N (<name>)` means a todo of this one."""
    m, (number, keys), (numbers, named) = S.subject.match(subject), old, subject_names(subject)
    if number not in numbers or not set(keys) <= set(named) or name and not m.group().endswith("(%s)" % name):
        return subject
    if new[1] and not keys or len(new[1]) > 1:
        whose = " (%s)" % S.name if m.group().endswith("(%s)" % S.name) else ""
        return re.sub(r"\A[^:]*: *", "Todo %d%s part%s %s: " % (new[0], whose, "s" if len(new[1]) > 1 else "", ", ".join(new[1])), subject)
    head, rest = subject[:m.end()], subject[m.end():]
    head = re.sub(r"\b%d\b" % number, str(new[0]), head, count=1)
    if keys:
        start, end = SUBJECT_PART.match(rest).span(2)
        rest = rest[:start] + re.sub(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % keys[0], new[1][0] if new[1] else keys[0], rest[start:end], count=1) + rest[end:]
    return head + rest


def names_todo(commit, number, part=None):
    """Whether a commit's subject names this todo, or this part of it."""
    numbers, keys = subject_names(commit.subject)
    return number in numbers and (part is None or part in keys)


# ---- the entries of decisions/ and log/

LOG_KINDS = ("round", "check", "lint", "lane", "sent", "rule", "fault", "note")
ENTRY = re.compile(r"## \[(\d{4}-\d\d-\d\d(?: \d\d:\d\d)?)\] ([a-z]+) \| (.+)")
Entry = collections.namedtuple("Entry", "line stamp kind title text")


def read_entries(text):
    """The entries of a day's file in their order; `text` is what stands under the head line. A head line in no known form gives an entry
    without stamp and kind."""
    lines, out = text.split("\n"), []
    heads = [n for n, (line, fence) in enumerate(zip(lines, fenced(lines)[0])) if line.startswith("## ") and not fence]
    for n, end in zip(heads, heads[1:] + [len(lines)]):
        m = ENTRY.fullmatch(lines[n])
        stamp, kind, title = m.groups() if m else ("", "", lines[n][3:])
        out.append(Entry(n + 1, stamp, kind, title, "\n".join(lines[n + 1:end]).strip("\n")))
    return out


def add_entry(text, kind, stamp, title, said, todos=None):
    """The day's file `text` ("" when there is none yet) with one entry more at its end. `stamp` is "2030-03-04 10:20"; `todos` is the text
    behind `Todos: ` of a decision, None in the log. Times never go back: an earlier one is told in the text instead."""
    check_string("title", title)
    if re.search(r"(?m)^## ", said) or fenced(said.split("\n"))[1] >= 0:
        raise Stop("the text has a line that begins with `## `, or a fence that is never closed")
    day, time = check_stamp(stamp).split(" ")
    text = text or "# %s of %s\n" % ("Decisions" if kind == "decision" else "Log", day)
    opened = fenced(text.split("\n"))[1]
    if opened >= 0:
        raise Stop("%s:%d: a fence that is never closed: an entry behind it would be read by nobody; close it first" % (
            S.at("%s/%s.md" % ("decisions" if kind == "decision" else "log", day)), opened + 1))
    last = max([e.stamp for e in read_entries(text)] + [""])
    if last > stamp:
        stamp, said = last, ("(said at %s)\n\n%s" % (time, said)).rstrip()   # a line of its own: his words may begin with `> `
    blocks = ["## [%s] %s | %s" % (stamp, kind, title)] + (["Todos: %s." % todos] if todos else []) + ([said] if said else [])
    return text.rstrip("\n") + "\n\n" + "\n\n".join(blocks) + "\n"


def entries_of(tree, folder):
    """[(path, Entry)] of decisions/ or log/, oldest first."""
    days = sorted(p for p in tree if S.day_file.fullmatch(p) and p.startswith(S.at(folder)))
    return [(p, e) for p in days for e in read_entries(tree[p])]


def entry_line(path, entry):
    """Where an entry stands and its head line."""
    return "%s:%d: ## %s%s" % (path, entry.line, "[%s] %s | " % (entry.stamp, entry.kind) if entry.kind else "", entry.title)


def check_stamp(stamp):
    """Stops unless this is a day and a time that exist, as `2030-03-04 10:20`."""
    try:
        good = datetime.datetime.strptime(stamp, "%Y-%m-%d %H:%M").isoformat(" ", "minutes") == stamp
    except ValueError:
        good = False
    if not good:
        raise Stop("no time of the form 2030-03-04 10:20: %s" % stamp[:40])
    return stamp


# ---- what waits for the owner

KINDS = ("his-alone", "waits", "open", "sent", "owed")
SINCE = re.compile(r" ?\((open|sent|his-alone|owed) since ([^)]*)\)")
Item = collections.namedtuple("Item", "kind number label path text since line")
Item.__doc__ = """One thing that is with the owner. `kind` is one of KINDS (waits: a page with `owner` in `waits_for`); `number`, `label` ("12/2") and
`path` are of its page, None for an item of owner.md. `since` is the day it says, "" for none; `line` is its line in the file."""


def list_items(text):
    """The items of the lists of a text, outside fences, each as one line with its box: `- [ ] ...`."""
    out, inside, apart = [], False, False
    lines = text.split("\n")
    for line, fence in zip(lines, fenced(lines)[0]):
        if line.startswith("- ") and not fence:
            out.append(line.rstrip())
            inside = True
        elif inside and line.strip() and not fence and (line.startswith(" ") or not apart and not line.startswith("#")):
            out[-1] += " " + line.strip()
        elif line.strip():
            inside = False
        apart = not line.strip()
    return out


def open_boxes(block, first):
    """[(line, text)] of the boxes that are not ticked among these lines, the first of which is line `first` of the file."""
    at = [first + n for n, (line, fence) in enumerate(zip(block, fenced(block)[0])) if line.startswith("- ") and not fence]
    return [(n, item) for n, item in zip(at, list_items("\n".join(block))) if item.startswith("- [ ] ")]


def open_options(block, first):
    """[(kind, text, day, line)] of the same, in the form of Options. A box without its word is shown as open, never left out."""
    out = []
    for line, item in open_boxes(block, first):
        m = SINCE.search(item)
        out.append((m.group(1) if m else "open", SINCE.sub("", item[len("- [ ] "):], count=1).strip(), m.group(2) if m else "", line))
    return out


def waits_of(page):
    """[(what is waited for, the line it stands in, the Part)]: the head speaks for the whole page (None), the line of an open part for that part alone."""
    head = [(w, list(page.head).index("waits_for") + 2, None) for w in page.head.get("waits_for", [])]
    return head + [(w, p.line, p) for p in page.parts if not p.done and page.head.get("status") not in CLOSED for w in p.waits]


def owner_items(tree, wiki):
    """Everything that is with the owner, in the order of KINDS and then of the numbers; what belongs to no todo comes last."""
    out = []
    for page in wiki.pages():
        head = page.head
        about = (head["id"], page.label, page.path)
        options = open_options(page.blocks.get("Options", []), page.starts.get("Options", 0))
        out += [Item(kind, *about, *said) for kind, *said in options]
        if "his-alone" not in [kind for kind, *_ in options]:
            waiting = [(part, line) for word, line, part in waits_of(page) if word == "owner"]
            whole = [line for part, line in waiting if part is None]
            out += ([Item("waits", *about, head["title"], "", whole[0])] if whole else
                    [Item("waits", head["id"], "%s/%s" % (page.label, p.key), page.path, p.title, "", line) for p, line in waiting])
        if "owed" in head:
            out.append(Item("owed", *about, head["owed"], "", list(head).index("owed") + 2))
    out += [Item(kind, None, None, None, *said) for kind, *said in open_options(tree.get(S.owner, "").split("\n"), 1)]
    return sorted(out, key=lambda x: (KINDS.index(x.kind), x.number is None, x.number or 0))


def besides(items):
    """The line that counts what does not wait for his word."""
    count = collections.Counter(i.kind for i in items)
    return "Besides: %d open, each standing at its recommendation; %d sent; %d owed" % (count["open"], count["sent"], count["owed"])


# ---- the documents

@functools.lru_cache(maxsize=None)
def headings(text):
    """[(line, level, text)] of the headings of a document, outside fences and behind its head."""
    lines = text.split("\n")
    lines[1:len(front_matter(text)) + 1] = [""] * len(front_matter(text))
    found = [(n, re.fullmatch(r"(#{1,6}) +(.*\S)\s*", line)) for n, (line, fence) in enumerate(zip(lines, fenced(lines)[0]), 1) if not fence]
    return [(n, len(m.group(1)), m.group(2)) for n, m in found if m]


DOC_KEYS = ("kind", "title", "date", "todos", "sources", "status", "replaced_by")
DOC_KINDS = ("research", "design", "guide", "report")   # the kinds that the name of a file says: locks-research.md
DOC_STATES = ("current", "outdated", "replaced")
Doc = collections.namedtuple("Doc", "path kind title date todos sources status replaced_by headed first")
Doc.__doc__ = """A document. `headed`: it says of itself what it is; if not, its name and its first heading do. `first` is the line its text begins at."""


def front_matter(text):
    """The lines between two `---` at the top of a document, when they look like keys. Other programs write such too: ours have a line `kind: ...`."""
    end = text.find("\n---\n", 3) if text.startswith("---\n") else -1
    lines = text[4:end].split("\n") if end > 3 else []
    return lines if lines and re.match(r"[\w-]+:", lines[0]) else []


def doc_value(key, text):
    """The value of a key in the head of a document. Stops when it is not in the written form."""
    if key in ("title", "replaced_by", "sources"):
        value = json.loads(text)
        if key == "sources" and (not isinstance(value, list) or not value):
            raise Stop("value of sources: no list, or an empty one")
        for s in value if key == "sources" else [value]:
            check_string(key, s)
        good = json.dumps(value, ensure_ascii=False) == text
    elif key == "todos":
        good, value = re.fullmatch(r"\[[1-9]\d*(?:, [1-9]\d*)*\]", text), [int(n) for n in re.findall(r"\d+", text)]
    else:
        value = text
        good = re.fullmatch(KIND_WORD, text) if key == "kind" else text in DOC_STATES if key == "status" else good_stamp(text) and len(text) == 10
    if not good:
        raise Stop("value of %s: not in the written form: %s" % (key, text[:60]))
    return value


KIND_WORD = r"[a-z][a-z0-9-]*"


@functools.lru_cache(maxsize=None)
def read_document(path, text):
    """-> (Doc, [(line, what is wrong with its head)])"""
    lines, head, faults, name = front_matter(text), {}, [], posixpath.basename(path)[:-3]
    first, ours = len(lines) + 3 if lines else 1, any(line.startswith("kind:") for line in lines)
    for n, line in enumerate(lines if ours else [], 2):
        key, colon, value = line.partition(": ")
        try:
            if not colon or key not in DOC_KEYS or key in head:
                raise Stop("unknown key, a key twice, or no line `key: value`: %s" % line[:60])
            head[key] = doc_value(key, value)
        except (ValueError, RecursionError):
            faults.append((n, "value of %s: not in the written form: %s" % (key, value[:60])))
        except Stop as e:
            faults.append((n, str(e)))
    if ours and not faults:
        faults += [(1, "the head has no %s" % k) for k in DOC_KEYS[:2] if k not in head]
        if list(head) != [k for k in DOC_KEYS if k in head]:
            faults.append((1, "the keys of the head are not in their order: %s" % ", ".join(k for k in DOC_KEYS if k in head)))
    title = next((unlinked(said) for _, level, said in headings(text) if level == 1), name)
    kind = next((k for k in DOC_KINDS if name.lower() == k or name.lower().endswith("-" + k)), "other")
    return Doc(path, head.get("kind", kind), head.get("title", title), head.get("date", ""), head.get("todos", []), head.get("sources", []),
               head.get("status", "current"), head.get("replaced_by", ""), ours, first), faults


def documents(tree):
    """{kind: [Doc]} of the documents that have an entry in their index: research, design, the other kinds by name, `other` last."""
    every, listed, out = [p for p in sorted(tree) if is_document(p)], set(document_entries(tree)), {}
    for doc in [read_document(p, tree[p])[0] for p in every]:
        if doc.path in listed or doc.headed:
            out.setdefault(doc.kind, []).append(doc)
    order = lambda kind: (kind == "other", ("research", "design", kind).index(kind), kind)
    return {kind: out[kind] for kind in sorted(out, key=order)}


def is_document(path):
    return path.startswith(S.docs + "/") and path.endswith(".md") and path != S.index


def document_entries(tree):
    """The paths that the index of the documents has an entry for. A folder below theirs with a README.md is one entry, that README."""
    docs = [p for p in sorted(tree) if is_document(p)]
    own = [posixpath.dirname(p) + "/" for p in docs if p.endswith("/README.md") and p != S.docs + "/README.md"]
    return [p for p in docs if not any(p.startswith(f) and p != f + "README.md" for f in own)]


# ---- the files made from the pages

TABLE = ["| # | Item | Status | Notes |", "|---|---|---|---|"]


def sum_of(text):
    return hashlib.sha256(as_bytes(text)).hexdigest()[:12]


def made(lines, mark=""):
    """A made file: line 1 carries the sum of everything behind it."""
    text = "\n".join(lines) + "\n"
    return mark + S.line_1 % sum_of(text) + "\n" + text


def is_made(text):
    """Whether a file says of itself that the script made it, as it stands or changed by hand since."""
    return S.line_1.split(" (")[0] in text.partition("\n")[0]


def sum_is_right(text):
    """Whether a made file is as the script wrote it, line 1 with it; False when somebody changed it by hand, or when it is no made file."""
    first, _, rest = text.partition("\n")
    return first.removeprefix("# ") == S.line_1 % sum_of(rest)


def cut(text, most):
    """At most `most` characters, cut at a blank. Some scripts, like Japanese, can stand long without one: then it is cut where the room ends."""
    if len(text) <= most:
        return text
    at = text.rfind(" ", most // 2, most - 3)
    return text[:at if at > 0 else most - 4] + " ..."


def unlinked(text):
    """Markdown links as their text: in a made file, which lies in another folder, their targets would be wrong."""
    return re.sub(r"\[([^\[\]]+)\]\(" + TARGET + r"\)", r"\1", text)


def fields(wiki, page):
    """` (lane=b parts=2/3 waits=14,owner)`, without what the page lacks."""
    head, parts = page.head, wiki.progress(page.head["id"])
    out = ["lane=" + head["lane"]] if "lane" in head else []
    out += ["parts=%d/%d" % parts] if parts else []
    out += ["waits=" + ",".join(head["waits_for"])] if "waits_for" in head else []
    return " (%s)" % " ".join(out) if out else ""


def by_status(states):
    """`todo 10, done 36`: how many of each status, in the order of STATES."""
    count = collections.Counter(states)
    return ", ".join("%s %d" % (s, count[s]) for s in STATES if count[s])


def open_line(wiki, page):
    """The line of an open item in the made list and of `open`: `12. [PARTLY; note] title (parts=2/3)`."""
    head = page.head
    note = "; " + cut(head["note"], 160) if "note" in head else ""
    return "%d. [%s%s] %s%s" % (head["id"], head["status"].upper().replace("-", " "), note, head["title"], fields(wiki, page))


def row(wiki, page, folder):
    """The row of a page in a table; `folder` is what its link begins at."""
    head = page.head
    link = "[%s](%s)" % (head["title"], as_target(page.path[len(folder):]))
    return "| %d | %s | %s%s | %s |" % (head["id"], link, head["status"], fields(wiki, page), cut(head.get("note", ""), 160))


def by_hundred(wiki):
    """{hundred: (pages, closed ones)}"""
    out = {}
    for n in sorted(wiki.todos):
        pages, closed = out.get(n // 100, (0, 0))
        out[n // 100] = (pages + 1, closed + (wiki.todos[n].head["status"] in CLOSED))
    return out


def made_todo(wiki):
    done = "Done: " + (", ".join("%d-%d: %d of %d" % (c * 100, c * 100 + 99, closed, pages) for c, (pages, closed) in by_hundred(wiki).items()) or "none")
    own, folder = [S.open_line] if S.open_line else [], posixpath.dirname(S.open_list)
    if not S.open_list.endswith(".md"):   # plain text: what is no item stands behind a `# `
        own = [line if line.startswith("#") else "# " + line for line in own]
        return made(["# " + S.line_2] + own + [""] + [open_line(wiki, p) for p in wiki.open_pages()] + ["", "# " + done], "# ")
    # In Markdown a list with its numbers in front would be counted anew.
    items = ["- [%d](%s)%s" % (p.head["id"], as_target(posixpath.relpath(p.path, folder or ".")), open_line(wiki, p)[len(str(p.head["id"])):])
             for p in wiki.open_pages()]
    return made([S.line_2, "", "# Open todos", ""] + (own + [""] if own else []) + (items or ["None."]) + ["", done])


def item_line(item, folder):
    """An item of the owner as a line of a list, with the link to its page."""
    return "- %s%s" % ("[%s](%s) " % (item.label, as_target(item.path[len(folder):])) if item.path else "", cut(unlinked(item.text), 200))


def newest_decisions(tree, folder, count=10):
    """The newest head lines of decisions/ as a list with links, newest first."""
    out = []
    for path in sorted((p for p in tree if S.day_file.fullmatch(p) and p.startswith(S.at("decisions/"))), reverse=True):
        found = [e for e in read_entries(tree[path]) if e.stamp]
        out += ["- [%s](%s) %s" % (e.stamp, as_target(path[len(folder):]), unlinked(e.title)) for e in reversed(found)]
        if len(out) >= count:
            break
    return out[:count] or ["None yet."]


def kind_line(kind, docs):
    """`- research: 3 (1 outdated); the newest: Which lock works, 2030-03-04, wiki/docs/locks-research.md`"""
    old, newest = collections.Counter(d.status for d in docs if d.status != "current"), max(docs, key=lambda d: d.date)
    said = " (%s)" % ", ".join("%d %s" % (old[s], s) for s in DOC_STATES if old[s]) if old else ""
    return "- %s: %d%s%s" % (kind, len(docs), said, "; the newest: %s, %s, %s" % (cut(newest.title, 120), newest.date, newest.path) if newest.date else "")


def made_front(tree, wiki, items, folder):
    """The front page of the wiki (`folder` "wiki/") and the one at the top (`folder` ""): the same text, but for where the links begin."""
    to = lambda path: S.at(path)[len(folder):]
    places = (("how a page is written", "HOWTO.md"), ("plan", "plan.md"), ("lanes", "lanes.md"), ("with the owner", "owner.md"), ("decisions", "decisions/"),
              ("log", "log/"), ("old sections", "archive/"))
    places = [(t, p) for t, p in places if not p.endswith("/") or any(x.startswith(S.at(p)) for x in tree)]   # git keeps no empty folder
    first = [item_line(i, folder) for i in items if i.kind in KINDS[:2]]
    # Documents outside the wiki are named without a link: one that leads out of the folder breaks in Obsidian.
    index = "[the documents](%s)" % as_target(S.index[len(folder):]) if S.index.startswith(S.folder + "/") else "the documents: " + S.index
    lines = [S.line_2, "", "# Progress", "", "Where everything is: %s \u00b7 %s" % (" \u00b7 ".join("[%s](%s)" % (t, to(p)) for t, p in places), index)]
    lines += ["", "## Waits for the owner", ""] + (first or ["Nothing."]) + ["", "%s: [all of it](%s)." % (besides(items), to("waiting.md"))]
    lines += ["", "## Newest decisions", ""] + newest_decisions(tree, folder)
    lines += ["", "## Documents", ""] + ([kind_line(kind, docs) for kind, docs in documents(tree).items()] or ["None yet."])
    lines += ["", "## Todo status", "", by_status(p.head["status"] for p in wiki.todos.values()) + "." if wiki.todos else "None yet.", ""]
    lines += TABLE + [row(wiki, p, folder) for p in wiki.open_pages()]
    lines += ["", "## Every todo, by hundred", "", "| Numbers | Pages | Done | Open |", "|---|---|---|---|"]
    for c, (pages, closed) in by_hundred(wiki).items():
        lines.append("| [%d to %d](%s) | %d | %d | %d |" % (c * 100, c * 100 + 99, to("%02dxx/README.md" % c), pages, closed, pages - closed))
    return made(lines)


def made_waiting(items):
    lines = [S.line_2, "", "# What waits for the owner, what was sent and what is owed", "",
             "It stands under Options of the pages, in `waits_for` and `owed` in their heads, and in [owner.md](owner.md)."]
    for title, kinds in (("Only his word moves it", KINDS[:2]), ("Open, each standing at its recommendation", ("open",)), ("Sent to him", ("sent",)), ("Owed to him", ("owed",))):
        lines += ["", "## " + title, ""] + ([item_line(i, S.at("")) for i in items if i.kind in kinds] or ["Nothing."])
    return made(lines)


def made_hundred(wiki, c):
    lines = [S.line_2, "", "# Todos %d to %d" % (c * 100, c * 100 + 99), ""] + TABLE
    return made(lines + [row(wiki, p, S.at("%02dxx/" % c)) for n, p in sorted(wiki.todos.items()) if n // 100 == c])


def made_docs(tree):
    lines = [S.line_2_docs, "", "# The documents and their headings"]
    for kind, docs in documents(tree).items():
        lines += ["", "## " + kind.capitalize(), ""]
        for d in docs:
            about = ": " + ", ".join(filter(None, (d.title, d.date, d.status))) if d.headed else ""
            lines.append("- [%s](%s)%s" % (d.path, as_target(d.path[len(S.docs) + 1:]), about))
            lines += ["  " * level + "- " + unlinked(text) for _, level, text in headings(tree[d.path]) if not (d.headed and text == d.title)]
    return made(lines if len(lines) > 3 else lines + ["", "None yet."])


def made_files(tree, wiki=None):
    """{path: text} of every made file, from the pages, decisions/, owner.md and the documents of the tree alone. Give `wiki` when the pages are read
    already. Stops when a page cannot be read or a number has two pages."""
    wiki = wiki or Pages(tree)
    bad = wiki.problems()
    if bad:
        raise Stop(bad[0] + (" (and %d more)" % (len(bad) - 1) if len(bad) > 1 else ""))
    items = owner_items(tree, wiki)
    files = {S.open_list: made_todo(wiki)}
    files.update((p, made_front(tree, wiki, items, posixpath.dirname(p) + "/" if "/" in p else "")) for p in S.front_pages)
    files.update({S.at("waiting.md"): made_waiting(items), S.index: made_docs(tree)})
    files.update((S.at("%02dxx/README.md" % c), made_hundred(wiki, c)) for c in by_hundred(wiki))
    return files


# ---- the commands on a page

def comes(stream, seconds):
    """Whether something comes on a socket, on Windows on a pipe, within so many seconds, be it only its end."""
    if os.name != "nt":
        return bool(select.select([stream], [], [], seconds)[0])
    import ctypes   # Windows has no `select` for a pipe
    there, handle, end = ctypes.c_ulong(), ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno())), time.monotonic() + seconds
    while ctypes.windll.kernel32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(there), None) and not there.value:   # behind the end it fails
        if time.monotonic() >= end:
            return False
        time.sleep(0.05)
    return True


def read_input(from_git=False):
    """What was piped in or comes from a file. A keyboard is not read. A socket is when something comes on it: the one that an agent's shell gives its
    programs may stay open for ever with nothing on it. On Windows that is a pipe, which may also be somebody's who needs a moment for the first word.
    What git's hook gets (`from_git`) has to come: without it a push would go unasked."""
    if sys.stdin is None:
        return ""
    try:
        mode = os.fstat(sys.stdin.fileno()).st_mode
    except OSError:
        mode = stat.S_IFREG   # text that lies in memory, as the tests give it
    may_be_silent = stat.S_ISSOCK(mode) or os.name == "nt" and stat.S_ISFIFO(mode)
    if may_be_silent and not comes(sys.stdin, 10 if from_git else 5 if os.name == "nt" else 1):
        if from_git:
            raise Stop("nothing came on standard input, where git says what is pushed")
        print(ME + ": no text came on standard input", file=sys.stderr)
        return ""
    return plain_ends(sys.stdin.read()).strip("\n") if stat.S_ISREG(mode) or stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode) else ""


def owner_line(stamp):
    """The line above the owner's words."""
    return "**Owner, %s%s**" % (S.channel + " " if S.channel else "", stamp)


def quoted(text):
    """The owner's words as the check asks for them: each line behind `> `, but for a `Translation: "` up to the end of its quote. A text that has all of
    them so already stays."""
    lines = text.split("\n")
    if re.match(r"\*\*Owner, .*\*\*\s*$", lines[0]):
        lines = lines[1:]   # `new` writes this line itself
    while lines and not lines[0].strip():
        del lines[0]
    ours, inside = [], False   # for each line whether it belongs to a translation
    for line in lines:
        begins = line.startswith('Translation: "')
        inside = begins or inside and bool(line.strip())
        ours.append(inside)
        inside = inside and not (line[len('Translation: "'):] if begins else line).rstrip().endswith('"')
    if all(own or not line.strip() or line.startswith(">") for line, own in zip(lines, ours)):
        return "\n".join(lines)
    return "\n".join(line if own else ("> " + line).rstrip() for line, own in zip(lines, ours))


def cmd_new(place, args):
    if args.asked:
        check_stamp(args.asked)
    check_string("title", args.title)
    if args.source is not None:
        check_string("from", args.source)
    if has_remote(place.root) and not fetch_branch(place.root):
        print(ME + ": not fetched: the number may be taken", file=sys.stderr)
    here = read_folder(place.root)
    try:
        theirs = read_revision(place.root, place.branch)
    except Stop:
        theirs = Tree()   # the branch is not in this clone, and that was said above
    largest = max(Pages(here).largest(), Pages(theirs).largest(), largest_at_start(here))
    if not largest and S.start not in here:
        raise Stop("no page under %s/ here or on %s: the first number is not mine to choose" % (S.folder, S.branch))
    number = largest + 1
    path, said = page_path(number, args.title), args.text
    if args.asked:
        first, head, said = owner_line(args.asked), {"asked": args.asked}, quoted(said)
        if not said:
            raise Stop("no words of the owner on standard input: --asked writes down what he said")
    else:
        first, head = "No words of the owner: %s." % args.source.rstrip("."), {}
    head.update(status="todo", id=number, title=args.title)
    text = write_head(head) + write_blocks({"Task": [first] + ([said] if said else [])})
    files = {path: read_page(path, text).text()}
    if args.asked:
        day = S.at("decisions/%s.md" % args.asked[:10])
        files[day] = add_entry(here.get(day, ""), "decision", args.asked, args.title, link_to(path, day, "todo %d" % number), str(number))
    write_files(place.root, files)
    print(path)


def cmd_set(place, args):
    if len(args.pairs) % 2:
        raise WrongUse("set: a key without a value")
    page = Pages(read_folder(place.root)).find(*args.page)
    pairs, out = list(zip(args.pairs[::2], args.pairs[1::2])), []
    for key, value in pairs:
        if key in ("id", "part", "reading"):
            raise Stop("%s is never changed" % key)
        if key not in KEYS:
            raise Stop("unknown key %s" % key)
        new = [w.strip() for w in value.split("," if key == "waits_for" else ";")] if key in LISTS else value
        if key == "lane" and value and page.head.get(key, new) != new:
            raise Stop('lane %s holds %s: %swhen the whole page was given to you: set %s lane "" lane %s' % (
                page.head[key], page.label, "" if "part" in page.head else "take one part of it as a page of its own (part %d K --page --lane %s), or, " % (page.head["id"], value), page.label, value))
        if value == "" or key != "status" and page.head.get(key, new) != new:
            out += take_out(page, key)   # also what the new value takes the place of
        if value:
            page.head[key] = new
    if dict(pairs).get("status") in CLOSED:
        out += close(page)
    text = write_head(page.head) + page.body   # the body stays as it is, byte for byte
    read_page(page.path, text)
    write_files(place.root, {page.path: text})
    print(write_head(page.head), end="")
    tell_taken_out(out)
    if page.head["status"] == "done" and "part" not in page.head and not page.blocks.get("Limits"):
        print("%s: %s has no ## Limits yet: what is not done or not tested, or \"None known.\"" % (ME, page.label), file=sys.stderr)


def take_out(page, key):
    """Takes a key out of the head -> [what it said]; nothing when it was not there."""
    return ["%s: %s" % (key, write_value(key, page.head.pop(key)))] if key in page.head else []


def close(page):
    """Takes out what a page that is done or dropped has no longer -> [what that said]. `lane` and `waits_for` are only its state. `parked` is what
    somebody wrote about work that lies elsewhere, so it stops here until that was dealt with."""
    if "parked" in page.head:
        raise Stop("%s has parked: %s: write what is left of it under Limits, then take it out: set %s status %s parked \"\"" % (
            page.label, write_value("parked", page.head["parked"]), page.label, page.head["status"]))
    return take_out(page, "lane") + take_out(page, "waits_for")


def tell_taken_out(out):
    if out:
        print("taken out: " + "; ".join(out))


def cmd_part(place, args):
    if args.waits and args.add is None or args.commits and not args.done or args.lane and not args.page:
        raise WrongUse("part: --waits goes with --add, --commits with --done, --lane with --page")
    tree = read_folder(place.root)
    wiki = Pages(tree)
    page = wiki.find(args.number)
    part = next((p for p in page.parts if p.key == args.key), None)
    own = [p for p in tree if is_page(p) and name_says(p) == (args.number, args.key, None)]   # by its name: also one that cannot be read
    if args.add is not None:
        if part or own:
            raise Stop("%d has part %s already" % (args.number, args.key))
        new = Part(args.key, False, args.add, args.waits or [], [], None, 0, 0, 0)
        page.blocks.setdefault("Parts", []).append(write_part(new))
        return save_part(place, page, args.key)
    if not part:   # an old page lists none before it is sorted
        raise Stop("%d has no part %s%s" % (args.number, args.key, "" if page.parts else ': none is listed yet (first: part %d %s --add "what it is")' % (args.number, args.key)))
    if args.page:
        return part_to_page(place, page, part, args.lane, {p: tree[p] for p in own})
    files, out = {}, ["waits: " + ", ".join(part.waits)] if part.waits else []
    if part.done is None:   # the state of a part with its own page stands there
        own = wiki.find(args.number, args.key)
        own.head["status"] = "done"
        out = close(own)
        files[own.path] = write_head(own.head) + own.body
    done = part._replace(done=None if part.page else True, waits=[], commits=part.commits + [h for h in args.commits or [] if h not in part.commits])
    page.blocks["Parts"][part.at] = write_part(done)
    save_part(place, page, args.key, files)
    tell_taken_out(out)


def save_part(place, page, key, files=None):
    """Writes the page (and the others in `files`) and prints the line of the part."""
    text = page.text()
    line = next(p for p in read_page(page.path, text).parts if p.key == key)
    write_files(place.root, dict(files or {}, **{page.path: text}))
    print("%s:%d: %s" % (page.path, line.line, write_part(line)))


def part_to_page(place, page, part, lane, there):
    """The line of a part becomes a page: what is indented under it goes along as its Record, and the link stays in its place. `there` {path: text}
    are the pages this part has already: when it is the very one that is written here, and no line links to it, a run of this command was killed
    between its two files, and only the line is missing."""
    number = page.head["id"]
    if part.page and not there:
        raise Stop("part %s of %d has a link to a page that is not there: %s" % (part.key, number, part.page))
    if part.done and lane:
        raise Stop("part %s of %d is done: no lane builds it" % (part.key, number))
    head = dict(status="done" if part.done else "in-progress" if lane else "todo", id=number, title=part.title, part=part.key)
    if lane:
        head["lane"] = lane
    if part.waits:
        head["waits_for"] = part.waits
    path, block = page_path(number, part.title, part=part.key), page.blocks["Parts"]
    under = block[part.at + 1:part.end]
    indent = min([len(l) - len(l.lstrip(" ")) for l in under if l] or [0])
    blocks = {"Task": ["No words of the owner: part %s of %s." % (part.key, link_to(page.path, path, "todo %d" % number))],
              "Record": [l[indent:] for l in under]}
    block[part.at:part.end] = [write_part(part._replace(done=None, waits=[], page=posixpath.basename(path)))]
    text = write_head(head) + write_blocks(blocks)
    read_page(path, text)
    if there and (part.page or there != {path: text}):
        raise Stop("part %s of %d has a page already: %s" % (part.key, number, ", ".join(there)))
    save_part(place, page, part.key, {} if there else {path: text})
    print(path)


def cmd_reading(place, args):
    for key in ("title", "side", "who", "read", "verdict"):
        check_string(key, getattr(args, key))
    if not args.text:
        raise Stop("no text on standard input: a reading goes in whole")
    tree = read_folder(place.root)
    page = Pages(tree).find(args.number)
    there = {int(name_says(p)[2] or 0): p for p in tree if is_page(p) and name_says(p)[0] == args.number}
    k, day = max(there) + 1, now()[:10]
    written = lambda k, day: reading_page(args.number, k, args.title, "Side: %s. Reader: %s. Date: %s. Read: %s." % (args.side, args.who, day, args.read.rstrip(".")), args.text)
    for old, path in sorted(there.items()):   # the same but for the day: this command was run before
        dated = READ_BY.search(tree[path])
        if old and dated and written(old, dated.group(3)) == (path, tree[path]):
            if path in links_of(page):
                raise Stop("this reading is there already: %s" % path)
            k, day = old, dated.group(3)   # and killed between its two files: only the line is missing
    path, text = written(k, day)
    page.blocks.setdefault("Readings", []).append(reading_line(page, path, k, args.title, "%s, %s, %s" % (args.side, args.who, day), args.verdict))
    write_files(place.root, {page.path: page.text()} if k in there else {path: text, page.path: page.text()})
    print(path)


def commit_lines(place, number, part=None):
    """The commits on the branch, here and in the repositories whose commits name todos, that name this one (or the part): `here 1a2b3c4d 2030-03-04 10:20 subject`."""
    out = []
    for name, repo in [(S.name, place.root)] + [(b.name, place.beside[b.name]) for b in S.beside if b.todos]:
        try:
            found = [c for c in commits(repo, place.branch if repo == place.root else None) if names_todo(c, number, part)] if repo else None
        except Stop:
            found = [] if repo == place.root and place.branch == "HEAD" else None   # nothing is committed yet
        if found is None:
            out.append("%s: not looked at%s" % (name, ", no %s here" % S.counted if repo else ""))
        else:
            out += ["%s %s %s %s" % (name, c.hash[:8], c.date, c.subject) for c in found]
    return out


def cmd_show(place, args):
    tree = read_folder(place.root)
    if not PAGE_WORD.fullmatch(args.page):
        return show_file(tree, args)
    wiki = Pages(tree)
    number, part = page_word(args.page)
    page = wiki.find(number, part)
    if args.all and not args.refs:
        raise WrongUse("show --all: only with --refs")
    if args.refs:
        return show_refs(refs(tree, wiki, number), number, args.all)
    if args.head:
        print(write_head(page.head) + write_blocks({h: page.blocks.get(h) for h in ("Parts", "Before the migration")}), end="")
    else:
        print(write_head(page.head) + page.body.rstrip("\n"))
    beside = [] if part else pages_beside(tree, page)
    if beside:
        print("\nIts parts and readings with a page of their own:\n" + "\n".join(beside))
    print("\nCommits on %s that name it:" % (S.branch if place.branch == S.counted else "HEAD"))
    print("\n".join(commit_lines(place, number, part)) or "none")
    if not args.head:
        print("\nnamed elsewhere: %d lines (show %d --refs)" % (sum(words or number >= 100 for _, _, words, _ in refs(tree, wiki, number)), number))


def short_files(tree):
    """The files of the wiki that are neither pages, days nor made."""
    return [p for p in (S.howto,) + S.short if p in tree]


def the_one(tree, paths, name, what):
    """The path among these that this name means: the path itself, the file's name, or a part of it that fits only one. The others are printed."""
    said, name = name, name.replace(os.sep, "/").lower()
    fits = [p for p in paths if name in p.lower()]
    exact = [p for p in fits if name in (p.lower(), p.lower()[:-3], posixpath.basename(p).lower(), posixpath.basename(p).lower()[:-3])]
    fits = exact if len(exact) == 1 else fits
    if len(fits) != 1:
        if fits:
            print("\n".join("%7d %s" % (size(tree[p]), p) for p in fits))
        raise Stop("%s %s have %s in their path" % (len(fits) or "no", what, said))
    return fits[0]


def show_file(tree, args):
    """A file that is no page of a todo, whole or (--head) its headings."""
    if args.refs:
        raise WrongUse("show --refs: only of a todo, by its number")
    names = [p for p in sorted(tree) if is_document(p) or S.day_file.fullmatch(p)] + short_files(tree)
    path = the_one(tree, names, args.page, "documents, days and short files")
    if args.head:
        return show_headings(tree, path)
    print(tree[path], end="")


def show_headings(tree, path):
    print(path)
    for line, level, text in headings(tree[path]):
        print("%5d %s %s" % (line, "#" * level, text))


def pages_beside(tree, page):
    """A line for each page of a part or a reading of a todo, by what lies there: also for one that cannot be read, for a second one of the same key,
    and for one that no line of the page links to."""
    linked, out = links_of(page), []
    mine = [(name_says(p), p) for p in tree if is_page(p) and name_says(p)[0] == page.head["id"] and p != page.path]
    for (_, part, reading), path in sorted(mine, key=lambda x: (not x[0][1], part_order(x[0][1] or x[0][2]), x[1])):
        try:
            head = read_page(path, tree[path]).head
            said = (head["status"] + (", lane " + head["lane"] if "lane" in head else "") + ": " if part else "") + head["title"]
        except Stop as e:
            said = "not read: line %d: %s" % (e.line, e)
        out.append("%s: %s (%s)%s" % ("part " + part if part else "reading " + reading, said, path, "" if path in linked else "; no line of the page links to it"))
    return out


def show_refs(found, number, whole=False):
    """The lines that name a todo: first those that say `todo N`. A small number stands for many things: of it only the count, but with `whole`."""
    whole = whole or number >= 100
    alone = [f for f in found if not f[2]]
    for path, line, words, text in found:
        if words:
            print("%s:%d: %s" % (path, line, text))
    if alone:
        print("\nby number only%s" % (":" if whole else ": %d lines, see them with: %s show %d --refs --all" % (len(alone), S.tool, number)))
    for path, line, _, text in alone if whole else []:
        print("%s:%d: %s" % (path, line, text))
    if not found:
        print("named nowhere else")


def cmd_path(place, args):
    print(Pages(read_folder(place.root)).find(*args.page).path)


def cmd_link(place, args):
    page = Pages(read_folder(place.root)).find(*args.page)
    source = os.path.relpath(args.source, place.root) if os.path.isabs(args.source) else args.source
    source = posixpath.normpath(source.replace(os.sep, "/"))
    if source.startswith("../"):
        raise Stop("%s lies outside this repository" % args.source)
    if "/" in source and not os.path.isdir(os.path.join(place.root, source.split("/")[0])):
        raise Stop("no folder %s/ in this repository: FILE is a path from its top" % source.split("/")[0])
    print(link_to(page.path, source, "todo %d%s" % (args.page[0], " part " + args.page[1] if args.page[1] else "")))


def cmd_index(place, args):
    files, path = made_files(read_folder(place.root)), posixpath.normpath(args.file.replace(os.sep, "/"))
    if path not in files:
        raise Stop("%s is no made file; these are: %s" % (args.file, ", ".join(files)))
    print(files[path], end="")


# ---- the questions

def wiki_here(place):
    """(tree, wiki) of the work tree. Stops when it has no page."""
    tree = read_folder(place.root)
    wiki = Pages(tree)
    if not wiki.pages() and not wiki.faults and S.start not in tree:
        raise Stop("no page under %s/ in %s" % (S.folder, place.root))
    return tree, wiki


def tell_problems(wiki, where=""):
    """Names on standard error what a list has to leave out, so that nobody takes it for whole. The exit code."""
    for problem in wiki.problems():
        print(ME + ": not read%s: %s" % (where, problem), file=sys.stderr)
    return 1 if wiki.problems() else 0


def cmd_open(place, args):
    _, wiki = wiki_here(place)
    for page in wiki.open_pages():
        print(open_line(wiki, page))
    return tell_problems(wiki)


def cmd_owner(place, args):
    tree, wiki = wiki_here(place)
    items = owner_items(tree, wiki)
    for item in items:
        if item.kind in KINDS[:2] if args.which is None else args.which in (item.kind, "all"):
            print(cut("%s [%s] %s" % (item.label + "." if item.label else "-", item.kind, unlinked(item.text)), 200))
    if args.which is None:
        print(besides(items))
    return tell_problems(wiki)


def cmd_parked(place, args):
    _, wiki = wiki_here(place)
    # Whose it is: `lane X:` in front of an item, a branch lane-x, a folder lanes/x/.
    lane = args.lane and re.compile(r"\blane {0}:|(?<![\w-])lane-{0}(?![A-Za-z0-9])|\blanes/{0}/".format(re.escape(args.lane)), re.IGNORECASE)
    for page in wiki.pages():
        head = page.head
        if "parked" in head and (not lane or head.get("lane", "").lower() == args.lane.lower() or lane.search(head["parked"])):
            print("%s. [%s] %s%s: %s" % (page.label, head["status"], head["title"], " (lane=%s)" % head["lane"] if "lane" in head else "", head["parked"]))
    return tell_problems(wiki)


def cmd_decisions(place, args):
    found = entries_of(read_folder(place.root), "decisions")
    if args.grep:
        try:
            wanted = re.compile(args.grep, re.IGNORECASE)
        except (re.error, OverflowError, RecursionError) as e:
            raise WrongUse("decisions --grep: %s" % e) from None
        found = [(p, e) for p, e in found if any(wanted.search(s.text) for s in spans(e.title + "\n" + e.text, fences=True))]
    groups = [("", found)]
    if args.todo:
        names = [[words for s in spans(e.title + "\n" + e.text, fences=True) for words, _ in find_number(s, args.todo).values()] for _, e in found]
        groups = [("", [f for f, n in zip(found, names) if any(n)]), ("by number only:", [f for f, n in zip(found, names) if n and not any(n)])]
    every = [f for _, group in groups for f in group]
    if not every:
        raise Stop("no decision fits")
    if len(every) == 1:
        path, entry = every[0]
        print(entry_line(path, entry) + ("\n\n" + entry.text if entry.text else ""))
        return
    for title, group in groups:
        if title and group:
            print(title)
        if len(group) > args.last:
            print("(%d older ones: --last %d)" % (len(group) - args.last, len(group)))
        for path, entry in group[-args.last:]:
            print(entry_line(path, entry))


def cmd_docs(place, args):
    tree = read_folder(place.root)
    docs = [p for p in sorted(tree) if is_document(p)]
    line_of = lambda path: "%7d %s" % (size(tree[path]), path)
    if args.name is None:
        print("\n".join(map(line_of, docs)) or "none")
        return
    show_headings(tree, the_one(tree, docs, args.name, "documents"))


# ---- the whole wiki: find, tree, list

Unit = collections.namedtuple("Unit", "kind label title path first text")
Unit.__doc__ = """What `find` finds: a page, a document, one entry of a day, a short file. `first` is the line that `text` begins at."""


def units(tree, wiki):
    """Every Unit: the todos by number, the documents by kind, decisions and log from the newest on, the short files."""
    out = [Unit("todo", "todo " + p.label, p.head["title"], p.path, 1, tree[p.path]) for p in wiki.pages()]
    docs = [read_document(p, tree[p])[0] for p in sorted(tree) if is_document(p)]
    out += [Unit(d.kind, d.kind, d.title, d.path, d.first, "\n".join(tree[d.path].split("\n")[d.first - 1:])) for d in docs]
    for folder, kind in (("decisions", "decision"), ("log", "log")):
        out += [Unit(kind, ("%s %s" % (kind, e.stamp)).strip(), e.title, p, e.line,
                     "\n".join([e.title] + tree[p].split("\n")[e.line:e.line + e.text.count("\n") + 2]))
                for p, e in reversed(entries_of(tree, folder))]
    for p in short_files(tree):   # of the how-to only what stands below the marker: above it are examples, the same in every project
        own = marker_line(tree[p]) if p == S.howto else 0
        text = "\n".join(tree[p].split("\n")[own:])
        if text.strip():
            out.append(Unit("file", posixpath.basename(p)[:-3], next((x for _, _, x in headings(tree[p])), ""), p, own + 1, text))
    return out


def find_words(tree, wiki, words, kind=None):
    """[(Unit, line, text of the line)] of what holds all the words; where the title (or the number) holds them all comes first."""
    words, titled, others = [one_blank(w).casefold() for w in words], [], []
    for u in units(tree, wiki):
        if kind and kind != u.kind and not (kind == "document" and is_document(u.path)):
            continue
        named, whole = (u.label + " " + u.title).casefold(), one_blank(u.text).casefold()
        if not all(w in named or w in whole for w in words):
            continue
        best = (0, 0, "")   # the line that holds most of them, the first of several
        skip = u.text[:u.text.find("\n---\n", 3)].count("\n") + 2 if u.kind == "todo" else 0   # its head
        for n, line in enumerate(u.text.split("\n")[skip:], u.first + skip):
            low = line.casefold()
            count = sum(w in low for w in words)
            if count > best[0]:
                best = (count, n, around(line, max(0, min((low.find(w) for w in words if w in low), default=0)), 160))
        in_title = all(w in named for w in words)
        (titled if in_title else others).append((u,) + (best[1:] if best[0] else (u.first, u.title)))
    return titled + others


def cmd_find(place, args):
    tree, wiki = wiki_here(place)
    if not all(w.strip() for w in args.words):
        raise WrongUse("find: an empty word")
    found = find_words(tree, wiki, args.words, args.kind)
    shown, more = found[:40], max(0, len(found) - 40)
    if args.json:
        hits = [{"kind": u.kind, "label": u.label, "title": u.title, "path": u.path, "line": line, "text": text} for u, line, text in shown]
        return print_json({"format": 1, "hits": hits, "more": more})
    if not found:
        raise Stop("nothing holds %s" % " and ".join(args.words))
    for u, line, text in shown:
        print("%s  %s  %s:%d: %s" % (u.label, u.title, u.path, line, text))
    if more:
        print("%d more: another word narrows it, or --kind" % more)


def print_json(data):
    # What was no UTF-8 in a file, or is half a character, would be no JSON for the reader.
    print(json.dumps(data, ensure_ascii=False).encode("utf-8", "replace").decode("utf-8"))


def page_line(wiki, page):
    head = page.head
    more = fields(wiki, page) if "part" not in head and "reading" not in head else ""
    return "%s [%s] %s%s" % (page.label, head.get("status", "reading"), head["title"], more)


def cmd_tree(place, args):
    tree, wiki = wiki_here(place)
    docs, newest = documents(tree), [p for p in sorted(tree, reverse=True) if S.day_file.fullmatch(p)]
    days = {f: [p for p in newest if p.startswith(S.at(f + "/"))] for f in ("decisions", "log")}
    day_line = lambda p: "%s: %d" % (posixpath.basename(p)[:-3], len(read_entries(tree[p])))
    doc_line = lambda d: "%s%s%s  %s" % (d.date + " " if d.date else "", d.title, " (%s)" % d.status if d.status != "current" else "", d.path)
    what = args.what
    if what is None:
        states = " (%s)" % by_status(p.head["status"] for p in wiki.todos.values()) if wiki.todos else ""
        lines = [S.folder + "/", "  todos: %d%s" % (len(wiki.todos), states)]
        lines += ["    %d to %d: %d of %d done" % (c * 100, c * 100 + 99, closed, pages) for c, (pages, closed) in by_hundred(wiki).items()]
        lines += ["  documents: %d" % sum(map(len, docs.values()))] + ["    %s: %d" % (kind, len(some)) for kind, some in docs.items()]
        for folder in days:
            lines += ["  %s: %s" % (folder, many(len(days[folder]), "day"))] + ["    " + day_line(p) for p in days[folder][:7]]
            lines += ["    %d older: tree %s" % (len(days[folder]) - 7, folder)] if len(days[folder]) > 7 else []
        lines += ["  files: " + ", ".join(p[len(S.folder) + 1:] for p in short_files(tree))]
    elif re.fullmatch(r"\d{1,6}", what):
        c = int(what)
        some = [p for p in wiki.pages() if p.head["id"] // 100 == c]
        lines = ["%d to %d: %s" % (c * 100, c * 100 + 99, many(sum(n // 100 == c for n in wiki.todos), "todo"))]
        lines += ["  " * (1 if "status" in p.head and "part" not in p.head else 2) + page_line(wiki, p) for p in some]
    elif what in days:
        lines = ["%s: %s" % (what, many(len(days[what]), "day"))]
        for p in days[what]:
            lines += ["  " + day_line(p)] + ["    %s %s" % (e.stamp[11:] or "--:--", unlinked(e.title)) for e in read_entries(tree[p])]
    elif what in docs or what == "documents":
        lines = []
        for kind in docs if what == "documents" else [what]:
            lines += ["%s: %d" % (kind, len(docs[kind]))] + ["  " + doc_line(d) for d in docs[kind]]
    else:
        raise Stop("no branch %s: a number (5: the pages 500 to 599), decisions, log, documents%s" % (what, "".join(", " + k for k in docs)))
    print("\n".join(lines) or "none")
    return tell_problems(wiki)


def version_in(text):
    """The version that a copy of this file says it is; "" for none. It is read, never run."""
    m = re.search(r'(?m)^VERSION = "(\d+\.\d+\.\d+)"', text)
    return m.group(1) if m else ""


def own_copy(root):
    """The text of the project's own copy of this file, "" without one."""
    path = os.path.join(root, S.tool)
    inside = os.path.realpath(path).startswith(os.path.join(os.path.realpath(root), ""))
    return plain_ends(read_file(path)) if os.path.isfile(path) and inside else ""


def cmd_list(place, args):
    """All of the wiki as one JSON object. What cannot be read stands under `faults`, so that nobody takes the rest for whole."""
    tree, wiki = wiki_here(place)
    status = collections.Counter(p.head["status"] for p in wiki.todos.values())
    titles = {n: p.head["title"] for n, p in wiki.todos.items()}
    todos = [{"number": n, "path": p.path, "title": p.head["title"], "status": p.head["status"], "lane": p.head.get("lane", ""), "note": p.head.get("note", ""),
              "waits_for": p.head.get("waits_for", []), "parts": list(wiki.progress(n) or []) or None} for n, p in sorted(wiki.todos.items())]
    docs = [{"path": d.path, "kind": d.kind, "title": d.title, "date": d.date, "status": d.status, "todos": d.todos}
            for some in documents(tree).values() for d in some]
    newest = lambda folder: list(reversed(entries_of(tree, folder)))[:50]
    todos_of = lambda e: sorted({n for line in e.text.split("\n") for m in [TODOS_LINE.fullmatch(line)] if m for n in numbers_in(m.group(1))})
    decisions = [{"at": e.stamp, "title": unlinked(e.title), "todos": todos_of(e), "path": p, "line": e.line} for p, e in newest("decisions")]
    log = [{"at": e.stamp, "kind": e.kind, "title": unlinked(e.title), "path": p, "line": e.line} for p, e in newest("log")]
    owner = [{"kind": i.kind, "number": i.number, "title": titles.get(i.number, ""), "text": unlinked(i.text), "since": i.since,
              "path": i.path or S.owner, "line": i.line}
             for i in owner_items(tree, wiki)]
    print_json({"format": 1, "version": VERSION, "tool": version_in(own_copy(place.root)), "folder": S.folder, "open_list": S.open_list,
                "counts": {s: status[s] for s in STATES}, "todos": todos, "documents": docs, "decisions": decisions, "log": log, "owner": owner,
                "faults": [{"path": path, "line": line, "text": why} for path, line, why in wiki.faults]
                + [{"path": paths[-1], "line": 0, "text": "%s has two pages: %s" % (label, ", ".join(paths))} for label, paths in wiki.twice.items()]})


def cmd_doc(place, args):
    check_string("title", args.title)
    for s in args.source or []:
        check_string("source", s)
    tree = read_folder(place.root)
    wiki = Pages(tree)
    for number in args.todos or []:
        wiki.find(number)
    name = words_of_title(args.title)
    place_for = lambda name: "%s/%s.md" % (S.docs, name if name == args.kind or name.endswith("-" + args.kind) else name + "-" + args.kind)
    path = place_for(name or "document")
    if not name:   # a title without a letter of a to z says nothing here: the next free number
        path = next(p for p in map(place_for, itertools.chain(["document"], map("document-%d".__mod__, itertools.count(2)))) if not lies_there(place.root, p))
    there = lies_there(place.root, path)
    if there:
        raise Stop("%s is there already: write into it, or give another title" % there)
    said = [("kind", args.kind), ("title", json.dumps(args.title, ensure_ascii=False)), ("date", now()[:10])]
    said += [("todos", "[%s]" % ", ".join(map(str, args.todos)))] if args.todos else []
    said += [("sources", json.dumps(args.source, ensure_ascii=False))] if args.source else []
    text = args.text or "\n\n".join(RESEARCH if args.kind == "research" else [])
    body = ([] if text.startswith("# ") else ["# " + args.title]) + ([text] if text else [])
    write_files(place.root, {path: "---\n%s\n---\n\n%s\n" % ("\n".join("%s: %s" % x for x in said + [("status", "current")]), "\n\n".join(body))})
    print(path)


RESEARCH = ("## Question", "## Answer", "## What it rests on", "## Not certain")


def cmd_decide(place, args):
    check_stamp(args.at)
    tree = read_folder(place.root)
    wiki, day = Pages(tree), S.at("decisions/%s.md" % args.at[:10])
    for number in args.todos:
        wiki.find(number)   # stops before anything is written
    write_entry(place, tree, day, "decision", args.at, args.title, args.text, ", ".join(map(str, args.todos)) or "none")
    for page in [p for n in args.todos for p in wiki.pages_of(n)]:
        if "waits_for" in page.head:
            print("%s: waits_for: %s" % (page.path, ", ".join(page.head["waits_for"])))
        for part in page.parts:
            if part.waits and not part.done:
                print("%s:%d: %s" % (page.path, part.line, write_part(part)))
        for line, text in open_boxes(page.blocks.get("Options", []), page.starts.get("Options", 0)):
            print("%s:%d: %s" % (page.path, line, text))


def write_entry(place, tree, path, kind, stamp, title, said, todos=None):
    """One entry more in a day's file; prints where it stands."""
    text = add_entry(tree.get(path, ""), kind, stamp, title, said, todos)
    write_files(place.root, {path: text})
    print(entry_line(path, read_entries(text)[-1]))


def now():
    return datetime.datetime.now(S.zone).strftime("%Y-%m-%d %H:%M")


def cmd_log(place, args):
    stamp = now()
    write_entry(place, read_folder(place.root), S.at("log/%s.md" % stamp[:10]), args.kind, stamp, args.title, args.text)


# ---- what changed

MOVING = ("waits_for", "parked", "lane", "owed")   # the keys of which `changed` says that they came, went or changed
End = collections.namedtuple("End", "commit stamp second")
End.__doc__ = """One end of `changed`: a commit, the time it stands for as the pages write it, and the last second that belongs to it: by that the
commits of the repositories beside this one are told."""


def end_of(place, when, first=False):
    """The end that a day, a time or a commit names. A day or a time stands for the last commit of HEAD before it, so a day begins with itself.
    With `first` there may be none before it: then all that there is came since."""
    if re.fullmatch(r"\d{4}-\d\d-\d\d(?: \d\d:\d\d)?", when):
        stamp = check_stamp(when if " " in when else when + " 00:00")
        try:
            second = int(datetime.datetime.strptime(stamp, "%Y-%m-%d %H:%M").replace(tzinfo=S.zone).timestamp()) - 1
        except (ValueError, OverflowError, OSError):   # not every system reckons before 1970, and none beyond the years 1 and 9999
            second = -1 if stamp < "1971" else 2 ** 40
        commit = last_commit(place.root, second)
        if not commit and not first:
            raise Stop("no commit before %s" % stamp)
        return End(commit, stamp, second)
    try:
        commit = commit_of(place.root, when)
    except Stop:
        raise Stop('%s is no day (2030-03-04), no time ("2030-03-04 10:20") and no commit here' % when) from None
    second = made_at(place.root, commit)
    return End(commit, stamp_of(second), second)


def last_commit(repo, second):
    """The last commit of HEAD that is not younger than a second since 1970; "" when all of them are. Git knows none before 1970, and would take HEAD for it."""
    return git(repo, "rev-list", "-1", "--min-age=%d" % second, "HEAD").strip() if second >= 0 else ""


def made_at(repo, commit):
    return int(git(repo, "show", "-s", "--format=%ct", commit))


def stamp_of(second):
    return datetime.datetime.fromtimestamp(second, S.zone).strftime("%Y-%m-%d %H:%M")


def part_changes(old, new):
    """[(label, what happened to it, title)] of the parts of the todos that both know; those of a new todo are counted in its own line."""
    out = []
    for number in sorted(set(old.todos) & set(new.todos)):
        was, parts = old.parts_of(number), new.parts_of(number)
        for key in sorted(set(was) | set(parts), key=part_order):
            state, title = parts.get(key) or ("gone", was[key][1])
            if key not in was:
                out.append(("%d/%s" % (number, key), "added" if state == "open" else "added and " + state, title))
            elif state != was[key][0]:
                out.append(("%d/%s" % (number, key), "opened again" if state == "open" else state, title))
    return out


def key_changes(old, new):
    """[(label, [`lane came`, `parked changed`, ...])] of the pages; of a new todo its own line says them."""
    heads, out = {p.label: p.head for p in old.pages()}, []
    for page in new.pages():
        was = heads.get(page.label, {} if page.head["id"] in old.todos else page.head)
        said = ["%s %s" % (key, "came" if key not in was else "went" if key not in page.head else "changed") for key in MOVING if was.get(key) != page.head.get(key)]
        if said:
            out.append((page.label, said))
    return out


def new_entries(before, after, folder, since):
    """[(path, Entry)] that the days' files of `folder`/ got. They are only added to at the end, so the first ones are those `before` had.
    `since` is given when it had no such files yet: then the time of an entry says it, or its day where it has no time."""
    had, out = collections.Counter(p for p, _ in entries_of(before, folder)), []
    for path, entry in entries_of(after, folder):
        had[path] -= 1
        if entry.stamp >= since[:len(entry.stamp)] if since else had[path] < 0:
            out.append((path, entry))
    return out


def relative(path, root):
    """The path as one from `root`, with /; on another drive of Windows there is none, and it stays whole."""
    try:
        return os.path.relpath(path, root).replace(os.sep, "/")
    except ValueError:
        return path


def commits_between(place, start, end):
    """A line for each repository that got commits: how many, and the command that lists them."""
    out = []
    for name, repo in [(S.name, place.root)] + list(place.beside.items()):
        if not repo:
            out.append("%s: not looked at" % name)
            continue
        first, last = [(e.commit if repo == place.root else last_commit(repo, e.second))[:8] if e else "HEAD" for e in (start, end)]
        span = (first + ".." if first else "") + last
        count = int(git(repo, "rev-list", "--count", span)) if last else 0
        if count:
            where = "" if repo == place.root else " -C " + shlex.quote(relative(repo, place.root))
            out.append("%s %d: git%s log --oneline %s" % (name, count, where, span))
    return out


def cmd_changed(place, args):
    """What is new and what moved between two states of the wiki: a block for each kind, only where there is something."""
    if not has_commit(place.root):
        raise Stop("nothing is committed yet")
    start, end = end_of(place, args.since or now()[:10], first=True), end_of(place, args.until) if args.until else None
    told = lambda e: "%s (%s)" % (e.commit[:8], stamp_of(made_at(place.root, e.commit))) if e.commit else "the first commit"
    before = read_revision(place.root, start.commit) if start.commit else Tree()
    after = read_revision(place.root, end.commit) if end else read_folder(place.root)
    old, new = Pages(before), Pages(after)
    began = bool(old.pages() or old.faults)
    if not began and not new.pages() and not new.faults:
        raise Stop("there were no pages yet at %s" % told(end or start))
    was, todos = [{n: (p.head["status"], cut(p.head["title"], 160)) for n, p in wiki.todos.items()} for wiki in (old, new)]
    for number in {name_says(path)[0] for wiki in (old, new) for path, _, _ in wiki.faults}:   # nobody can say what became of these
        for known in (was, todos, old.todos, new.todos):
            known.pop(number, None)
    fresh = sorted(set(todos) - set(was))
    moved = [(n, was[n][0], *todos.get(n, ("gone", was[n][1]))) for n in sorted(was)]
    moved = ["%d %s -> %s: %s" % m for m in moved if m[1] != m[2]]
    parts, keys = (part_changes(old, new), key_changes(old, new)) if began else ([], [])
    decided, logged = [new_entries(before, after, folder, "" if began else start.stamp) for folder in ("decisions", "log")]
    blocks = (("new todos: %d (%s)" % (len(fresh), by_status(todos[n][0] for n in fresh)),
               ["%d %s: %s%s" % (n, *todos[n], fields(new, new.todos[n])) for n in fresh if began or todos[n][0] not in CLOSED]),
              ("status: %d" % len(moved), moved),
              ("parts: %d" % len(parts), ["%s %s: %s" % p for p in parts]),
              ("%s: %s" % (", ".join(MOVING), many(len(keys), "page")), ["%s: %s" % (label, ", ".join(said)) for label, said in keys]),
              ("decisions: %d" % len(decided), [entry_line(*e) for e in decided]),
              ("log: %d" % len(logged), [entry_line(*e) for e in logged]))
    first = "from %s to %s" % (told(start), told(end) if end else "the work tree")
    if not began:
        first += "; there were no pages yet at %s" % (start.commit[:8] or "that time")
    shown = [first] + (["\n".join([head] + lines) for head, lines in blocks if lines] or ["nothing changed in the wiki"])
    got = commits_between(place, start, end)
    if got:
        shown.append("\n".join(["commits:"] + got))
    print("\n\n".join(shown))
    return max(tell_problems(wiki, " at " + e.commit[:8] if e else "") for wiki, e in ((old, start), (new, end)))


# ---- pin

def plain_ends(text):
    """The text with `\\n` alone, however the work tree has it."""
    return text.replace("\r\n", "\n")


def newest_right(place, path):
    """(hash, text) of the newest version of a made file in git whose sum is right; ("", None) when there is none."""
    try:
        hashes = git(place.root, "log", "--format=%H", "HEAD", "--", path).split()
    except Stop:
        return "", None   # no commit yet, or no repository
    for at in range(0, len(hashes), 50):
        some = hashes[at:at + 50]
        for commit, text in zip(some, read_blobs(place.root, ["%s:%s" % (h, path) for h in some])):
            if text is not None and sum_is_right(text):
                return commit, text
    return "", None


def keep_whole(place, path, text):
    """Lays a made file that was changed by hand beside itself, before anything is written or a command is named that takes it back: a screen may cut what
    is printed. Its name has the sum of its content: the same content lies there once, and another content is never written over."""
    whole = hashlib.sha256(as_bytes(text)).hexdigest()
    for digits in range(8, len(whole) + 1):
        copy = "%s.by-hand-%s" % (path, whole[:digits])
        there = os.path.join(place.root, copy)
        if not os.path.lexists(there):
            write_files(place.root, {copy: text})
            return copy
        if os.path.isfile(there) and read_file(there) == text:
            return copy
    raise Stop("%s lies there with another content: nothing written" % copy)


def hand_change(place, path, text, copy, most=100):
    """What somebody changed in a made file, as the lines of a difference, where the whole of it was kept, and how to go on."""
    commit, right = newest_right(place, path)
    kept, back = "%s: saved whole as %s" % (path, copy), "%s: when it stands in its page: %%s, then pin again" % path
    if right is None:
        return ["no version of it in git has a right sum: see the whole file", kept, back % ("rm " + shlex.quote(path))]
    lines = list(difflib.unified_diff(right.split("\n"), text.split("\n"), "%s at %s" % (path, commit[:8]), path + " as it lies here", n=0, lineterm=""))
    more = ["(%d lines more: git diff %s -- %s)" % (len(lines) - most, commit[:8], shlex.quote(path))] if len(lines) > most else []
    return lines[:most] + more + [kept, back % ("git checkout %s -- %s" % (commit[:8], shlex.quote(path)))]


def cmd_pin(place, args):
    tree, wiki = wiki_here(place)
    bad = wiki.problems()
    if bad:
        print("\n".join(bad))
        raise Stop("nothing written: %d pages cannot be read or share a number" % len(bad))
    files = made_files(tree, wiki)
    but_its_sum = lambda text: re.sub(r"\(sum [0-9a-f]{12}\)", "", text, count=1)
    by_hand = [p for p in files if p in tree and not sum_is_right(tree[p]) and but_its_sum(tree[p]) != but_its_sum(files[p])]   # the same: it was carried into the page
    copies = {p: keep_whole(place, p, tree[p]) for p in by_hand}
    late = {p: text for p, text in files.items() if p not in by_hand and tree.get(p) != text}
    write_files(place.root, late)
    if late or by_hand:
        print("written: %s%s" % (", ".join(late) or "none", "; kept: " + ", ".join(by_hand) if by_hand else ""))
    else:
        print("nothing to write: the made files are as the pages give them")
    for path in by_hand:
        print("%s: changed by hand, not written over" % path)
        print("\n".join(hand_change(place, path, tree[path], copies[path])))
    try:
        print("\n".join(check(place, pin=True, not_named=files)[0]))
    except Stop as e:
        print("not checked: %s" % e)   # nothing the checker says stops a pin
    return 1 if by_hand else 0


# ---- the checker

MOST = 8000   # bytes of a page before it is time to cut it
CODE_SPAN = re.compile(r"`[^`]*`")

Change = collections.namedtuple("Change", "commit status path taken")   # one file in one commit; taken: how many lines it lost
Finding = collections.namedtuple("Finding", "level check path line text about more")
Finding.__doc__ = """`level` is E or W. Two findings are the same when check, path and text are; the line and `more` may differ. `about` is the hash it
is about, for check-allow.txt."""


def finding(level, check, path, line, text, about="", more=""):
    return Finding(level, check, path, line, text, about, more)


class History:
    """The commits the checks ask for, each question with one `git log` a repository, however many pages there are. `began` is
    (hash, time) of the commit that brought the wiki, `left` the one where HEAD left the branch. In a shallow clone nothing is read:
    most of it is not there. `changes` is what each commit did (with `pin` since the start, else since HEAD left the branch), `whole` {path: Change} what
    the push does as a whole, `base` the pages that the branch had where HEAD left it (not with `pin`: there `changes` names what came since the start)."""

    def __init__(self, place, began, left, pin, base):
        self.root, self.branch, self.digits = place.root, place.branch, len(began[0])
        self.shallow = is_shallow(place.root)
        self.repos, self.missing, self.begins, self.pushed, self.here, self.parts, self.whole = {}, [], {}, set(), [], set(), {}
        self.said, self.changes, self.push, self.beside, self.base = [], [], [], [], set() if pin else set(filter(is_page, base))
        for name, repo, talks in [(S.name, place.root, True)] + [(b.name, place.beside[b.name], b.todos) for b in S.beside] if not self.shallow else ():
            self.read(name, repo, began, talks)
        self.talking = [S.name] + [b.name for b in S.beside if b.todos]   # the repositories whose commits name todos
        if not self.shallow:
            start = left if began[0] in self.pushed else began[0]
            self.whole = {c.path: c for c in changes(place.root, "diff", start, "HEAD")}
            # A merge is compared with each of its parents, and all that it brought together is read: what it dropped of one side is named nowhere else.
            self.changes = changes(place.root, "log", "-m", "--full-history", "--format=%x01%H", (began[0] if pin else start) + "..HEAD")
            self.push = files_of(place.root, place.branch + "..HEAD")

    def read(self, name, repo, began, talks):
        try:
            branch = self.branch if name == S.name else S.counted
            theirs = commits(repo, branch) if repo and not is_shallow(repo) else None
        except Stop:
            theirs = None   # a clone without the branch
        if theirs is None:
            self.missing.append(name)
            return
        self.repos[name] = repo
        for c in theirs:
            self.begins.setdefault(c.hash[:7], []).append((name, c))
        if not talks:
            return
        self.pushed.update(c.hash for c in theirs)
        ahead = commits(repo, branch + "..HEAD")
        self.here += [c.hash for c in ahead]
        if name != S.name and ahead:
            self.beside.append((name, files_of(repo, S.counted + "..HEAD")))
        for c in theirs + ahead:
            numbers, keys = subject_names(c.subject)
            self.parts.update((n, k) for n in numbers for k in keys)
        since = commits(repo, began[0] + "..HEAD") if name == S.name else commits(repo, "HEAD", "--since=" + began[1])
        self.said += [(name, c) for c in since]

    def on_branch(self, start, names=None):
        """The commit on the branch, here or beside (or in these repositories), whose hash begins so, or None."""
        return next((c for name, c in self.begins.get(start[:7], []) if (names is None or name in names) and c.hash.startswith(start)), None)

    def tool_from(self, name):
        """Our tool as a command in the repository `name` beside this one names it."""
        tool = os.path.join(self.root, S.tool)
        try:
            return os.path.relpath(tool, self.repos[name]).replace(os.sep, "/")
        except ValueError:   # on another drive
            return tool.replace(os.sep, "/")

    def why_not_here(self, path):
        """What a finding says behind a file that no commit has although it lies in the work tree: git was told to ignore it."""
        ignored = ignored_by(self.root, [path]) if os.path.isfile(os.path.join(self.root, path)) else {}
        return "; it lies here, and %s ignores it: take that line out, or git add -f %s" % (ignored[path], path) if ignored else ""

    def renamed(self, hashes):
        """{hash: the commit on the branch with the same subject} of commits that a rebase gave another name: the old one still lies in the repository.
        Only where exactly one commit on the branch has that subject."""
        out, some = {}, sorted(hashes)
        for name, repo in self.repos.items() if some else ():
            for old in commits(repo, some[-1], "--no-walk", "--ignore-missing", *some[:-1]):
                same = [c for begin in self.begins.values() for n, c in begin if n == name and c.subject == old.subject]
                out.update((h, same[0]) for h in some if old.hash.startswith(h) and len(same) == 1)
        return out


def ignored_by(root, paths):
    """{path: "file:line: pattern"} of those of the paths that git ignores."""
    try:
        out = git_bytes(root, "check-ignore", "-v", "-z", "--stdin", stdin=as_bytes("\0".join(paths))).decode("utf-8", "surrogateescape")
    except Stop:
        return {}   # git says it with an error when it is none of them
    said = iter(out.split("\0")[:-1])
    return {path: "%s:%s: %s" % (file, line, pattern) for file, line, pattern, path in zip(said, said, said, said) if not pattern.startswith("!")}


def is_shallow(repo):
    return git(repo, "rev-parse", "--is-shallow-repository").strip() == "true"


def start_says(text):
    """What stands in the start file; {} when it cannot be read."""
    try:
        said = json.loads(text or "")
    except (ValueError, RecursionError):
        return {}
    return said if isinstance(said, dict) else {}


def start_commit(place):
    """(hash, time) of the commit that brought the wiki: it added the start file, and its parent is the commit which that names as its `source`. One
    that put the file back later is not: what happened in between would never be asked for. A start file without `source`, as `init` writes it, came
    with the oldest commit that added this same text. None when there is none. A shallow clone has no parents to compare: there it is the oldest
    that added it."""
    said = [line.split() for line in git(place.root, "log", "--full-history", "--diff-filter=A", "--format=%H %cI %P", "HEAD", "--", S.start).split("\n") if line]
    texts = read_blobs(place.root, ["%s:%s" % (words[0], S.start) for words in said])
    for (commit, time, *parents), text in zip(said, texts):
        if start_says(text).get("source") in parents:
            return commit, time
    if texts and "source" not in start_says(texts[0]):
        return tuple(said[max(n for n, text in enumerate(texts) if text == texts[0])][:2])
    return tuple(said[-1][:2]) if said and is_shallow(place.root) else None


def changes(repo, command, *what):
    """What each commit of a `git log`, or a `git diff`, did to the files of the wiki, as Changes. A renamed file is one that went and one
    that came. Without --minimal git may take a shorter way and say that lines went where some were only added."""
    out, commit, status = [], "", {}
    for line in git(repo, "-c", "core.quotePath=false", command, "--raw", "--numstat", "--minimal", "--no-renames", *what, "--", S.folder).split("\n"):
        if line.startswith("\1"):
            commit, status = line[1:], {}
        elif line.startswith(":"):
            what, path = line.split("\t", 1)
            status[path] = what[-1]
        elif line:   # the numbers stand behind the raw lines of their commit
            _, taken, path = line.split("\t", 2)
            out.append(Change(commit, status[path], path, int(taken) if taken.isdigit() else 1))
    return out


def files_of(repo, revs):
    """[(Commit, [the files it changes])], newest first; of a merge those that are as in none of its parents."""
    out = []
    form = "--format=%x01%H%x00%ad%x00%s"
    for line in git(repo, "-c", "core.quotePath=false", "log", "-c", "--name-only", "--no-renames", form, "--date=format:%Y-%m-%d %H:%M", revs, "--").split("\n"):
        if line.startswith("\1"):
            out.append((Commit(*line[1:].split("\0", 2)), []))
        elif line:
            out[-1][1].append(line)
    return out


class Side:
    """One of the two trees a run compares, with what the checks read of it. `old` is the Pages of the start; `said`, `changes`
    and `push` are the part of the history that this tree has. `only`: the files whose findings are asked for, of which alone the text is read; None: all."""

    def __init__(self, tree, history, old, said=(), changes=(), push=(), only=None, read=None):
        self.asked = (lambda path: True) if only is None else only.__contains__
        self.tree, self.history, self.old, self.said, self.changes, self.push = tree, history, old, said, changes, push
        self.wiki = Pages(tree, read)
        self.largest = largest_at_start(tree)
        self.numbers = set(self.wiki.todos) | {name_says(f[0])[0] for f in self.wiki.faults}   # a page that cannot be read is still there
        self.folders = {"."}
        for path in tree.paths:
            while posixpath.dirname(path) not in self.folders and posixpath.dirname(path):
                path = posixpath.dirname(path)
                self.folders.add(path)
        self.pages = [p for p in self.wiki.pages() if "reading" not in p.head and self.asked(p.path)]
        self.texts = {p.path: head_spans(p) + spans(p.body, p.first) for p in self.pages}
        for path in tree:
            if self.asked(path) and (path in S.short or path == S.howto or S.day_file.fullmatch(path)):
                own = marker_line(tree[path]) if path == S.howto else 0   # above it stand the plugin's words, with todos and documents that are examples
                self.texts[path] = [s for s in spans(tree[path]) if s.line > own]

    def lines(self):
        """Every text the checker reads: (path, Span)."""
        return [(path, span) for path, found in self.texts.items() for span in found]

    def there(self, path):
        return path in self.tree.paths or path in self.folders


def largest_at_start(tree):
    largest = start_says(tree[S.start]).get("largest") if S.start in tree else 0
    if not isinstance(largest, int):
        raise Stop("%s: no key `largest` with a number" % S.start)
    return largest


def head_spans(page):
    """The sentences of a head. What `parked` names is not on the branch, so it is not among them."""
    return [Span(n, page.head[k], [(0, n)]) for n, k in enumerate(page.head, 2) if k in ("note", "title", "owed")]


def check_pages(side):
    """1: every page can be read and lies where its number says. 2: one page a number, a part and a reading."""
    for path, line, why in side.wiki.faults:
        yield finding("E", "1", path, line, why)
    for path in sorted(side.tree.paths):
        if S.lost.match(path) and not is_page(path) and is_like_a_page(path, side.tree.get(path, "")):
            yield finding("E", "1", path, 0, "a page that lies in no folder of a hundred, or is no .md: nobody would read it")
    for path in sorted(p for p in side.tree if side.asked(p) and (is_page(p) or p in side.texts)):
        if not re.search(r"[^\n]\n\Z", side.tree[path]):   # what is added behind it later would change its last line
            yield finding("E", "1", path, 0, "the file does not end in exactly one newline")
    # Wherever somebody writes, also in a fence and in a page that cannot be read. What others wrote (a reading, archive/) may hold such lines.
    for path in sorted(p for p in side.tree if side.asked(p) and p.startswith(S.folder + "/") and not S.history.match(p) and not is_reading(p) and not S.made.fullmatch(p)):
        for n, line in enumerate(side.tree[path].split("\n"), 1):
            if re.match(r"(?:<{7}|>{7}|\|{7}) ", line):
                yield finding("E", "1", path, n, "a mark of a conflict: %s" % line[:40])
    for label, paths in side.wiki.twice.items():
        ours = [p for p in paths if is_new(side, p)]
        yield finding("E", "2", (ours or paths)[-1], 0, "%s has two pages: %s" % (label, ", ".join(paths)), more=another_key(side, ours[-1]) if ours else "")


def is_like_a_page(path, text):
    """Whether a file whose name begins with a number was meant to be a page: it has the head of one, or no ending. A picture is none."""
    text = text.lstrip("\ufeff")
    return "." not in posixpath.basename(path) or text.startswith("---") and bool(re.search(r"(?m)^id: ", text[:text.find("\n---", 3)]))


def is_new(side, path):
    """Whether the push brings this file: it is not on the branch yet."""
    return path in side.history.whole and side.history.whole[path].status == "A"


def say(old, new, tool=""):
    """The command that gives the last commit another todo or part in its subject. `old` and `new` as `new_subject` takes them."""
    words = [str(number) + ("/" + ",".join(keys) if keys else "") for number, keys in (old, new)]
    return "python3 %s subject %s" % (shlex.quote(tool or S.tool), " ".join(words))


def all_say(old, new, tool=""):
    """The same for every commit of a push."""
    return 'git rebase %s -x "%s"' % (S.counted, say(old, new, tool))


def next_key(keys):
    """The next free key of a part: behind the largest number, or behind the last letter where all of them are letters."""
    largest, last = max(int(re.match(r"\d*", k).group() or 0) for k in keys), max(keys)
    return str(largest + 1) if largest or last[0] == "z" else chr(ord(last[0]) + 1)


def another_key(side, path):
    """The way out for a page that came second to its number, its part or its reading: every step of it, so that nothing is left to find."""
    number, part, reading = name_says(path)
    old, push = number, side.history.push
    names = [(name_says(p), p) for p in sorted(side.tree) if is_page(p)]
    todos = [side.tree[p] for name, p in names if name == (number, None, None)]
    if (part or reading) and len(todos) > 1:
        return "; it goes along with its todo"
    page, done = read_page(path, side.tree[path]), []
    folder, words, title = posixpath.dirname(path), posixpath.basename(path).split("-", 2)[-1], page.head["title"]
    if part:
        listed = re.findall(r"(?m)^- (?:\[[ x]\] )?part (%s): " % KEY, "\n".join(todos))   # in a page with two lines of one part, which cannot be read, too
        key = next_key(listed + [k for (n, k, _), _ in names if n == number and k])
        moves, head = {path: "%s/%04d-p%s-%s" % (folder, number, key, words)}, "part: " + key
        rest = "its line under Parts: - part %s: %s" % (key, link_to(moves[path], path, title))
        done = [key] if page.head["status"] == "done" else []
    elif reading:
        key = max(int(k) for (n, _, k), _ in names if n == number and k) + 1
        moves, head = {path: "%s/%04d-r%d-%s" % (folder, number, key, words)}, "reading: %d" % key
        rest = "its line under Readings: - %s, ..." % link_to(moves[path], path, "reading %d: %s" % (key, title))
    else:
        number = side.wiki.largest() + 1
        others = [p for (n, k, r), p in names if n == old and (k or r) and is_new(side, p)]   # its parts and readings
        moves = {p: S.at("%02dxx/%04d-%s") % (number // 100, number, posixpath.basename(p).split("-", 1)[1]) for p in [path] + others}
        head = "id: %d" % number
        rest = "the new name in every link to it, the new number where `todo %d` means it%s" % (old, " (also in %s)" % S.at("decisions/%s.md" % page.head["asked"][:10]) if "asked" in page.head else "")
        done = [p.key for p in page.parts if p.done] + [p.head["part"] for p in side.wiki.pages() if p.path in others and "part" in p.head and p.head["status"] == "done"]
    before, after = (old, [part] if part else []), (number, [key] if part else [])
    subject = "Todo %d%s: " % (number, " part%s %s" % ("s" if len(done) > 1 else "", ", ".join(done)) if done else "")
    into = "a commit of its own that begins `%s`" % subject
    if push and [c for c, files in push if path in files] == [push[0][0]]:   # nothing stands on top of the commit that made the page
        (last, _), push, amend = push[0], push[1:], "git commit --amend --no-edit"
        if not reading and names_todo(last, old):
            new = new_subject(last.subject, before, after)
            if set(done) - set(subject_names(new)[1]):   # a part that is done has a commit that says so: this one
                amend = say((old, []), (number, done))
            elif new != last.subject:
                amend = say(before, after)
        into = "your last commit, which made the page: " + amend
    of_part, word = (" part " + part, "key") if part else ("", "number")

    def says(commit, name=None):
        return not reading and new_subject(commit.subject, before, after, name) != commit.subject
    if any(says(c) for c, _ in push):
        into += "; a commit of this push that says `Todo %d%s` for it gets the new %s too: %s" % (old, of_part, word, all_say(before, after))
    for name, beside in side.history.beside:
        if any(says(c, S.name) for c, _ in beside):
            into += "; in the %s's work tree the same for its commits that say `Todo %d (%s)%s`: %s" % (
                name, old, S.name, of_part, all_say(before, after, side.history.tool_from(name)))
    return "; %s is not on %s yet and takes the next free one: %s; `%s` in %s; %s; `git add` all of it and put it into %s" % (
        path, S.branch, ", ".join("git mv %s %s" % tuple(map(shlex.quote, m)) for m in moves.items()), head, "the head of each" if len(moves) > 1 else "its head", rest, into)


def check_hashes(side):
    """5: a commit in a code span is on the branch, here or in a repository beside."""
    found, missing = [], side.history.missing
    for path, span in side.lines():
        for m in re.finditer("`(%s)`" % HASH, span.text):
            h = m.group(1)
            if len(h) <= side.history.digits and re.search(r"\d", h) and re.search(r"[a-f]", h) and not side.history.on_branch(h):
                found.append((path, line_at(span, m.start()), h))
    renamed = side.history.renamed({h for _, _, h in found})
    for path, line, h in found:
        more = " (of another project? no backticks, or a line in %s)" % S.allow
        if h in renamed:
            more = "; the same subject is on %s as %s" % (S.branch, renamed[h].hash[:8])
        if missing and not any(c.startswith(h) for c in side.history.here):   # one that is only here is not on the branch, wherever one looks
            env = [b.env for b in S.beside if b.name in missing and b.env]
            where = "no %s%s" % (" and no ".join(missing), " (set %s)" % ", ".join(env) if env else "")
            yield finding("W", "5", path, line, "`%s`: not checked here: %s" % (h, where), h, more)
        else:
            yield finding("E", "5", path, line, "`%s` is a commit on no %s" % (h, S.branch), h, more)


def check_parts(side):
    """6: a part that is done has a commit that says so (E), and what a commit says is listed and ticked (W)."""
    history, wiki = side.history, side.wiki
    ticked = {}   # (number, key) -> whether it is done
    for number, page in wiki.todos.items():
        named = {p.key: p.commits for p in page.parts}
        done = [(p.key, page.path, p.line, "ticked") for p in page.parts if p.done]
        done += [(p.head["part"], p.path, 2, "done") for p in wiki.part_pages(number) if p.head["status"] == "done"]
        ticked.update(((number, key), closed) for key, closed in wiki.part_states(number).items())
        for key, path, line, word in done:
            by_line = [history.on_branch(h, history.talking) for h in named.get(key, [])]
            if (number, key) in history.parts or any(c and names_todo(c, number) for c in by_line):
                continue
            gone = [n for n in history.missing if n in history.talking]
            if gone:
                yield finding("W", "6", path, line, "part %s is %s: not checked here: no %s" % (key, word, " and no ".join(gone)))
            else:
                yield finding("E", "6", path, line, 'part %s is %s and no commit says "part %s"' % (key, word, key), more=" (a commit of this push that begins `Todo %d part %s: ` says it, also "
                              "the one that only ticks it; of what is on %s under another subject of todo %d: part %d %s --done --commits H)" % (number, key, S.branch, number, number, key))
    for name, commit in side.said:
        numbers, keys = subject_names(commit.subject)
        for number, key in [(n, k) for n in numbers for k in keys if n in wiki.todos]:
            if not ticked.get((number, key)):
                how = "is not ticked" if (number, key) in ticked else "is not listed"
                yield finding("W", "6", wiki.todos[number].path, 0, "%s %s says part %s, which %s" % (name, commit.hash[:8], key, how), commit.hash)


def check_names(side):
    """8: what is named exists: the target of a link, a todo, a document that binds (E), a document in the text (W)."""
    for path, span in side.lines():
        for m in LINK.finditer(CODE_SPAN.sub(lambda c: " " * len(c.group()), span.text)) if "](" in span.text else ():
            target = m.group(1) or m.group(2)
            why = wrong_link(side, path, target)
            if why:
                yield finding("E", "8", path, line_at(span, m.start()), "the link %s %s" % (target, why))
        for named in named_in(span.text) if path not in S.short else ():   # of those three check 17 asks more
            for number in sorted(named.numbers - side.numbers):
                yield finding("E", "8", path, line_at(span, named.start), "todo %d has no page" % number)
        for m in S.docs_named.finditer(span.text) if S.docs + "/" in span.text else ():
            if m.group() not in side.tree.paths:
                yield finding("W", "8", path, line_at(span, m.start()), "%s does not exist" % m.group())
    for page in filter(lambda p: side.asked(p.path), side.wiki.pages()):
        for entry in page.head.get("binds", []):
            why = wrong_bind(side.tree, entry)
            if why:
                yield finding("E", "8", page.path, list(page.head).index("binds") + 2, "binds: %s" % why)


def wrong_link(side, path, target):
    """What is wrong with a link in the file `path`, or ""."""
    if re.match(r"[a-z][a-z0-9+.-]*:|//", target, re.IGNORECASE):
        return ""   # https:, mailto:, //host/
    full = linked_path(path, target)
    if not side.there(full):
        return "points at nothing"
    return "has a # into %s/, which Obsidian reads otherwise" % S.folder if "#" in target and full.startswith(S.folder + "/") else ""


def wrong_bind(tree, entry):
    """What is wrong with "docs/x.md 7.5" (a document and the numbers of its sections), or ""."""
    path, _, rest = entry.partition(" ")
    path = path.rstrip(",")
    if path not in tree.paths:
        return "%s does not exist" % path
    sections = re.match(r"(?:(?:, ?| and |\u00a7)*\d+[a-z]?(?:\.\d+)*)*", rest).group()
    for section in re.findall(r"\d+[a-z]?(?:\.\d+)*", sections):
        if not any(re.match(re.escape(section) + r"(?!\.?\d|[a-z])", text) for _, _, text in headings(tree.get(path, ""))):
            return "%s has no heading %s" % (path, section)
    return ""


def check_words(side):
    """9: a page made since the start says who asked for it, in the written form, and what the owner asked for stands in the decisions of that day."""
    named_on = {}   # the file of a day -> the todos that its entries name
    for page in side.pages:
        if page.head["id"] <= side.largest:
            continue
        task, asked, line = page.blocks.get("Task", []), page.head.get("asked"), page.starts.get("Task", 1)
        if asked:
            quote = [x for x in task if x.startswith("> ")]
            other = S.translate and any(unicodedata.name(c, "").startswith(S.translate.upper() + " ") for c in "".join(quote))
            why = ("no line " + owner_line(asked) if owner_line(asked) not in task else "none of his words as a line `> `" if not quote else
                   'his words are %s and no line begins `Translation: "`' % S.translate if other and not any(x.startswith('Translation: "') for x in task) else "")
        else:
            why = "" if any(re.match(r"No words of the owner: \S", x) for x in task) else "neither `asked` with the owner's words nor a line `No words of the owner: ...`"
        if why:
            yield finding("E", "9", page.path, line, "Task: %s" % why)
        number, day = page.head["id"], S.at("decisions/%s.md" % (asked or "")[:10])
        if asked and day not in named_on:
            named_on[day] = {n for span in spans(side.tree.get(day, "")) for named in named_in(span.text) for n in named.numbers}
        if asked and number not in named_on[day]:
            yield finding("E", "9", page.path, list(page.head).index("asked") + 2, "asked, and %s has no entry that names todo %d" % (day, number),
                          more=" (%s decide %s --at %s --todos %d)" % (S.tool, shlex.quote(page.head["title"]), shlex.quote(asked), number))


def check_length(side):
    """10: a page and the three short files can be read at one look."""
    for path in [p.path for p in side.pages] + [p for p in S.short if p in side.tree]:
        if size(side.tree[path]) > MOST:
            yield finding("W", "10", path, 0, "longer than %d bytes" % MOST, more=" (%d)" % size(side.tree[path]))


NO_LIMITS = "it has no ## Limits"


def check_status(side):
    """11: the status and the rest of a page say the same."""
    for page in side.pages:
        head, status = page.head, page.head["status"]
        own = "part" not in head
        states = side.wiki.part_states(head["id"]) if own else {p.key: bool(p.done) for p in page.parts}
        why = []
        if status == "done":
            still = [k for k, closed in states.items() if not closed]
            why += ["part %s is open" % ", ".join(still)] if still else []
            why += ["it has `%s`" % k for k in ("lane", "waits_for", "parked") if k in head]
            before = side.old.todos.get(head["id"])
            if own and not page.blocks.get("Limits") and not (before and before.head["status"] == "done"):
                why.append(NO_LIMITS)
        elif status == "in-progress" and "lane" not in head:
            why.append("it has no lane")
        elif status == "todo" and any(states.values()):
            why.append("part %s is ticked" % ", ".join(k for k, closed in states.items() if closed))
        elif status == "dropped" and "note" not in head:
            why.append("it has no note that says by whose word")
        for w in why:
            yield finding("E", "11", page.path, 2, "%s, and %s" % (status, w), more=' ("None known." is an answer)' if w == NO_LIMITS else "")


def check_waits(side):
    """12: what a page or an open part of it waits for exists (E) and is not closed yet (W); what is parked is not on the branch (W)."""
    wiki = side.wiki
    for page in side.pages:
        for word, line, part in waits_of(page):
            m = re.fullmatch(r"(\d+)(?:/(%s))?" % KEY, word)
            number, key = (int(m.group(1)), m.group(2)) if m else (0, None)
            waits = "%swaits for %s" % ("part %s " % part.key if part else "", word)
            if word == "owner":
                continue
            if number not in side.numbers:
                yield finding("E", "12", page.path, line, "%s: %s" % (waits, "no page has that number" if m else "neither the owner nor a todo or a part"))
            elif number in wiki.todos:
                parts = wiki.parts_of(number)
                closed = {"ticked": "done", "dropped": "dropped"}.get(parts[key][0] if key in parts else "", wiki.todos[number].head["status"])
                if key and parts and key not in parts:   # a page that lists no part is let pass, so the push that lists the first one brings this to pages it did not touch
                    yield finding("E" if page.path in side.history.whole else "W", "12", page.path, line, "%s: %d has no part %s" % (waits, number, key),
                                  more=" (name a part it lists, or list this one: %s part %d %s --add TITLE)" % (S.tool, number, key))
                elif closed in CLOSED and not side.history.shallow:
                    yield finding("W", "12", page.path, line, "%s, which is %s" % (waits, closed))
        for h in re.findall(r"(?<![\w-])%s(?![\w-])" % HASH, page.head.get("parked", "")):
            if side.history.on_branch(h):
                yield finding("W", "12", page.path, list(page.head).index("parked") + 2, "parked names %s, which is on %s" % (h, S.branch), h)


def renumbered(side):
    """{(commit, path)} of what a commit on the branch took away when it gave a page the next free number, part or reading because another page has the old one,
    as check 2 asks: the old name of the page, and lines of the decisions that name it. In the push that does this to a page which the branch has, the commit is
    not there yet, and it is told."""
    changed = [c for c in side.changes if c.commit in side.history.pushed]
    gone = [c for c in changed if c.status == "D" and is_page(c.path)]
    if not gone:
        return set()
    stays = lambda path: [x is None for x in name_says(path)] + [re.sub(r"\A\d+-(?:p%s-|r\d+-)?" % KEY, "", posixpath.basename(path))]   # its kind and its words
    there, came, out = {name_says(p) for p in side.tree.paths if is_page(p)}, {}, set()
    for c in changed:
        if c.status == "A" and is_page(c.path):
            came.setdefault(c.commit, []).append(c.path)
    for c in gone:
        old = name_says(c.path)
        for path in came.get(c.commit, []):   # a part and a reading go along with their todo: its number is what has to have a page still
            if stays(path) == stays(c.path) and (old if name_says(path)[0] == old[0] else (old[0], None, None)) in there:
                out.add((c.commit, c.path))
    moving = {commit for commit, _ in out}
    return out | {(c.commit, c.path) for c in changed if c.commit in moving and c.path.startswith(S.at("decisions/"))}


def check_kept(side):
    """13: no page goes and none gets another name, but for one that came second to its number."""
    ever = side.history.base | {p.path for p in side.old.pages()} | {c.path for c in side.changes if c.status == "A" and is_page(c.path) and c.commit in side.history.pushed}
    for path in sorted(ever - side.tree.paths - {path for _, path in renumbered(side)}):
        yield finding("E", "13", path, 0, "the page is gone, or has another name")


def check_sums(side):
    """14: nobody wrote into a made file, and none is gone."""
    hundreds = [S.at("%02dxx/README.md" % c) for c in sorted({n // 100 for n in side.old.todos})]
    for path in S.top_files + [S.index, S.at("README.md"), S.at("waiting.md")] + hundreds:
        if path not in side.tree:
            yield finding("E", "14", path, 0, "it is gone (%s pin)" % S.tool, more=side.history.why_not_here(path))
    for path in sorted(filter(S.made.fullmatch, side.tree)):
        if not sum_is_right(side.tree[path]):
            yield finding("E", "14", path, 1, "changed by hand: line 1 or its sum is wrong")


def forbidden(c):
    """What a Change does that is never done: a line taken out of a day's file, another text where history stands. "" when it may."""
    if S.days.match(c.path):
        return "takes %d lines out" % c.taken if c.taken else ""
    return "changes what is never changed" if c.status != "A" and (S.history.match(c.path) or is_reading(c.path)) else ""


def check_only_added(side):
    """15: the days' files only grow, what is history does not change, and the head lines have their form. The commits of a push are judged by what it
    does as a whole: a slip that it mends itself is seen by nobody else, and what two of them do together is named at both. But without the
    start file nothing was checked: that it was gone is always named."""
    whole, moved = {path for path, c in side.history.whole.items() if forbidden(c)}, renumbered(side)
    for c in side.changes:
        gone = c.path == S.start and c.status == "D"
        if forbidden(c) and (c.commit, c.path) not in moved and (c.commit in side.history.pushed or c.path in whole or gone):
            yield finding("E", "15", c.path, 0, "commit %s %s" % (c.commit[:8], forbidden(c)), c.commit,
                          " (it is back since, and nothing was checked in between: make one commit of both, or give it a line in %s: 15 %s <why>)" % (S.allow, c.commit[:8]) if gone else "")
    for path in sorted(filter(S.day_file.fullmatch, side.tree)):
        opened = fenced(side.tree[path].split("\n"))[1]
        if opened >= 0:
            yield finding("E", "15", path, opened + 1, "a fence that is never closed: nobody reads an entry behind it")
    for folder, kinds in (("decisions", ("decision",)), ("log", LOG_KINDS)):
        last = {}
        for path, e in entries_of(side.tree, folder):
            if e.kind not in kinds or not good_stamp(e.stamp) or e.stamp[:10] != posixpath.basename(path)[:-3]:
                yield finding("E", "15", path, e.line, "no head line of %s/: ## %s" % (folder, entry_line(path, e).split(": ## ", 1)[1][:80]))
            elif e.stamp < last.get(path, ""):
                yield finding("E", "15", path, e.line, "the time goes back: %s behind %s" % (e.stamp, last[path]))
            else:
                last[path] = e.stamp


def good_stamp(stamp):
    """A day with or without a time (what was carried over may have none)."""
    try:
        return bool(check_stamp(stamp if len(stamp) > 10 else stamp + " 00:00"))
    except Stop:
        return False


def check_plan(side):
    """17: every todo that the plan, the lanes and what is with the owner name has a page; with `bare_numbers` a number alone names one too."""
    for path in S.short:
        for span in side.texts.get(path, []):
            named, plain = named_in(span.text), re.sub(CODE_SPAN.pattern + r"|\A\s*\d+(?=[.)] )", lambda c: " " * len(c.group()), span.text)   # nor the number of a list
            found = [(n.start, number) for n in named for number in n.numbers]
            found += [(m.start(), int(m.group())) for m in (re.finditer(alone(r"[1-9]\d{2,17}"), plain) if S.bare_numbers else ())
                      if not any(n.start <= m.start() < n.end for n in named)]
            for at, number in sorted(found):
                if number not in side.numbers:
                    yield finding("E", "17", path, line_at(span, at), "%d has no page" % number)


def check_closed(side):
    """17 at a pin: a todo that is done or dropped has no place in the plan any more. Nobody's push is told: the plan has one writer."""
    for span in side.texts.get(S.plan, []):
        m = re.match(r"\d+\. \[?todo (\d{1,18})\b", span.text)
        page = side.wiki.todos.get(int(m.group(1))) if m else None
        if page and page.head["status"] in CLOSED:
            yield finding("W", "17", S.plan, span.line, "todo %s is %s and still has a place" % (m.group(1), page.head["status"]))


def check_sorted(side):
    """18: a page of the start with text from an older file, whose text was changed since, sorted or not, still holds all of its old text."""
    for number, before in side.old.todos.items():
        page = side.wiki.todos.get(number)
        if before.head.get("layout") == "migrated" and page and page.body != before.body and side.asked(page.path):
            missing = sort_missing(before, side.wiki.pages_of(number))
            if missing:
                yield finding("E", "18", page.path, 0, "old text is missing (%s sortcheck %d)" % (S.tool, number), more=": %d pieces" % len(missing))


def check_push(side):
    """19: code goes to the branch together with the page of its todo, and the commit that makes a page says its number."""
    touched = {name_says(f)[0] for _, files in side.push for f in files if is_page(f)}
    came = {(c.commit, c.path) for c in side.changes if c.status == "A" and is_page(c.path) and is_new(side, c.path)}
    told = set()
    for commit, files in side.push:
        named, made = subject_names(commit.subject)[0], sorted((name_says(f)[0], f) for f in files if (commit.hash, f) in came)
        if made and named and not named & touched:   # a number that was typed before `new` had printed it, or the page of a fault beside work whose own page was forgotten
            (number, path), typed = made[0], max(named)
            page, way = side.wiki.todos.get(typed), all_say((typed, []), (number, []))
            yield finding("E", "19", path, 0, "commit %s makes this page and its subject says todo %d: %s" % (commit.hash[:8], typed, commit.subject), commit.hash,
                          " (%s%s)" % ("is it about todo %d, write into %s, which this push does not change; is it about this page: " % (typed, page.path) if page else "", way))
        elif not all(map(S.not_code.match, files)):
            for number in sorted(named - touched - told):
                told.add(number)
                page = side.wiki.todos.get(number)
                yield finding("E", "19", page.path if page else S.at(""), 0, "no commit of this push changes the page of todo %d: %s %s" % (number, commit.hash[:8], commit.subject),
                              commit.hash, " (write into that page, or name only your own todo in the subject)")


def check_linked(side):
    """20: the page of a part and a reading have a line in the page of their todo; without one nobody finds them."""
    for page in side.wiki.pages():
        number, title, todo = page.head["id"], page.head["title"], side.wiki.todos.get(page.head["id"])
        if page is todo or not todo and number in side.numbers:   # a todo's page that cannot be read is told by 1
            continue
        if not todo:
            yield finding("E", "20", page.path, 0, "todo %d has no page" % number)
        elif page.path not in links_of(todo):
            if "part" in page.head:
                key = page.head["part"]
                where = "Parts" + (", in place of the line of part %s and of the text below it that this page holds" % key if key in [p.key for p in todo.parts] else "")
                line = "- part %s: %s" % (key, link_to(page.path, todo.path, title))
            else:
                by = READ_BY.search(page.body)
                where, line = "Readings", reading_line(todo, page.path, page.head["reading"], title, ", ".join(by.groups()) if by else "<who read it, when>", "<the verdict>")
            yield finding("E", "20", page.path, 0, "no line of %s links to it" % todo.path, more=" (write under %s: %s)" % (where, line))


ITEM = re.compile(r"(?:[-*+]|\d{1,2}[.)])(?:\s|$)|\s*(?:[-*+]|\d{1,2}[.)])\s*\[[ xX]?\](?!\()")   # one of a list at the margin, or a box wherever it stands
ITS_DAY = re.compile(r" since \d{4}-\d\d-\d\d(?: \d\d:\d\d)?\)$")


def check_options(side):
    """21: no question to the owner is one that `owner` tells wrongly or not at all: under Options and in owner.md each item at the margin is a box, an open
    one with its word and its day, and no box stands elsewhere. Plain lines below a question are free."""
    blocks = [(p.path, p.starts["Options"], p.blocks["Options"]) for p in side.pages if p.blocks.get("Options")]
    if S.owner in side.texts:
        blocks.append((S.owner, 1, side.tree[S.owner].split("\n")))
    for path, first, block in blocks:
        items = iter(list_items("\n".join(block)))   # one for each line that begins with `- `
        for n, (line, fence) in enumerate(zip(block, fenced(block)[0]), first):
            if ITEM.match(line) and not fence:
                item = next(items) if line.startswith("- ") else line
                word = SINCE.search(item)
                if not item.startswith("- [x] ") and not (item.startswith("- [ ] ") and word and ITS_DAY.search(word.group())):
                    yield finding("E", "21", path, n, "a question that is not in its form: %s" % line[:60],
                                  more=" (at the margin: - [ ] <question> (open since 2030-03-04). Recommended: ...; `sent` when he saw it, `his-alone` when the work waits for him)")


def check_documents(side):
    """22: the head of a document has the written form, and what it names is there; a page of research has its question, its answer, a date and a source."""
    for path in sorted(p for p in side.tree if is_document(p) and side.asked(p)):
        doc, faults = read_document(path, side.tree[path])
        for line, why in faults:
            yield finding("E", "22", path, line, why)
        if not doc.headed or faults:
            continue
        for number in sorted(set(doc.todos) - side.numbers):
            yield finding("E", "22", path, 1, "todos: todo %d has no page" % number)
        if (doc.status == "replaced") != bool(doc.replaced_by):
            yield finding("E", "22", path, 1, "`status: replaced` and `replaced_by` go together")
        elif doc.replaced_by and doc.replaced_by not in side.tree.paths:
            yield finding("E", "22", path, 1, "replaced_by: %s does not exist (a path from the top of the repository)" % doc.replaced_by)
        if doc.kind == "research":
            lines = side.tree[path].split("\n")
            heads = [(n, level, text) for n, level, text in headings(side.tree[path]) if level <= 2] + [(len(lines) + 1, 1, "")]
            filled = {text for (n, _, text), (end, _, _) in zip(heads, heads[1:]) if any(line.strip() for line in lines[n:end - 1])}
            lacks = ["nothing under " + h for h in RESEARCH[:2] if h[3:] not in filled]
            lacks += [w for w, there in (("no date", doc.date), ("no sources", doc.sources)) if not there]
            if lacks:
                yield finding("E", "22", path, 1, "a page of research with %s" % " and ".join(lacks))


CHECKS = (check_pages, check_names, check_words, check_length, check_status, check_waits, check_sums, check_plan, check_linked, check_options, check_documents)
FROM_HISTORY = (check_hashes, check_parts, check_kept, check_only_added, check_sorted, check_push)


def findings(side):
    """All findings of a tree, each once: the errors first, then by the number of the check, the file and the line."""
    out = {}
    for check in CHECKS + (() if side.history.shallow else FROM_HISTORY):
        for f in check(side):
            out.setdefault((f.check, f.path, f.text), f)
    return sorted(out.values(), key=lambda f: (f.level, int(f.check), f.path, f.line))


def let_pass(tree, f):
    """Whether check-allow.txt has a line for it: `<check> <file or hash> <reason>`."""
    for line in tree.get(S.allow, "").split("\n"):
        words = line.split(None, 2)
        if len(words) == 3 and words[0] == f.check:
            if words[1] == f.path or f.about and re.fullmatch(HASH, words[1]) and (f.about.startswith(words[1]) or words[1].startswith(f.about)):
                return True
    return False


def older_revision(place, shallow):
    """Where HEAD left the branch; None when a shallow clone does not reach so far."""
    try:
        return git(place.root, "merge-base", "HEAD", place.branch).strip()
    except Stop as e:
        if shallow:
            return None
        here = git_or(place.root, "", "rev-parse", "--verify", "--quiet", "refs/remotes/" + S.counted)
        way = S.remote if here else "%s %s" % (S.remote, REFSPEC[1:] % (S.branch, S.remote, S.branch))
        raise Stop("no commit that HEAD and %s have in common: %s (is it here? git fetch %s)" % (S.counted, e, way)) from None


def two_sides(place, tree, began, pin):
    """(the Side of HEAD, the tree it is compared with, what makes the Side of that one for a set of files): where HEAD left the branch, or with `pin` the
    start."""
    left, read = older_revision(place, is_shallow(place.root)), functools.lru_cache(maxsize=None)(read_page)   # a check changes no page
    apart = place.branch == "HEAD"   # nothing was pushed yet: all since the start is asked for, and the start itself when it brought no older text
    base = began[0] if pin or apart and brought_text(tree) else None if apart else left
    at_start = read_revision(place.root, began[0])
    older = at_start if base == began[0] else read_revision(place.root, base) if base else Tree()
    history, old = History(place, began, left, pin or apart, older.paths), Pages(at_start, read)
    now = Side(tree, history, old, history.said, history.changes, () if pin else history.push, read=read)
    if pin or apart:
        return now, older, lambda only: Side(older, history, old, only=only, read=read)   # at the start nothing had happened yet
    # What HEAD and the branch have in common is what the older tree knows of the history.
    said = [(name, c) for name, c in history.said if c.hash in history.pushed]
    return now, older, lambda only: Side(older, history, old, said, [c for c in history.changes if c.commit in history.pushed], only=only, read=read)


def before_start(place, began):
    """The tree that the start was put on; an empty one when it came with the first commit."""
    try:
        return read_revision(place.root, began[0] + "^")
    except Stop:
        return Tree()


def brought_text(tree):
    """Whether the wiki began with text from older files, which nobody mends for a push; `init` makes one that begins empty."""
    return "source" in start_says(tree.get(S.start))


def no_start(place, tree, began):
    """The one finding of a wiki without a start file, or without the commit that brought it: all the others are counted from there."""
    if S.start in tree:
        return "E15 %s: no commit brought it on top of the commit it names as `source`, and without the start nothing can be checked" % S.start
    went = git(place.root, "log", "-1", "-m", "--full-history", "--diff-filter=D", "--format=%h", "--abbrev=8", "HEAD", "--", S.start).split()
    return "E15 %s: it is gone, and without it nothing can be checked%s%s" % (
        S.start, "; commit %s took it away" % went[0] if went else "", "; put it back into the same commit, or on %s into a new one: git checkout %s -- %s" % (S.branch, began[0][:8], S.start) if began else "")


def check(place, pin=False, not_named=()):
    """The run before a push, or with `pin` the one at a pin -> (its lines, the exit code). At a pin only an error about the start file fails: all the
    others are counted from it. Files in `not_named` are not told as uncommitted."""
    if not has_commit(place.root):
        return ["check: nothing is committed yet"], 0
    tree = read_revision(place.root, "HEAD")
    if not any(p.startswith(S.folder + "/") or S.made.fullmatch(p) and is_made(tree[p]) for p in tree):
        return ["check: no pages yet"], 0   # before the start, or all of it is reverted
    began = start_commit(place)
    if not began or S.start not in tree:
        return [no_start(place, tree, began), "check%s: 1 error; nothing else was looked at" % (" --pin" if pin else "")], 1
    now, older, before = two_sides(place, tree, began, pin)
    found = findings(now) + (list(check_closed(now)) if pin else [])
    if S.start in older or began[0] in now.history.pushed or not brought_text(tree):
        if S.start in older or brought_text(tree):
            was = findings(before({f.path for f in found}))   # an old one counts only where HEAD has one
        else:   # before its start a wiki that began empty has nothing old but the documents it found
            was = check_documents(Side(before_start(place, began), now.history, now.old, only={f.path for f in found if f.check == "22"}))
        known = {(f.check, f.path, f.text) for f in was}
        is_old = lambda f: (f.check, f.path, f.text) in known
    else:   # the push that brings the wiki: it answers for its form, not for what older text says
        is_old = lambda f: f.check not in ("1", "2", "14")
    passed = [f for f in found if let_pass(tree, f)]
    new = [f for f in found if f not in passed and not is_old(f)]
    old = collections.Counter(f.check for f in found if f not in passed and is_old(f))
    lane = {p.path: " (lane %s)" % p.head["lane"] for p in now.pages if "lane" in p.head} if pin else {}
    lines = ["%s%s %s%s: %s%s%s" % (f.level, f.check, f.path, ":%d" % f.line if f.line else "", f.text, f.more, lane.get(f.path, "")) for f in new]
    if old:
        lines.append("old, not listed: " + ", ".join("check %s: %d" % (c, old[c]) for c in sorted(old, key=int)))
    if passed:
        lines.append("let pass by %s: %d" % (S.allow, len(passed)))
    if now.history.shallow:
        lines.append("not checked here: shallow clone (checks 5, 6, 13, 15, 18, 19 and the warnings of 12)")
    waiting = [p for p in uncommitted(place) if p not in not_named]
    if waiting:
        lines.append("not committed, not checked: " + ", ".join(waiting[:8]) + (" and %d more" % (len(waiting) - 8) if len(waiting) > 8 else ""))
    errors = sum(f.level == "E" for f in new)
    result = "%s, %s" % (many(errors, "error"), many(len(new) - errors, "warning"))
    apart = "; this clone has nothing of %s, so all since the start %s was asked" % (S.counted, began[0][:8])
    if pin:
        lines.append("check --pin: %s since the start %s" % (result, began[0][:8]))
    else:
        lines.append("check: %s%s" % (result, apart if place.branch == "HEAD" else "; " + brings(now.history)))
    return lines, int(any(f.level == "E" and (not pin or f.path == S.start) for f in new))


def many(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def brings(history):
    """What a push of HEAD would bring to the branch, and whether it needs the turn. The commits of a repository beside go by a push of their own."""
    if history.shallow:
        return "what the push brings is not known here"
    code_of = lambda push: [f for f in {f for _, some in push for f in some} if not S.not_code.match(f)]
    pages, code = sum(map(is_page, {f for _, some in history.push for f in some})), len(code_of(history.push))
    said = "brings %s, %s, %s of code" % (many(len(history.push), "commit"), many(pages, "page"), many(code, "file"))
    said += ": this push needs %s turn" % ("the" if code else "no") if S.turn else ""
    said = said if history.push else "brings nothing"
    for name, push in history.beside:
        if code_of(push):
            said += "; the %s beside it is %s ahead with %s of code" % (name, many(len(push), "commit"), many(len(code_of(push)), "file"))
            said += ": pushing those needs the turn" if S.turn else ""
    return said


def uncommitted(place):
    """What of the wiki and the documents lies changed in the work tree: a check reads HEAD and does not see them."""
    said = git(place.root, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all", "--", *S.top_files, S.folder, S.docs)
    return [entry[3:] for entry in said.split("\0") if entry]


# ---- sortcheck

def one_blank(text):
    return re.sub(r"\s+", " ", text)


def sort_missing(before, pages):
    """What of the old text of the page `before` does not stand in `pages` (the page, its parts, its readings) as often as it did:
    [(piece, how often it stands there, how often it should)]. The block of the old status must be the same."""
    old = [one_blank(line) for head in ("Task", "Record", "Record 2") for line in join(before.blocks.get(head, []))]
    # The links of See also and the old status are no place for old text: a piece that stands only there was dropped.
    new = one_blank("\n".join(line for p in pages for head, block in p.blocks.items() if head not in ("See also", "Before the migration") for line in block))
    # A sentence may end in bold, in a bracket or in a quote: "**Only then.** (Said twice.) More". A list is cut in front of its points: "The answer: (a) one".
    # A dot beside another cut goes with it: "One. \u00b7 Two \u00b7 (a) three".
    ends = lambda line: re.sub("(\\.[*`\"')\u201d\u2019]*) | (?=\\(%s\\) )" % KEY, lambda m: (m.group(1) or "") + "\n", line)
    pieces = dict.fromkeys(piece.strip() for line in old for piece in re.split("(?:\n|; | (?=\u00b7[ \n]))(?:\u00b7[ \n])?", ends(line)) if piece.strip())
    out = []
    for piece in pieces:
        want, have = sum(line.count(piece) for line in old), new.count(piece)
        if have < want:
            out.append((piece, have, want))
    own = next((p for p in pages if "part" not in p.head and "reading" not in p.head), None)
    if own is None or own.blocks.get("Before the migration") != before.blocks.get("Before the migration"):
        out.append(("the block ## Before the migration, as it was", 0, 1))
    return out


def rebasing(place):
    """Whether a rebase has stopped here and waits."""
    folders = git(place.root, "rev-parse", "--git-path", "rebase-merge", "--git-path", "rebase-apply").split("\n")[:2]
    return any(os.path.isdir(os.path.join(place.root, folder)) for folder in folders)


def cmd_check(place, args):
    if rebasing(place):
        raise Stop("a rebase is not finished here: end it (git rebase --continue), then check")
    lines, code = check(place, args.pin)
    print("\n".join(lines))
    return code


def cmd_subject(place, args):
    """What `check` prints where a page gets another number: it works on the repository that one stands in, which may be one beside this."""
    here, (old, new) = git(os.getcwd(), "rev-parse", "--show-toplevel").strip(), (args.old, args.new)
    if git_or(here, "", "branch", "-r", "--contains", "HEAD", "--format=%(refname:short)").split().count(S.counted):
        raise Stop("the last commit is on %s already: what others have is not written again" % S.counted)
    subject, rest = (git(here, "log", "-1", "--format=%B").rstrip("\n") + "\n").split("\n", 1)
    said = new_subject(subject, old, new, None if os.path.realpath(here) == os.path.realpath(place.root) else S.name)
    if said != subject:
        git_bytes(here, "commit", "-q", "--amend", "-F", "-", stdin=as_bytes(said + "\n" + rest))
    print("%s%s" % ("" if said != subject else "as it was: ", said))


AROUND = "git push --no-verify goes around this check"


def may_be_asked(root, text):
    """Whether a push goes to the branch, by what git's hook got on standard input, when the settings cannot be read: their fault stops no push of another
    branch. The branch is then what stands behind that key, however the rest looks; where no name stands there, or no settings are left, each that
    may be it: main, master and what the remote calls its own."""
    said = [read_file(p) for p in (os.path.join(root, f, "settings.json") for f in sorted(os.listdir(root)) if not f.startswith(".")) if os.path.isfile(p)]
    branches = {name for t in said if '"project_wiki"' in t for name in re.findall(r'"branch"\s*:\s*"([^"]*)"', t) if re.fullmatch(BRANCH_NAME, name)}
    branches = branches or {"main", "master", *git_or(root, "", "for-each-ref", "--format=%(symref:lstrip=3)", "refs/remotes").split()}
    return not pushed_in(text) or any(words[2] == "refs/heads/" + b for words in pushed_in(text) for b in branches)


def pushed_in(text):
    return [line.split(" ") for line in text.split("\n") if line.count(" ") == 3]


def cmd_pre_push(place, args):
    """What git's hook asks: on standard input a line for each branch that gets something: <its name here> <the commit> <its name there> <the commit
    it has there>. Nothing goes to the branch that `check` refuses, however the commands in front of the push were joined. No other branch is asked."""
    pushed = pushed_in(args.text)
    ours = [words for words in pushed if words[2] == "refs/heads/" + S.branch]
    commits_there = [words[1] for words in ours]
    if ours and not any(words[3].strip("0") for words in ours):
        place = place._replace(branch="HEAD")   # the remote does not have the branch yet: there is nothing to compare with
    args.pin = False
    with contextlib.redirect_stdout(sys.stderr):   # git shows both, and what is an answer to `git push` stays free of it
        if any(not commit.strip("0") for commit in commits_there):
            print("pre-push: this push takes %s away from %s, where it counts as finished; %s" % (S.branch, S.remote, AROUND))
            return 1
        if commits_there and git(place.root, "rev-parse", "HEAD").strip() not in commits_there:
            print("pre-push: the check reads HEAD, and this push brings another commit to %s: git checkout --detach <it>, then git push %s HEAD:%s; %s"
                  % (S.branch, S.remote, S.branch, AROUND))
            return 1
        # Nothing new for anybody. Behind a rebase that has stopped HEAD may be the branch's own last commit, and git would say "Everything up-to-date".
        return cmd_check(place, args) if commits_there or not pushed and rebasing(place) else 0


def cmd_sortcheck(place, args):
    began = start_commit(place)
    if not began:
        raise Stop("no commit brought %s on top of its `source`" % S.start)
    _, wiki = wiki_here(place)
    wiki.find(args.number)
    before = Pages(read_revision(place.root, began[0])).todos.get(args.number)
    if not before or before.head.get("layout") != "migrated":
        raise Stop("%d was no page with `layout: migrated` at the start %s" % (args.number, began[0][:8]))
    missing = sort_missing(before, wiki.pages_of(args.number))
    for piece, have, want in missing:
        print("missing (%d of %d): %s" % (have, want, piece))
    print("sortcheck %d: %s" % (args.number, "%d missing; old text may be cut only behind `. `, `; ` and ` \u00b7 `, and in front of `(a) ` and `(1) `; a correction goes behind the end of its sentence" % len(missing) if missing else "the old text is all there"))
    return 1 if missing else 0


# ---- a new wiki, and a new version (`init`, `update`)

MARKER = re.compile(r"(?m)^<!-- project-wiki (\d+\.\d+\.\d+) ([0-9a-f]{12}): .*-->$")
HOLDERS = re.compile(r"\{(tool|folder|docs|remote|branch|open_list)\}")


def howto_of(settings):
    """The how-to that comes with this version, with the names of this project in it and the marker at its end."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "HOWTO.md")
    text = plain_ends(read_file(path)) if os.path.isfile(path) else ""
    if not HOLDERS.search(text):   # beside a project's own copy lies its own how-to
        raise Stop("no how-to of the plugin beside %s: run the plugin's own tool/wiki.py with --root" % os.path.abspath(__file__))
    names = {"tool": settings.tool, "folder": settings.folder, "docs": settings.docs, "remote": settings.remote, "branch": settings.branch,
             "open_list": settings.open_list}
    text = HOLDERS.sub(lambda m: names[m.group(1)], text).rstrip("\n") + "\n\n"
    says = "`update` replaces what stands above this line; the project's own rules stand below it"
    return text + "<!-- project-wiki %s %s: %s -->\n" % (VERSION, sum_of(text), says)


def marker_line(text):
    """The line of the marker in a how-to, 0 without one."""
    m = MARKER.search(text)
    return text.count("\n", 0, m.start()) + 1 if m else 0


def lies_there(root, path):
    """What lies at `path`, by the name it has there, or None. Some systems take INDEX.md and index.md for one file, and a clone may come to such a one."""
    folder, name = os.path.split(os.path.join(root, path))
    names = os.listdir(folder) if os.path.isdir(folder) else []
    there = name if name in names else next((n for n in names if n.lower() == name.lower()), "")
    if not there and os.path.lexists(os.path.join(folder, name)):   # the same letters in another written form
        there = name
    return posixpath.join(posixpath.dirname(path), there) if there else None


def init(root, args):
    """`init`: everything is made in memory first, and nothing is written when one of the files is there."""
    try:
        top = git(root, "rev-parse", "--show-toplevel").strip()
    except Stop:
        raise Stop("%s is in no git repository: the wiki lives in one (git init), and --root says where" % root) from None
    if os.path.realpath(top) != os.path.realpath(root):
        raise Stop("the wiki lies at the top of a repository: --root %s" % shlex.quote(top))
    there = settings_in(root, must=False)
    if there:
        raise Stop("there is a wiki already: %s/ (`update` brings it to this version)" % there.folder)
    asked = lambda *words: git_or(root, "", *words).strip()
    remotes = asked("remote").split()
    said = {"project_wiki": FORMAT, "remote": "origin" if "origin" in remotes or not remotes else remotes[0]}
    head = asked("symbolic-ref", "--short", "refs/remotes/%s/HEAD" % said["remote"])   # what a clone was told
    known = [b for refs in ("remotes/" + said["remote"], "heads") for b in ("main", "master") if asked("rev-parse", "--verify", "--quiet", "refs/%s/%s" % (refs, b))]
    said["branch"] = args.branch or head[len(said["remote"]) + 1:] or (known + [asked("symbolic-ref", "--short", "HEAD") or "main"])[0]
    docs = (args.docs or "").rstrip("/") or lies_there(root, "docs") or ""
    docs = docs if args.docs or os.path.isdir(os.path.join(root, docs)) else ""
    said.update((k, v) for k, v in (("docs", docs), ("open_list", args.open_list), ("utc_offset", args.utc_offset)) if v)
    if "/" in args.folder or args.folder.startswith("."):
        raise Stop("folder: %s is no name of a folder at the top" % args.folder)
    settings = Settings(args.folder, said)
    use(settings)
    if settings.docs != settings.at("docs") and settings.docs.startswith(settings.folder + "/"):
        raise Stop("docs: %s lies in the wiki; its own place there is %s" % (settings.docs, settings.at("docs")))
    folder, found = os.path.join(root, settings.folder), lies_there(root, settings.folder)
    if found and (found != settings.folder or os.path.islink(folder) or not os.path.isdir(folder) or os.listdir(folder)):
        raise Stop("%s is there already: nothing written; --folder takes another name" % found)
    tree = read_folder(root)
    new = {settings.at("settings.json"): json.dumps(said, indent=2, ensure_ascii=False) + "\n",
           settings.start: json.dumps({"made": now(), "largest": 0}) + "\n",
           settings.tool: plain_ends(read_file(os.path.abspath(__file__))),
           settings.howto: howto_of(settings),
           settings.plan: "# The plan\n\nWhat comes first, and why.\n",
           settings.owner: "# With the owner, belonging to no todo\n\nWhat belongs to a todo stands in its page, under Options.\n",
           settings.short[0]: "# The lanes\n\nWho works on what.\n"}
    tree.update(new)
    new.update(made_files(tree))
    for path, option in [(settings.open_list, "--open-list"), (settings.index, "--docs")]:
        found = lies_there(root, path)
        if found:
            raise Stop("%s is there already: nothing written; %s takes another name" % (found, option))
    later = [settings.at(p) for p in ("log/2030-03-04.md", "decisions/2030-03-04.md", "00xx/0001-a-lock.md", "00xx/README.md")]
    later.append(settings.docs + "/a-lock-design.md")
    for path, rule in ignored_by(root, list(new) + later).items():   # what no commit takes in is lost for the others, and `check` would call it gone
        option = "--open-list" if path == settings.open_list else "--docs" if path.startswith(settings.docs + "/") else "--folder"
        raise Stop("git ignores %s (%s): nothing written; take that line out, or %s takes another name" % (path, rule, option))
    with only_writer(root):
        write_files(root, new)
        os.chmod(os.path.join(root, settings.tool), 0o755)
    print("made: %s" % ", ".join(new))
    print("%s counts as finished; %s" % (settings.counted, "documents: %s/" % settings.docs))
    print("next: read %s, then commit these files. The first todo: python3 %s new \"title\" --from \"source\" < text" % (settings.howto, settings.tool))
    return 0


def cmd_update(place, args):
    """Each of the two files is replaced only when it is as a version of the plugin wrote it."""
    path, mine = os.path.join(place.root, S.tool), plain_ends(read_file(os.path.abspath(__file__)))
    if os.path.realpath(path) == os.path.realpath(__file__):
        raise Stop("this is the project's own copy: run the plugin's tool/wiki.py with --root")
    new, old, theirs = howto_of(S), plain_ends(read_folder(place.root).get(S.howto, "")), own_copy(place.root)
    marker, number = MARKER.search(old), lambda version: tuple(map(int, version.split(".")))
    newest = max(version_in(theirs) or "0.0.0", marker.group(1) if marker else "0.0.0", key=number)
    if number(newest) > number(VERSION):
        raise Stop("the project has version %s and this is %s: nothing written, never to an older one" % (newest, VERSION))
    files, left = {}, []
    if theirs and sum_of(theirs) == RELEASED.get(version_in(theirs)) or not os.path.lexists(path):
        files[S.tool] = mine
    elif theirs != mine:
        left.append("%s: not as version %s was released, so somebody changed it: left; take it away and run this again to get the new one"
                    % (S.tool, version_in(theirs) or "?"))
    if not os.path.lexists(os.path.join(place.root, S.howto)):
        files[S.howto] = new
    elif not marker or sum_of(old[:marker.start()]) != marker.group(2):
        left.append("%s: changed by hand above its marker, or without one: left; what is new stands in %s"
                    % (S.howto, os.path.join(os.path.dirname(os.path.abspath(__file__)), "HOWTO.md")))
    elif new.rstrip("\n") + old[marker.end():] != old:
        files[S.howto] = new.rstrip("\n") + old[marker.end():]
    write_files(place.root, files)
    if S.tool in files:
        os.chmod(path, 0o755)
    if files:
        print("version %s: written: %s" % (VERSION, ", ".join(files)))
    elif not left:
        print("nothing to do: this project has version %s" % VERSION)
    for line in left:
        print(line)
    return 1 if left else 0


# ---- the command line

def number_word(s):
    if not re.fullmatch(r"[1-9][0-9]*", s):
        raise argparse.ArgumentTypeError("%r is no number of a todo" % s)
    return int(s)


PAGE_WORD = re.compile(r"([1-9][0-9]*)(?:/(%s))?" % KEY)


def page_word(s):
    m = PAGE_WORD.fullmatch(s)
    if not m:
        raise argparse.ArgumentTypeError("%r is no N or N/K" % s)
    return int(m.group(1)), m.group(2)


def subject_word(s):
    number, slash, keys = s.partition("/")
    return number_word(number), words_of(KEY, "keys of parts")(keys) if slash else []


def todos_word(s):
    return [] if s == "none" else [number_word(w.strip()) for w in s.split(",")]


def words_of(pattern, what):
    """A type for argparse: words with a comma between them."""
    def read(s):
        out = [w.strip() for w in s.split(",")]
        if not all(re.fullmatch(pattern, w) for w in out):
            raise argparse.ArgumentTypeError("%r is no list of %s" % (s, what))
        return out
    return read


def one_word(pattern, what):
    def read(s):
        if not re.fullmatch(pattern, s):
            raise argparse.ArgumentTypeError("%r is no %s" % (s, what))
        return s
    return read


def parser():
    top = argparse.ArgumentParser(prog=ME, description=__doc__.replace("wiki.py", ME), formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    top.add_argument("--version", action="version", version="project-wiki " + VERSION)
    top.add_argument("--root", metavar="DIR", help="the top of the repository; without it the folder above the one that this file lies in")
    top.add_argument("--no-beside", action="store_true", help="read nothing of the other repositories that `beside` in the settings names")
    subs = top.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def command(name, run, text, writes=False, reads_text=False):
        p = subs.add_parser(name, help=text, description=text, allow_abbrev=False)
        p.set_defaults(run=run, writes=writes, reads_text=reads_text)
        return p

    p = command("new", cmd_new, "a new page with the next free number; its text comes from standard input: with --asked the owner's words", writes=True, reads_text=True)
    p.add_argument("title")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--asked", metavar='"D T"', help="the owner asked for it then")
    g.add_argument("--from", dest="source", metavar="SOURCE", help="where it came from, when he did not ask for it")

    p = command("set", cmd_set, 'keys of the head; "" takes a key out', writes=True)
    p.add_argument("page", type=page_word, metavar="N[/K]")
    p.add_argument("pairs", nargs="+", metavar="key value")

    p = command("part", cmd_part, "one part of a todo: added, ticked, or given a page of its own", writes=True)
    p.add_argument("number", type=number_word, metavar="N")
    p.add_argument("key", type=one_word(KEY, "key of a part"), metavar="K")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--add", metavar="TITLE")
    g.add_argument("--done", action="store_true")
    g.add_argument("--page", action="store_true")
    p.add_argument("--waits", type=words_of(WORD, "words"), metavar="W")
    p.add_argument("--commits", type=words_of(HASH, "hashes"), metavar="H,H")
    p.add_argument("--lane", type=one_word(WORD, "word"), metavar="X")

    p = command("reading", cmd_reading, "a reading as a page of its own, whole, and its line in the page of the todo; its text comes from standard input", writes=True, reads_text=True)
    p.add_argument("number", type=number_word, metavar="N")
    p.add_argument("title")
    p.add_argument("--side", required=True, metavar="S", help="security, economy, balance, code review, ...")
    p.add_argument("--who", required=True, metavar="W")
    p.add_argument("--read", required=True, metavar="WHAT", help="what was read, at which commit")
    p.add_argument("--verdict", required=True, metavar="V", help="the result, and what of it binds")

    p = command("show", cmd_show, "the page, its part and reading pages and its commits; or a document, a day or a short file by its name")
    p.add_argument("page", metavar="N[/K]|NAME")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--head", action="store_true", help="the state without the text; of a file its headings")
    g.add_argument("--refs", action="store_true", help="where else the number is named")
    p.add_argument("--all", action="store_true", help="with --refs: also each line where a number below 100 stands without the word todo")

    p = command("find", cmd_find, "every page that holds all the words, in any order; large and small letters are the same")
    p.add_argument("words", nargs="+", metavar="WORD")
    p.add_argument("--kind", type=one_word(KIND_WORD, "kind"), metavar="K", help="todo, decision, log, file, document (all), or one of its kinds: research")
    p.add_argument("--json", action="store_true")

    p = command("tree", cmd_tree, "the wiki as a tree, or one branch of it whole")
    p.add_argument("what", nargs="?", metavar="WHAT", help="5: the pages 500 to 599; decisions, log, documents, or a kind of document")

    p = command("list", cmd_list, "all of the wiki as one JSON object")
    p.add_argument("--json", action="store_true", required=True)

    p = command("path", cmd_path, "where the page lies")
    p.add_argument("page", type=page_word, metavar="N[/K]")

    p = command("link", cmd_link, "the Markdown link to write into FILE")
    p.add_argument("page", type=page_word, metavar="N[/K]")
    p.add_argument("--in", dest="source", required=True, metavar="FILE")

    command("open", cmd_open, "every open todo, a line each")

    p = command("owner", cmd_owner, "what only the owner's word moves; with a word what is open at its recommendation, sent, owed, or all of it")
    p.add_argument("which", nargs="?", choices=("open", "sent", "owed", "all"))

    p = command("parked", cmd_parked, "what is written and not on the branch")
    p.add_argument("--lane", type=one_word(WORD, "word"), metavar="X", help="only what lane X holds or what lies on its branches or in its folder")

    p = command("decisions", cmd_decisions, "the decisions, newest last; a single one is printed whole")
    p.add_argument("--todo", type=number_word, metavar="N")
    p.add_argument("--grep", metavar="W", help="a regular expression; large and small letters are the same")
    p.add_argument("--last", type=number_word, default=10, metavar="K")

    p = command("changed", cmd_changed, "what changed since a day, a time or a commit: todos, status, parts, decisions, log, commits")
    p.add_argument("--since", metavar="WHEN", help='2030-03-04, "2030-03-04 10:20" or a commit; without it: since today began')
    p.add_argument("--until", metavar="WHEN", help="the other end, in the same forms; without it: the work tree")

    p = command("docs", cmd_docs, "the documents; with a part of a name the headings of that one")
    p.add_argument("name", nargs="?", metavar="NAME")

    p = command("doc", cmd_doc, "a new document with its head; its text comes from standard input", writes=True, reads_text=True)
    p.add_argument("title")
    p.add_argument("--kind", required=True, type=one_word(KIND_WORD, "kind"), metavar="K", help="one word: research, design, guide, report, ...")
    p.add_argument("--todos", type=todos_word, metavar="N,N")
    p.add_argument("--source", action="append", metavar="S", help="an address or a path; once for each")

    p = command("decide", cmd_decide, "an entry in the decisions of its day; its text comes from standard input", writes=True, reads_text=True)
    p.add_argument("title")
    p.add_argument("--at", required=True, metavar='"D T"')
    p.add_argument("--todos", required=True, type=todos_word, metavar="N,N|none")

    p = command("log", cmd_log, "an entry in today's log; its text comes from standard input", writes=True, reads_text=True)
    p.add_argument("kind", choices=LOG_KINDS, metavar="KIND", help=", ".join(LOG_KINDS))
    p.add_argument("title")

    command("pin", cmd_pin, "writes the made files again", writes=True)

    p = command("index", cmd_index, "a made file as the pages give it now, to the screen")
    p.add_argument("file", metavar="FILE")

    p = command("check", cmd_check, "what is wrong in the wiki of HEAD and was not where it left the branch")
    p.add_argument("--pin", action="store_true", help="what is wrong now and was not at the start; fails only for the start file itself")

    command("pre-push", cmd_pre_push, "what git's hook `pre-push` runs: asks `check` when the push goes to the branch", reads_text=True)

    p = command("subject", cmd_subject, "gives the last commit of the repository one stands in another todo or part in its subject, and takes what is "
                "added to the index along; a commit that does not name OLD stays as it is. `check` prints it where it is needed")
    p.add_argument("old", type=subject_word, metavar="OLD", help="12, or 12/3 for its part 3")
    p.add_argument("new", type=subject_word, metavar="NEW", help="13, 12/4, or 13/1,2 for the parts 1 and 2 of 13")

    p = command("init", None, "a new wiki in this repository; writes over nothing, commits nothing")
    p.add_argument("--folder", default="wiki", help="its folder, at the top (wiki)")
    p.add_argument("--branch", metavar="B", help="what counts as finished; without it what the remote calls its main branch, else main or master, else the one that is checked out")
    p.add_argument("--docs", metavar="DIR", help="the folder of the documents; without it docs/ when there is one, else docs/ in the wiki")
    p.add_argument("--open-list", metavar="FILE", help="the made list of open todos (TODO.md)")
    p.add_argument("--utc-offset", metavar="+02:00", help="of every time in the wiki; without it the machine's own")

    command("update", cmd_update, "brings the project's copy of this file and its how-to to this version; what was changed by hand is left", writes=True)

    p = command("sortcheck", cmd_sortcheck, "whether the old text of a sorted page is all there")
    p.add_argument("number", type=number_word, metavar="N")

    return top


def main(argv=None, root=ROOT):
    """Runs one command on the project at `root` and gives the exit code (wrong use of argparse ends the program with 2)."""
    args = parser().parse_args(argv)
    is_told, root = bool(args.root), os.path.abspath(args.root or root)
    try:
        if not is_told and os.path.isfile(os.path.join(root, ".claude-plugin", "plugin.json")) and not settings_in(root, must=False):
            raise Stop("this is the tool in the plugin's folder, not a project's copy: --root DIR says which project")
        if args.command == "init":
            return init(root, args)
        try:
            root, settings = project_at(root) if is_told else (root, settings_in(root))
            use(settings)
        except Stop as e:
            if args.command != "pre-push":
                raise
            if not may_be_asked(root, read_input(from_git=True)):
                return 0
            raise Stop("the settings of the wiki are gone, and without them no push can be checked: put its settings.json back") if isinstance(e, NoWiki) else e
        args.text = read_input(args.command == "pre-push") if args.reads_text else ""   # before anything is read: it may take its time
        with only_writer(root) if args.writes else contextlib.nullcontext():
            return args.run(place_of(root, not args.no_beside), args) or 0
    except (Stop, WrongUse, OSError) as e:
        if args.command == "pre-push" and isinstance(e, Stop):
            e = Stop("%s (%s)" % (e, AROUND))
        return tell_stop(e)


def tell_stop(e, name=ME):
    """Why a command ends, in one line on standard error. The exit code."""
    if isinstance(e, FileNotFoundError) and e.filename in (None, "git"):   # Windows does not say which program it did not find
        e = Stop("git is not here: install it, or put it on the PATH")
    print("%s: %s" % (name, "%s: %s" % (e.strerror or e, e.filename or "") if isinstance(e, OSError) else e), file=sys.stderr)
    return 2 if isinstance(e, WrongUse) else 1


class Shown:
    """Standard output or error where it is a screen: text of the project is data, so nothing in it may colour, move or hide what stands there. In a pipe or
    a file every byte stays."""

    def __init__(self, stream):
        self.stream = stream

    def write(self, text):
        unseen = lambda c: c not in "\n\t" and unicodedata.category(c) in ("Cc", "Cs") or TURNS.match(c)
        return self.stream.write(text if text.isascii() and text.isprintable() else "".join("?" if unseen(c) else c for c in text))

    def __getattr__(self, name):
        return getattr(self.stream, name)


def as_program(run):
    """Runs `run` as the program, with text in and out, messages too, that is UTF-8 with plain line ends on every system."""
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)   # `show 12 | head` ends without a complaint
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if stream is not None:
            stream.reconfigure(encoding="utf-8", errors="surrogateescape", **({} if stream is sys.stdin else {"newline": "\n"}))
    sys.stdout, sys.stderr = [Shown(stream) if stream is not None and stream.isatty() else stream for stream in (sys.stdout, sys.stderr)]
    sys.exit(run())


if __name__ == "__main__":
    as_program(main)
