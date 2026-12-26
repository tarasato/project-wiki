#!/usr/bin/env python3
"""The tests of what a project gets by itself: `init` with nothing but the defaults, `update`, documents, find, tree, list and the hook before a push.

    python3 tests/test_more.py [Class[.test]]

Small git repositories in a temporary folder, with their own name and mail and without the settings of the machine. No test asserts a time."""
import contextlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
try:
    import pty
except ImportError:
    pty = None   # Windows

sys.dont_write_bytecode = True
TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tool")
sys.path.insert(0, TOOL)
import wiki as w  # noqa: E402

GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Tester", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "Tester", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
RESEARCH = "## Question\n\nWhich lock?\n\n## Answer\n\nThe brass one.\n\n## What it rests on\n\nTwo tries.\n\n## Not certain\n\nRust.\n"


class Project(unittest.TestCase):
    """A test with an empty folder of its own, `self.root`."""

    def setUp(self):
        holder = tempfile.TemporaryDirectory(prefix="wiki-")
        self.addCleanup(holder.cleanup)
        self.top = os.path.realpath(holder.name)
        self.root = os.path.join(self.top, "project")
        os.mkdir(self.root)
        patch = mock.patch.dict(os.environ, dict({k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, **GIT_ENV), clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def git(self, *args, root=None):
        run = subprocess.run(["git", "-C", root or self.root] + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(run.returncode, 0, run.stdout.decode("utf-8"))
        return run.stdout.decode("utf-8")

    def write(self, files):
        for path, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(self.root, path)), exist_ok=True)
            with open(os.path.join(self.root, path), "w", encoding="utf-8", newline="") as f:
                f.write(text)

    def read(self, path):
        with open(os.path.join(self.root, path), encoding="utf-8", newline="") as f:
            return f.read()

    def files(self):
        """{path: bytes} of everything in the project but git's own."""
        out = {}
        for folder, below, names in os.walk(self.root):
            below[:] = [d for d in below if d != ".git"]
            for name in names:
                path = os.path.join(folder, name)
                with open(path, "rb") as f:
                    out[os.path.relpath(path, self.root).replace(os.sep, "/")] = f.read()
        return out

    def commit(self, subject, files=None):
        self.write(files or {})
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", subject)

    def run_wiki(self, *args, text="", code=0):
        """One command of the plugin's tool -> (what it printed, what it said on standard error)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(text)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                got = w.main(["--root", self.root] + list(args))
            except SystemExit as e:
                got = e.code
        self.assertEqual(got, code, "%s: %s%s" % (args, out.getvalue(), err.getvalue()))
        return out.getvalue(), err.getvalue()

    def out(self, *args, **more):
        return self.run_wiki(*args, **more)[0]

    def refused(self, *args, code=1, **more):
        return self.run_wiki(*args, code=code, **more)[1]

    def start(self, branch="main", files=None):
        """A repository with a wiki, both committed."""
        self.git("init", "-q", "-b", branch)
        if files:
            self.commit("The project", files)
        self.out("init")
        self.commit("Wiki: set up")

    def with_remote(self):
        self.remote = os.path.join(self.top, "remote.git")
        w.git(self.top, "init", "-q", "--bare", self.remote)
        self.git("remote", "add", "origin", self.remote)


class InitTest(Project):
    MADE = {"wiki/settings.json", "wiki/start.json", "wiki/wiki.py", "wiki/HOWTO.md", "wiki/plan.md", "wiki/owner.md", "wiki/lanes.md", "TODO.md",
            "wiki/README.md",
            "wiki/waiting.md", "wiki/docs/INDEX.md"}

    def test_an_empty_repository(self):
        """Before its first commit: every command answers, and says what is not there yet."""
        self.git("init", "-q", "-b", "main")
        self.assertIn("no wiki in ", self.refused("open"))
        self.out("init")
        self.assertEqual(set(self.files()), self.MADE)
        self.assertEqual(self.git("log", "--oneline", "--all"), "")   # it commits nothing
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        for args in (("open",), ("owner",), ("parked",), ("docs",), ("tree",), ("list", "--json"), ("pin",), ("show", "plan"), ("index", "TODO.md")):
            self.assertEqual(self.run_wiki(*args)[1], "", args)
        for args in (("check",), ("check", "--pin")):
            self.assertEqual(self.out(*args), "check: nothing is committed yet\n")
        self.assertEqual(self.refused("changed"), "wiki.py: nothing is committed yet\n")
        self.assertEqual(self.run_wiki("new", "A lock", "--from", "the plan"), ("wiki/00xx/0001-a-lock.md\n", ""))   # no remote: nothing is said about a fetch
        self.assertIn("none", self.out("show", "1").split("name it:")[1])

    def test_every_command_in_a_project_with_nothing_but_the_defaults(self):
        self.start()
        self.assertEqual(self.out("check").count("\n"), 1)
        self.assertEqual(self.out("new", "A lock", "--asked", "2030-03-04 10:20", text="**Owner, 2030-03-04 10:20**\n> a lock, please\n"),
                         "wiki/00xx/0001-a-lock.md\n")
        self.assertTrue(self.read("wiki/00xx/0001-a-lock.md").endswith("\n## Task\n\n**Owner, 2030-03-04 10:20**\n> a lock, please\n"))
        self.out("new", "A garden", "--from", "the plan")
        self.out("part", "1", "1", "--add", "the bolt")
        self.out("part", "1", "2", "--add", "the key", "--waits", "2")
        self.out("part", "1", "2", "--page", "--lane", "b")
        self.out("part", "1", "1", "--done")
        self.out("set", "1", "status", "in-progress", "lane", "a")
        self.out("reading", "1", "the bolt", "--side", "security", "--who", "lane b", "--read", "part 1", "--verdict", "it holds", text="All of it.")
        self.out("decide", "Brass", "--at", "2030-03-04 11:00", "--todos", "1", text="Because of the rain.")
        self.out("log", "round", "closed", text="All is well.")
        self.out("doc", "Which lock", "--kind", "research", "--todos", "1", "--source", "https://example.org/locks", text=RESEARCH)
        self.out("pin")
        self.commit("Todo 1 part 1: the bolt", {"door.txt": "a bolt\n"})
        self.assertRegex(self.out("check"), r"^check: 0 errors, 0 warnings; this clone has nothing of origin/main, "
                                            r"so all since the start [0-9a-f]{8} was asked\n$")
        self.assertRegex(self.out("check", "--pin"), r"^check --pin: 0 errors, 0 warnings since the start [0-9a-f]{8}\n$")
        self.assertRegex(self.out("show", "1", "--head"), r"\nCommits on HEAD that name it:\nhere [0-9a-f]{8} .* Todo 1 part 1: the bolt\n")
        self.assertIn("todo 1", self.out("show", "1", "--refs"))
        self.assertEqual(self.out("path", "1"), "wiki/00xx/0001-a-lock.md\n")
        self.assertEqual(self.out("link", "1", "--in", "wiki/plan.md"), "[todo 1](00xx/0001-a-lock.md)\n")
        self.assertIn("Because of the rain.", self.out("decisions", "--grep", "brass"))
        self.assertIn("new todos: 2", self.out("changed"))   # also when the first commit is of today
        self.assertIn("Which lock", self.out("docs", "which"))
        self.assertIn("- [1](wiki/00xx/0001-a-lock.md). [IN PROGRESS] A lock (lane=a parts=1/2)\n", self.read("TODO.md"))
        self.assertIn("- research: 1; the newest: Which lock, ", self.read("wiki/README.md"))
        self.out("set", "2", "status", "dropped")
        self.commit("Todo 2: page: dropped")
        self.assertIn("E11 wiki/00xx/0002-a-garden.md:2: dropped, and it has no note", self.out("check", code=1))

    def test_every_link_of_a_made_file_leads_somewhere(self):
        self.start()
        self.out("new", "A lock", "--from", "the plan")
        self.out("doc", "Which lock", "--kind", "guide")
        self.out("decide", "Brass", "--at", "2030-03-04 11:00", "--todos", "1")
        self.out("pin")
        for path in ("TODO.md", "wiki/README.md", "wiki/waiting.md", "wiki/docs/INDEX.md", "wiki/00xx/README.md"):
            for target in re.findall(r"\]\(([^)]+)\)", self.read(path)):
                self.assertTrue(os.path.exists(os.path.join(self.root, os.path.dirname(path), target)), "%s: %s" % (path, target))

    def test_docs_and_a_list_of_its_own(self):
        """It stops at the file that is there and writes nothing; with another name it goes on, and no byte of the project changes."""
        self.git("init", "-q", "-b", "main")
        self.commit("The project", {"TODO.md": "- a lock\n", "docs/doors-design.md": "# Doors\n\n## 1. Hinges\n",
                                    "docs/notes.md": "---\ntitle: of another program\nlayout: page\n---\n\n# Notes\n"})
        before = self.files()
        self.assertEqual(self.refused("init"), "wiki.py: TODO.md is there already: nothing written; --open-list takes another name\n")
        self.assertEqual(self.files(), before)
        self.out("init", "--open-list", "OPEN.md")
        after = self.files()
        self.assertEqual({p: after[p] for p in before}, before)
        self.assertEqual(json.loads(self.read("wiki/settings.json"))["docs"], "docs")
        index = self.read("docs/INDEX.md")
        self.assertIn("## Design\n\n- [docs/doors-design.md](doors-design.md)\n  - Doors\n    - 1. Hinges\n", index)
        self.assertIn("## Other\n\n- [docs/notes.md](notes.md)\n  - Notes\n", index)
        self.commit("Wiki: set up")
        self.assertEqual(self.out("check").count("\n"), 1)   # the heads of other programs are nobody's fault

    def test_a_document_that_was_there_with_a_head_of_another_form(self):
        """It is no fault of the push that brings the wiki, whether the branch is there already or not. One that comes with that push is."""
        head = "---\nkind: Notes\ntitle: Doors\n---\n\n# Doors\n"
        self.git("init", "-q", "-b", "main")
        self.commit("The project", {"docs/doors.md": head})
        self.with_remote()
        self.out("init")
        self.commit("Wiki: set up")
        self.assertIn("old, not listed: check 22: 2\ncheck: 0 errors", self.out("check"))   # nothing was pushed yet
        self.git("push", "-q", "origin", "HEAD~1:refs/heads/main")
        self.git("fetch", "-q")
        self.assertIn("old, not listed: check 22: 2\ncheck: 0 errors", self.out("check"))
        self.commit("A document", {"docs/locks.md": head})
        self.assertEqual([x[:22] for x in self.out("check", code=1).split("\n") if x[:1] == "E"], ["E22 docs/locks.md:2: v", "E22 docs/locks.md:3: v"])

    def test_what_it_never_writes_over(self):
        for path, option in (("docs/INDEX.md", "--docs"), ("docs/index.md", "--docs"), ("todo.md", "--open-list"), ("wiki/notes.md", "--folder")):
            with self.subTest(path):
                shutil.rmtree(self.root)
                os.mkdir(self.root)
                self.git("init", "-q")
                self.write({path: "mine\n"})
                self.assertIn("is there already: nothing written; %s takes another name" % option, self.refused("init"))
                self.assertEqual(self.files(), {path: b"mine\n"})

    def test_a_name_that_is_there_in_other_letters(self):
        """Some systems take them for one."""
        self.git("init", "-q")
        self.write({"Wiki/notes.txt": "mine\n", "Docs/doors.md": "# Doors\n"})
        with mock.patch.object(w.os.path, "lexists", return_value=True):   # as there: yes to either name
            self.assertEqual((w.lies_there(self.root, "wiki"), w.lies_there(self.root, "Docs/DOORS.md")), ("Wiki", "Docs/doors.md"))
        self.assertIn("Wiki is there already: nothing written; --folder takes another name", self.refused("init"))
        self.out("init", "--folder", "notes")
        self.assertIn("[Docs/doors.md](doors.md)", self.read("Docs/INDEX.md"))
        self.assertEqual(sorted(n for n in os.listdir(self.root) if n.lower() == "docs"), ["Docs"])
        self.write({"Docs/Locks-Guide.md": "# Locks\n"})
        self.assertIn("Docs/Locks-Guide.md is there already", self.refused("doc", "Locks", "--kind", "guide"))

    def test_what_git_ignores_is_no_place(self):
        """No commit would take the file in: then it is there for one, and gone for all the others."""
        for rule, path, option in (("TODO.md", "TODO.md", "--open-list"), ("docs/", "docs/INDEX.md", "--docs"), ("log/", "wiki/log/2030-03-04.md", "--folder"),
                                   ("[0-9]*/", "wiki/00xx/0001-a-lock.md", "--folder")):
            with self.subTest(rule):
                shutil.rmtree(self.root)
                os.mkdir(self.root)
                self.git("init", "-q")
                self.write({".gitignore": "*.tmp\n%s\n" % rule, "docs/a.txt": "a\n"})
                before = self.files()
                self.assertEqual(self.refused("init"), "wiki.py: git ignores %s (.gitignore:2: %s): nothing written; take that line out, or %s takes another name\n" % (
                    path, rule, option))
                self.assertEqual(self.files(), before)
        self.write({".gitignore": "*.md\n!*.md\n"})   # the last line that fits is the one that counts
        self.out("init")

    def test_a_second_time_and_in_the_wrong_place(self):
        self.assertIn("is in no git repository", self.refused("init"))
        self.start()
        self.assertIn("there is a wiki already: wiki/", self.refused("init", "--folder", "other"))
        os.mkdir(os.path.join(self.root, "below"))
        self.root = os.path.join(self.root, "below")
        self.assertIn("the wiki lies at the top of a repository: --root ", self.refused("init"))
        self.assertEqual(os.listdir(self.root), [])

    def test_which_branch_and_which_remote(self):
        self.git("init", "-q", "-b", "trunk")
        self.out("init")
        self.assertEqual(json.loads(self.read("wiki/settings.json")), {"project_wiki": 1, "remote": "origin", "branch": "trunk"})
        self.commit("Wiki: set up")
        self.with_remote()
        self.git("push", "-q", "origin", "trunk")
        self.git("symbolic-ref", "HEAD", "refs/heads/trunk", root=self.remote)
        for name, more, branch in (("clone", (), "trunk"), ("other", ("--branch", "release/1"), "release/1")):
            self.root = os.path.join(self.top, name)
            w.git(self.top, "clone", "-q", self.remote, self.root)
            shutil.rmtree(os.path.join(self.root, "wiki"))
            os.remove(os.path.join(self.root, "TODO.md"))
            self.git("checkout", "-q", "-b", "mine")   # what is checked out is not what counts
            self.out("init", *more)
            self.assertEqual(json.loads(self.read("wiki/settings.json"))["branch"], branch)

    def test_a_local_main_goes_before_the_branch_that_is_checked_out(self):
        for name in ("main", "master"):
            with self.subTest(name):
                self.root = os.path.join(self.top, name)
                os.mkdir(self.root)
                self.git("init", "-q", "-b", name)
                self.commit("The project", {"a.txt": "a\n"})
                self.git("checkout", "-q", "-b", "feature-x")
                self.assertIn("origin/%s counts as finished" % name, self.out("init"))

    def test_the_tool_of_the_plugin_without_a_project(self):
        """Its own folder is no project, whoever forgets --root."""
        plugin = os.path.join(self.top, "plugin")
        self.write({"../plugin/.claude-plugin/plugin.json": "{}", "../plugin/a.txt": "a\n"})
        w.git(plugin, "init", "-q")
        for args in (["open"], ["init"]):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(w.main(args, plugin), 1)
            self.assertEqual(err.getvalue(), "wiki.py: this is the tool in the plugin's folder, not a project's copy: --root DIR says which project\n")
        self.assertEqual(sorted(os.listdir(plugin)), [".claude-plugin", ".git", "a.txt"])

    def test_names_that_lead_out_or_say_something_to_git(self):
        self.git("init", "-q")
        for args in (("--docs", "../away"), ("--docs", "/tmp"), ("--docs", "C:\\away"), ("--open-list", "a/../../b.md"), ("--branch=--upload-pack=x",),
                     ("--folder", "../x"),
                     ("--folder", ".git"), ("--utc-offset", "7"), ("--docs", ".git/x")):
            self.refused("init", *args)
            self.assertEqual(self.files(), {}, args)

    def test_offset_and_folder(self):
        self.git("init", "-q")
        self.out("init", "--folder", "notes", "--utc-offset", "+05:30", "--docs", "papers/")
        self.assertEqual(w.S.zone.utcoffset(None).total_seconds(), 5.5 * 3600)
        self.assertTrue(os.path.exists(os.path.join(self.root, "papers", "INDEX.md")))
        self.assertIn("python3 notes/wiki.py COMMAND", self.read("notes/HOWTO.md"))
        self.assertIsNone(w.HOLDERS.search(self.read("notes/HOWTO.md")))
        self.assertEqual(self.out("new", "x", "--from", "y"), "notes/00xx/0001-x.md\n")


class SettingsTest(Project):
    def test_what_is_refused_is_one_line(self):
        self.start()
        for said, why in (('{"project_wiki": 2}', "project_wiki: not 1"), ('{"project_wiki": 1, "colour": "red"}', "unknown key colour"),
                          ('{"project_wiki": 1, "turn": "yes"}', "turn: 'yes' is no true or false"),
                          ('{"project_wiki": 1, "docs": "../x"}', "is no path inside this repository"), ('{"project_wiki": 1, "docs": "wiki"}',
                                                                                                         "a folder of their own"),
                          ('{"project_wiki": 1, "remote": "ext::sh -c x"}', "is no name"), ('{"project_wiki": 1, "beside": [{"path": "x"}]}',
                                                                                            "beside: not of the form"),
                          ('{"project_wiki": 1,}', "no JSON"), ('{"project_wiki": 1, "no_code": [7]}',
                                                                "is no path"), ('{"project_wiki": 1, "utc_offset": "+2"}', "+02:00"),
                          ('{"project_wiki": 1, "docs": "my docs"}', "docs: 'my docs' has a blank, or a character that a shell reads")):
            self.write({"wiki/settings.json": said})
            err = self.refused("open")
            self.assertTrue(err.startswith("wiki.py: wiki/settings.json: "), err)
            self.assertIn(why, err)
            self.assertEqual(err.count("\n"), 1)

    def test_a_path_that_git_or_a_shell_takes_for_more(self):
        """.git by every name that some system has for it, and what would end a command that is printed with the path in it."""
        self.start()
        for path in (".git", ".git/hooks/pre-commit", ".GIT/hooks/x", "a/.Git/config", "GIT~1/hooks/x", ".git /x", ".git./x", ".g\u200cit/x",
                     "a.md;touch x", "$(touch x).md", "a`b`.md", "a&b.md", "it's.md", "a\nb.md", "my list.md"):
            with self.subTest(path):
                self.write({"wiki/settings.json": json.dumps({"project_wiki": 1, "open_list": path})})
                self.assertRegex(self.refused("open"), "is no path inside this repository|a shell reads as more than a name")
        for path in ("my-list.md", "\u03bb.md", ".github/open.md", "a.git/x.md", "gitter.md"):
            self.assertEqual(w.inner_path("open_list", path), path)
        self.assertEqual(w.inner_path("no_code", "app/(shop)/my page.txt"), "app/(shop)/my page.txt")   # stands in no command

    def test_the_line_of_its_own_in_a_list_that_is_plain_text(self):
        self.start()
        self.write({"wiki/settings.json": '{"project_wiki": 1, "open_list": "open", "open_list_line": "echo hello"}'})
        self.assertIn("\n# echo hello\n", self.out("index", "open"))

    def test_settings_that_go_too_deep(self):
        self.start()
        self.write({"wiki/settings.json": '{"project_wiki": 1, "beside": ' + "[" * 200000})
        err = self.refused("open")
        self.assertTrue(err.startswith("wiki.py: wiki/settings.json: no JSON: ") and err.count("\n") == 1, err)

    def test_a_link_inside_the_repository(self):
        """Only to a page or a document: not to what git ignores, nor to git's own files."""
        self.start()
        self.write({".env": "TOKEN=1\n", "notes.md": "TOKEN=2\n", "wiki/docs/real.md": "# Real\n"})
        folder = os.path.join(self.root, "wiki", "docs")
        try:
            for name, target in (("env.md", "../../.env"), ("git.md", "../../.git/config"), ("notes.md", "../../notes.md"), ("good.md", "real.md")):
                os.symlink(target, os.path.join(folder, name))
        except OSError:
            self.skipTest("no links on this system")
        self.assertEqual([line.split()[1] for line in self.out("docs").split("\n")[:-1]], ["wiki/docs/good.md", "wiki/docs/real.md"])
        self.assertIn("nothing holds TOKEN", self.refused("find", "TOKEN"))

    def test_two_wikis(self):
        self.start()
        self.write({"other/settings.json": '{"project_wiki": 1}', "third/settings.json": '{"colour": "red"}'})
        self.assertIn("two wikis in ", self.refused("open"))

    def test_a_link_out_of_the_repository_is_not_read(self):
        self.start()
        away = os.path.join(self.top, "away.md")
        with open(away, "w", encoding="utf-8") as f:
            f.write("# Of somebody else\n")
        try:
            os.symlink(away, os.path.join(self.root, "wiki", "docs", "x.md"))
            os.symlink(self.top, os.path.join(self.root, "wiki", "docs", "y"))
        except OSError:
            self.skipTest("no links on this system")
        self.assertEqual(self.out("docs"), "none\n")
        self.assertIn("no documents, days and short files have docs/x in", self.refused("show", "docs/x"))

    def test_a_repository_beside(self):
        """Its commits are shown with the todo they name, and a hash of it in a page is none that nobody knows."""
        self.start()
        beside = os.path.join(self.top, "server")
        w.git(self.top, "init", "-q", "-b", "main", beside)
        w.git(beside, "commit", "-q", "--allow-empty", "-m", "Todo 1 (here) part 1: the hinge")
        hashed = w.git(beside, "rev-parse", "--short=12", "HEAD").strip()
        w.git(beside, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.write({"wiki/settings.json": '{"project_wiki": 1, "beside": [{"name": "server", "path": "../server", "env": "MY_SERVER", "todos": true}]}'})
        self.out("new", "A lock", "--from", "the plan", text="See `%s`." % hashed)
        self.commit("Todo 1: page")
        self.assertRegex(self.out("show", "1"), r"\nserver [0-9a-f]{8} .* Todo 1 \(here\) part 1: the hinge\n")
        with mock.patch.dict(os.environ, {"MY_SERVER": os.path.join(self.top, "nowhere")}):
            self.assertIn("server: not looked at\n", self.out("show", "1"))
        self.assertIn("server: not looked at\n", self.out("--no-beside", "show", "1"))
        self.assertIn("server 1: git -C ../server log --oneline HEAD", self.out("changed", "--since", "2000-01-01"))
        self.assertIn("server: not looked at\n", self.out("--no-beside", "changed", "--since", "2000-01-01"))


class OddTest(Project):
    """What nobody writes by accident, and somebody else may: a wiki can come from anywhere."""

    def setUp(self):
        super().setUp()
        self.start()
        self.out("new", "A lock", "--from", "the plan")
        self.out("new", "A bell", "--from", "the plan")
        self.out("decide", "A brass bell", "--at", "2030-03-04 10:20", "--todos", "2", text="Yes.")
        self.commit("Todo 1: page: a lock, and todo 2: a bell")

    def test_a_number_with_more_digits_than_python_reads(self):
        number, bell = "9" * 5000, "wiki/00xx/0002-a-bell.md"
        self.assertEqual(w.todos_named("todo %s and todo %s" % (number, "9" * 19)), [])
        self.assertEqual([n.numbers for n in w.todos_named("todos 12, %s and 14" % number)], [{12}])
        self.assertEqual(w.subject_names("Todo 1 part %s-%s: x" % (number, number)), w.subject_names("Todo 1: x"))
        self.write({bell: self.read(bell) + "\nSee todo %s.\n" % number, "wiki/plan.md": self.read("wiki/plan.md") + "\n1. todo %s\n" % number,
                    "wiki/decisions/2030-03-04.md": self.read("wiki/decisions/2030-03-04.md").replace("Todos: 2.", "Todos: %s." % number)})
        self.commit("Todo 2: page: a number")
        self.git("commit", "-q", "--allow-empty", "-F", os.path.join(self.root, "wiki", "plan.md"))   # a subject with it, too
        for args in (("show", "1"), ("show", "1", "--refs"), ("list", "--json"), ("tree",), ("decisions", "--todo", "1"), ("changed", "--since", "HEAD~2"), ("pin",)):
            with self.subTest(args):
                self.out(*args, code=1 if args == ("decisions", "--todo", "1") else 0)
        self.write({bell: self.read(bell) + "\n## Parts\n\n- [ ] part %s: the rope\n" % number})
        self.assertIn(bell, self.refused("open"))
        self.assertIn(bell, self.refused("changed", "--since", "HEAD"))

    def test_a_day_before_all_commits_and_one_behind_them(self):
        """Git knows no commit before 1970, and Python not every day there."""
        for zone in ("", "+14:00", "-12:00"):
            self.write({"wiki/settings.json": json.dumps(dict({"project_wiki": 1}, **({"utc_offset": zone} if zone else {})))})
            for day in ("0001-01-01", "1900-01-01", "1970-01-01", "1970-01-02", "2000-01-01"):
                with self.subTest(day=day, zone=zone):
                    self.assertIn("\n\nnew todos: 2 (todo 2)\n", self.out("changed", "--since", day))
                    self.assertIn("no commit before " + day, self.refused("changed", "--since", "HEAD", "--until", day))
            for day in ("2900-01-01", "9999-12-31"):
                with self.subTest(day=day, zone=zone):
                    self.assertIn("nothing changed in the wiki", self.out("changed", "--since", day))

    def test_a_pattern_that_python_does_not_take(self):
        for pattern in ("(", "x{9999999999999}", "(" * 5000 + ")" * 5000):
            self.assertIn("decisions --grep: ", self.refused("decisions", "--grep", pattern, code=2))

    def test_an_old_text_that_is_not_in_the_clone(self):
        path = "wiki/00xx/0001-a-lock.md"
        self.commit("Todo 1: page: more", {path: self.read(path) + "\nMore.\n"})
        blob = self.git("rev-parse", "HEAD~1:" + path).strip()
        file = os.path.join(self.root, ".git", "objects", blob[:2], blob[2:])
        os.chmod(file, 0o600)
        os.remove(file)
        with mock.patch.object(w, "TEXTS", {}):   # what the commands before this one have read
            self.assertIn("this clone was made without all the old texts", self.refused("changed", "--since", "HEAD~1"))
            self.assertIn("nothing changed", self.out("changed", "--since", "HEAD"))


class WorkspaceTest(Project):
    """A repository without a wiki that holds others in its first level."""

    def below(self, *folders):
        """The workspace with these repositories in it, each with a wiki, a page and one commit."""
        top = self.root
        self.git("init", "-q", "-b", "main")
        for folder in folders:
            self.root = os.path.join(top, folder)
            os.mkdir(self.root)
            self.start(files={"src/door.py": "door = 1\n"})
            self.out("new", "A lock for " + folder, "--from", "the plan")
            self.root = top

    def test_the_one_that_has_a_wiki_is_meant(self):
        self.below("app")
        os.makedirs(os.path.join(self.root, "server", ".git"))
        self.write({"notes/wiki/settings.json": '{"project_wiki": 1}'})   # no repository of its own
        self.assertEqual(self.run_wiki("open")[1], "the wiki of app/\n")
        self.assertIn("A lock for app", self.out("show", "1"))
        self.assertEqual(json.loads(self.out("list", "--json"))["todos"][0]["path"], "wiki/00xx/0001-a-lock-for-app.md")
        self.assertEqual(self.out("new", "A bell", "--from", "the plan"), "wiki/00xx/0002-a-bell.md\n")
        self.assertIn("app/wiki/00xx/0002-a-bell.md", self.files())
        self.git("add", "-A", root=os.path.join(self.root, "app"))
        self.git("commit", "-q", "-m", "Todo 1: a lock, and todo 2: a bell", root=os.path.join(self.root, "app"))
        self.assertIn("0 errors", self.out("check"))
        self.assertIn(w.VERSION, self.out("update"))
        self.assertNotIn("wiki", os.listdir(self.root))

    def test_a_submodule(self):
        """Its .git is a file, and git works in it as in any other."""
        self.below("app")
        app, top = os.path.join(self.root, "app"), os.path.join(self.top, "above")
        os.mkdir(top)
        self.git("init", "-q", "-b", "main", root=top)
        self.git("-c", "protocol.file.allow=always", "submodule", "--quiet", "add", app, "app", root=top)
        self.root = top
        self.assertTrue(os.path.isfile(os.path.join(top, "app", ".git")))
        self.assertIn("check: 0 errors", self.out("check"))

    def test_more_than_one_none_and_one_of_its_own(self):
        self.below("app", "server")
        self.assertIn("has a wiki: app/, server/: start in one of them", self.refused("open"))
        self.out("init")   # the workspace gets its own, and from then on that one is meant
        self.assertEqual(self.run_wiki("open")[1], "")
        self.assertNotIn("A lock for", self.out("open"))

    def test_a_fault_is_named_with_its_folder(self):
        self.below("app")
        self.write({"app/wiki/settings.json": '{"project_wiki": 1,'})
        self.assertIn("wiki.py: app/wiki/settings.json: no JSON", self.refused("open"))

    @unittest.skipUnless(hasattr(os, "symlink"), "no links here")
    def test_no_link_is_followed(self):
        self.below("app")
        app = os.path.join(self.top, "elsewhere")
        shutil.move(os.path.join(self.root, "app"), app)
        os.symlink(app, os.path.join(self.root, "app"))
        self.assertIn("no wiki in ", self.refused("open"))
        os.remove(os.path.join(self.root, "app"))
        os.mkdir(os.path.join(self.root, "app"))
        shutil.copytree(os.path.join(app, "wiki"), os.path.join(self.root, "app", "wiki"))
        os.symlink(os.path.join(app, ".git"), os.path.join(self.root, "app", ".git"))
        self.assertIn("no wiki in ", self.refused("open"))

    def test_without_root_nothing_else_is_looked_at(self):
        self.below("app")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(w.main(["open"], root=self.root), 1)
        self.assertIn("no wiki in ", err.getvalue())


class WriteTest(Project):
    def test_a_link_with_the_name_of_the_temporary_file(self):
        """A repository may bring one: what is written never goes to where it points, and a file of somebody else is not taken away."""
        self.start()
        victim = os.path.join(self.top, "victim.txt")
        with open(victim, "w", encoding="utf-8") as f:
            f.write("precious")
        try:
            os.symlink(victim, os.path.join(self.root, "x"))
        except OSError:
            self.skipTest("no links on this system")
        os.remove(os.path.join(self.root, "x"))
        names = set()
        for _ in range(2):   # the name cannot be guessed ...
            with mock.patch.object(w.os, "replace", side_effect=lambda part, path: names.add(part)):
                w.write_files(self.root, {"TODO.md": "x"})
        self.assertEqual(len(names), 2)
        self.assertFalse([name for name in names if ".%d." % os.getpid() in name])
        with mock.patch.object(w.os, "urandom", return_value=b"12345678"):   # ... and one that is there is not opened
            link = os.path.join(self.root, ".TODO.md.%s.tmp" % b"12345678".hex())
            os.symlink(victim, link)
            with self.assertRaisesRegex(w.Stop, "TODO.md cannot be written: "):
                w.write_files(self.root, {"TODO.md": "x"})
        self.assertTrue(os.path.islink(link))
        with open(victim, encoding="utf-8") as f:
            self.assertEqual(f.read(), "precious")

    def test_a_name_in_a_printed_command_is_one_word(self):
        self.start()
        self.with_remote()
        self.out("new", "Theirs", "--from", "a test")
        self.commit("Todo 1: page")
        self.git("push", "-q", "origin", "main")
        bad = "wiki/00xx/0001-b$(touch x).md"
        self.write({bad: self.read("wiki/00xx/0001-theirs.md")})
        self.commit("Another page")
        self.git("fetch", "-q")
        line = next(x for x in self.out("check", code=1).split("\n") if x.startswith("E2 "))
        self.assertIn("git mv '%s' 'wiki/00xx/0002-b$(touch x).md';" % bad, line)
        self.assertEqual(w.hand_change(w.Place(self.root, {}, "HEAD"), "wiki/a b;c.md", "x", "copy")[-1],
                         "wiki/a b;c.md: when it stands in its page: rm 'wiki/a b;c.md', then pin again")


class OwnerTest(Project):
    def test_the_owner_s_words_get_their_form(self):
        """What `check` asks for (E9) is what `new --asked` writes, however the words come."""
        self.start()
        head = "**Owner, 2030-03-04 10:20**\n"
        for n, (said, task) in enumerate((("The garden door needs\n\na lock.\n", "> The garden door needs\n>\n> a lock."),
                                          ("> a lock\n\n> For the shed.", "> a lock\n\n> For the shed."),
                                          ("> a lock\n\nFor the shed.", "> > a lock\n>\n> For the shed."),   # he quoted somebody
                                          ('> ein Schloss\n\nTranslation: "a lock\nfor the shed"', '> ein Schloss\n\nTranslation: "a lock\nfor the shed"'),
                                          ('ein Schloss\nTranslation: "a\nlock"\nbitte', '> ein Schloss\nTranslation: "a\nlock"\n> bitte'),
                                          (head + "a lock", "> a lock"), ("**Owner, 2030-03-04 23:00**\n\n> a lock", "> a lock"),
                                          ('ein Schloss\nTranslation: "a lock"', '> ein Schloss\nTranslation: "a lock"')), 1):
            path = self.out("new", "Lock %d" % n, "--asked", "2030-03-04 10:20", text=said).strip()
            self.assertEqual(self.read(path).split("## Task\n\n")[1], head + task + "\n")
        self.out("pin")
        self.commit("Wiki: pages")
        self.assertIn("check: 0 errors", self.out("check"))
        self.assertIn("no words of the owner on standard input", self.refused("new", "A bell", "--asked", "2030-03-04 10:20"))

    def test_a_title_with_a_sign_that_turns_the_text(self):
        self.start()
        self.assertIn("turns the direction", self.refused("new", "a \u202ekcol", "--from", "x"))
        self.assertIn("turns the direction", self.refused("doc", "a \u2067lock", "--kind", "guide"))


class UpdateTest(Project):
    def test_every_version_before_this_one_is_known(self):
        """At a release: without its sum `update` takes an untouched copy of that version for one that was changed by hand, and leaves it."""
        with open(os.path.join(os.path.dirname(TOOL), "CHANGELOG.md"), encoding="utf-8") as f:
            versions = re.findall(r"(?m)^## (\d+\.\d+\.\d+)", f.read())
        self.assertEqual(versions[0], w.VERSION)
        for version in versions[1:]:
            self.assertIn(version, w.RELEASED, "write into RELEASED what this prints: git show v%s:tool/wiki.py | sha256sum | cut -c1-12" % version)

    def test_nothing_to_do(self):
        self.start()
        self.assertEqual(self.out("update"), "nothing to do: this project has version %s\n" % w.VERSION)
        run = subprocess.run([sys.executable, "-B", os.path.join(self.root, "wiki", "wiki.py"), "update"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE)
        self.assertEqual((run.returncode, run.stdout), (1, b""))
        self.assertIn(b"the project's own copy", run.stderr)

    def older(self):
        """The project with the files of a version before this one, as that one wrote them."""
        old = self.read("wiki/wiki.py").replace('VERSION = "%s"' % w.VERSION, 'VERSION = "0.9.0"')
        text = "# How it was\n\n"
        self.write({"wiki/wiki.py": old, "wiki/HOWTO.md": text + "<!-- project-wiki 0.9.0 %s: old -->\n\n## Ours\n\nKnock first.\n" % w.sum_of(text)})
        return mock.patch.dict(w.RELEASED, {"0.9.0": w.sum_of(old)})

    def test_an_older_version_is_replaced_and_the_rules_of_the_project_stay(self):
        self.start()
        fresh = self.read("wiki/HOWTO.md")
        with self.older():
            self.assertEqual(self.out("update"), "version %s: written: wiki/wiki.py, wiki/HOWTO.md\n" % w.VERSION)
        self.assertEqual(self.read("wiki/HOWTO.md"), fresh + "\n## Ours\n\nKnock first.\n")
        self.assertEqual(self.read("wiki/wiki.py"), w.plain_ends(w.read_file(os.path.join(TOOL, "wiki.py"))))
        self.assertTrue(os.name == "nt" or os.access(os.path.join(self.root, "wiki", "wiki.py"), os.X_OK))

    def test_what_was_changed_by_hand_is_left_and_named(self):
        self.start()
        with self.older():
            self.write({"wiki/HOWTO.md": self.read("wiki/HOWTO.md").replace("How it was", "How we like it"),
                        "wiki/wiki.py": self.read("wiki/wiki.py") + "# mine\n"})
            before = self.files()
            out = self.out("update", code=1)
        self.assertEqual(self.files(), before)
        self.assertIn("wiki/wiki.py: not as version 0.9.0 was released", out)
        self.assertIn("wiki/HOWTO.md: changed by hand above its marker", out)

    def test_from_every_version_that_was_released(self):
        """Its own tool makes the wiki, as it lies in git under its tag; this one brings it along, and leaves a copy that somebody changed."""
        plugin = os.path.dirname(TOOL)
        for version in w.RELEASED:
            for name in ("wiki.py", "HOWTO.md"):
                run = subprocess.run(["git", "-C", plugin, "show", "v%s:tool/%s" % (version, name)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                if run.returncode:
                    self.skipTest("no tag v%s here: a download or a clone without tags" % version)
                self.write({"../%s/tool/%s" % (version, name): run.stdout.decode("utf-8")})
            self.root = os.path.join(self.top, "from-" + version)
            os.mkdir(self.root)
            self.git("init", "-q")
            run = subprocess.run([sys.executable, "-B", os.path.join(self.top, version, "tool", "wiki.py"), "--root", self.root, "init"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual(run.returncode, 0, run.stdout)
            old = self.read("wiki/wiki.py")
            self.write({"wiki/wiki.py": old + "# mine\n"})
            self.assertIn("wiki/wiki.py: not as version %s was released" % version, self.out("update", code=1))
            self.assertEqual(self.read("wiki/wiki.py"), old + "# mine\n")
            self.write({"wiki/wiki.py": old})
            self.assertEqual(self.out("update"), "version %s: written: wiki/wiki.py\n" % w.VERSION)
            self.assertIn("nothing to do", self.out("update"))
            self.assertEqual(self.read("wiki/wiki.py"), w.plain_ends(w.read_file(os.path.join(TOOL, "wiki.py"))))
            self.assertIn("<!-- project-wiki %s " % w.VERSION, self.read("wiki/HOWTO.md"))

    def test_never_to_an_older_version(self):
        self.start()
        self.write({"wiki/wiki.py": self.read("wiki/wiki.py").replace('VERSION = "%s"' % w.VERSION, 'VERSION = "99.0.0"')})
        before = self.files()
        self.assertIn("the project has version 99.0.0", self.refused("update"))
        self.assertEqual(self.files(), before)

    def test_what_lies_behind_a_link_is_left(self):
        """Neither what the link points at nor the link itself is touched; and `init` stops before its first file."""
        self.start()
        away = os.path.join(self.top, "away")
        os.mkdir(away)
        os.rename(os.path.join(self.root, "wiki", "HOWTO.md"), os.path.join(away, "HOWTO.md"))
        try:
            os.symlink(os.path.join(away, "HOWTO.md"), os.path.join(self.root, "wiki", "HOWTO.md"))
        except OSError:
            self.skipTest("no links on this system")
        self.assertIn("wiki/HOWTO.md: changed by hand", self.out("update", code=1))
        self.assertTrue(os.path.islink(os.path.join(self.root, "wiki", "HOWTO.md")))
        self.root = os.path.join(self.top, "second")
        os.mkdir(self.root)
        self.git("init", "-q")
        os.symlink(away, os.path.join(self.root, "docs"))
        self.assertIn("docs/INDEX.md lies behind a link: not written", self.refused("init"))
        self.assertEqual((os.listdir(away), sorted(os.listdir(self.root))), (["HOWTO.md"], [".git", "docs"]))

    def test_what_is_gone_comes_back(self):
        self.start()
        for name in ("wiki.py", "HOWTO.md"):
            os.remove(os.path.join(self.root, "wiki", name))
        self.out("update")
        self.assertEqual(self.git("status", "--short"), "")

    def test_with_the_line_ends_of_windows(self):
        """What a work tree there may hold is the same version."""
        self.start()
        for name in ("wiki/wiki.py", "wiki/HOWTO.md"):
            self.write({name: self.read(name).replace("\n", "\r\n")})
        self.assertIn("nothing to do", self.out("update"))


class DocumentTest(Project):
    def setUp(self):
        super().setUp()
        self.start()
        self.out("new", "A lock", "--from", "the plan")

    def test_a_new_document(self):
        path = self.out("doc", "Which lock works", "--kind", "research", "--todos", "1", "--source", "https://example.org/locks", "--source", "wiki/plan.md",
                        text=RESEARCH).strip()
        self.assertEqual(path, "wiki/docs/which-lock-works-research.md")
        self.assertRegex(self.read(path), r'^---\nkind: research\ntitle: "Which lock works"\ndate: \d{4}-\d\d-\d\d\ntodos: \[1\]\n'
                         r'sources: \["https://example.org/locks", "wiki/plan.md"\]\nstatus: current\n---\n\n# Which lock works\n\n## Question\n')
        self.assertIn("is there already", self.refused("doc", "Which lock works", "--kind", "research", text="x"))
        self.assertEqual(self.out("doc", "The garden guide", "--kind", "guide"), "wiki/docs/the-garden-guide.md\n")   # not its kind twice
        self.assertIn("no page 9", self.refused("doc", "x", "--kind", "guide", "--todos", "9"))
        self.refused("doc", "x", "--kind", "Two Words", code=2)

    def test_the_name_of_a_document(self):
        """An accent goes and its letter stays. A title without a letter of a to z has no name here, and the second such is not refused for that."""
        for title, name in (("Clés et façades", "cles-et-facades-guide"), ("\u039a\u03bb\u03b5\u03b9\u03b4\u03ac", "document-guide"),
                            ("\u9375", "document-2-guide"), ("\u6249", "document-3-guide")):
            self.assertEqual(self.out("doc", title, "--kind", "guide"), "wiki/docs/%s.md\n" % name)

    def test_links_to_names_with_blanks_and_brackets(self):
        self.write({"wiki/docs/my plan (2).md": "# Plan\n", "wiki/docs/100%.md": "# All\n", "wiki/00xx/0001-a-lock.md": self.read("wiki/00xx/0001-a-lock.md") +
                    "\n[a](<../docs/my plan (2).md>) [b](../docs/my%20plan%20(2).md) [c](/wiki/docs/my%20plan%20%282%29.md#plan) [d](//example.org/x) [e](/README)\n"})
        self.out("pin")
        self.assertIn("- [wiki/docs/my plan (2).md](my%20plan%20%282%29.md)\n", self.read("wiki/docs/INDEX.md"))
        self.assertIn("(100%25.md)", self.read("wiki/docs/INDEX.md"))
        self.commit("Todo 1: page: links")
        self.assertEqual([x.split(": ", 1)[1] for x in self.out("check", code=1).split("\n") if x.startswith("E8")],
                         ["the link /wiki/docs/my%20plan%20%282%29.md#plan has a # into wiki/, which Obsidian reads otherwise", "the link /README points at nothing"])
        self.assertEqual(w.unlinked("[a](<my plan (2).md>) and [b](x_(y).md)"), "a and b")
        self.assertEqual(w.link_to("wiki/docs/my plan.md", "wiki/plan.md", "x"), "[x](docs/my%20plan.md)")

    def test_the_check(self):
        good = '---\nkind: research\ntitle: "Locks"\ndate: 2030-03-04\ntodos: [1]\nsources: ["https://example.org"]\nstatus: current\n---\n\n' + RESEARCH
        path = "wiki/docs/locks.md"
        for old, new, why in (("", "", None), ("todos: [1]", "todos: [1, 7]", "todo 7 has no page"), ("todos: [1]", "todos: [1,2]", ":5: value of todos"),
                              ('"Locks"', "Locks", ":3: value of title"),
                              ("status: current", "status: replaced", "go together"), ("status: current", 'status: replaced\nreplaced_by: "wiki/docs/no.md"',
                                                                                       "does not exist"),
                              ("status: current", 'status: replaced\nreplaced_by: "wiki/plan.md"', None), ("status: current", "status: good",
                                                                                                           "value of status"),
                              ("date: 2030-03-04\n", "", "with no date"), ("date: 2030-03-04", "date: 2030-13-04",
                                                                           "value of date"), ('sources: ["https://example.org"]\n', "", "no sources"),
                              ("The brass one.\n", "", "nothing under ## Answer"), ("Which lock?", "```\n## Answer\n```", None), ("## Question", "## Asked",
                                                                                                                                  "nothing under ## Question"),
                              ("kind: research\n", "kind: research\ncolour: red\n", ":3: unknown key"),
                              ('kind: research\ntitle: "Locks"', 'title: "Locks"\nkind: research', "not in their order"),
                              ("kind: research", "kind: guide", None), ("kind: research\n", "", None)):
            with self.subTest(new or old):
                self.assertIn(old, good)
                self.commit("Docs: x", {path: good.replace(old, new, 1)})
                found = [x for x in self.out("check", code=1 if why else 0).split("\n") if x.startswith(("E", "W"))]
                self.assertEqual(len(found), 1 if why else 0, found)
                if why:
                    self.assertTrue(found[0].startswith("E22 " + path), found)
                    self.assertIn(why, found[0])

    def test_the_index_and_the_front_page_by_kind(self):
        head = '---\nkind: %s\ntitle: "%s"\n%s---\n\n# %s\n'
        self.write({"wiki/docs/b-design.md": "# B\n", "wiki/docs/a.md": "# A\n", "wiki/docs/c.md": head % ("report", "C", "date: 2030-03-03\n", "C"),
                    "wiki/docs/d.md": head % ("research", "D", "date: 2030-03-04\nstatus: outdated\n", "Another"), "wiki/docs/e-research.md": "No heading.\n"})
        self.out("pin")
        self.assertEqual(self.read("wiki/docs/INDEX.md").split("\n", 5)[5],
                         "## Research\n\n- [wiki/docs/d.md](d.md): D, 2030-03-04, outdated\n  - Another\n- [wiki/docs/e-research.md](e-research.md)\n\n"
                         "## Design\n\n- [wiki/docs/b-design.md](b-design.md)\n  - B\n\n## Report\n\n"
                         "- [wiki/docs/c.md](c.md): C, 2030-03-03, current\n\n## Other\n\n- [wiki/docs/a.md](a.md)\n  - A\n")
        self.assertIn("## Documents\n\n- research: 2 (1 outdated); the newest: D, 2030-03-04, wiki/docs/d.md\n"
                      "- design: 1\n- report: 1; the newest: C, 2030-03-03, wiki/docs/c.md\n- other: 1\n",
                      self.read("wiki/README.md"))


class ReadTest(Project):
    """find, tree, show and list over one small wiki."""

    def setUp(self):
        super().setUp()
        self.start()
        self.out("new", "A brass lock", "--asked", "2030-03-04 10:20", text="> a lock for the front door\n")
        self.out("new", "The garden", "--from", "the plan", text="Behind the front DOOR stands a\n  lock.")
        self.out("part", "1", "2", "--add", "the key")
        self.out("part", "1", "3", "--add", "the bolt")
        self.out("part", "1", "2", "--page", "--lane", "b")
        self.out("part", "1", "2", "--done")
        self.out("set", "1", "note", "the bolt is next", "waits_for", "owner,2")
        self.write({"wiki/00xx/0002-the-garden.md": self.read("wiki/00xx/0002-the-garden.md")
                    + "\n## Options\n\n- [ ] Which colour? (his-alone since 2030-03-04). Recommended: red.\n",
                    "wiki/owner.md": self.read("wiki/owner.md") + "\n- [ ] A holiday (sent since 2030-03-03).\n"})
        self.out("doc", "Locks", "--kind", "research", "--todos", "1", "--source", "https://example.org", text=RESEARCH)
        self.out("decide", "The lock is brass", "--at", "2030-03-04 11:00", "--todos", "1", text="Todo 2 may follow. A door.")
        self.out("log", "round", "closed", text="The lock works.")

    def test_find(self):
        lines = self.out("find", "door", "LOCK").split("\n")
        self.assertEqual([x.split("  ")[0] for x in lines[:-1]], ["todo 1", "todo 2", "decision 2030-03-04 11:00"])   # all the words, over broken lines too
        self.assertEqual(lines[0], "todo 1  A brass lock  wiki/00xx/0001-a-brass-lock.md:13: > a lock for the front door")
        first = self.out("find", "brass").split("\n")
        self.assertTrue(first[0].startswith("todo 1  ") and first[1].startswith("decision "), first)   # in the title before in the text
        self.assertEqual([x.split("  ")[0] for x in self.out("find", "brass", "--kind", "research").split("\n")[:-1]], ["research"])
        self.assertEqual(self.out("find", "brass", "--kind", "document"), self.out("find", "brass", "--kind", "research"))
        self.assertIn("todo 1/2  the key", self.out("find", "key", "--kind", "todo"))
        self.assertEqual(self.refused("find", "submarine"), "wiki.py: nothing holds submarine\n")

    def test_find_in_the_how_to(self):
        """Its examples are the same in every project; what the project wrote below the marker is its own."""
        self.assertIn("nothing holds hands and out", self.refused("find", "hands", "out"))
        self.write({"wiki/HOWTO.md": self.read("wiki/HOWTO.md") + "\n## Ours\n\nKnock on the submarine first.\n"})
        n = self.read("wiki/HOWTO.md").split("\n").index("Knock on the submarine first.") + 1
        self.assertEqual(self.out("find", "submarine"), "HOWTO  How a page is written  wiki/HOWTO.md:%d: Knock on the submarine first.\n" % n)

    def test_a_row_of_dashes_after_a_number(self):
        """Read in one way only, or a long row takes for ever."""
        self.write({"wiki/00xx/0002-the-garden.md": self.read("wiki/00xx/0002-the-garden.md") + "\nsee todo 1" + "  -" * 200 + " x\n"})
        run = subprocess.run([sys.executable, "-B", os.path.join(TOOL, "wiki.py"), "--root", self.root, "show", "1"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, timeout=30)
        self.assertEqual(run.returncode, 0)
        self.assertEqual(w.numbers_in(w.SAID.search("todos 1, 2 and - 4 / 6, 2030-03-04").group(1)), {1, 2, 4, 6} | {3})

    def test_since_a_day_before_the_first_commit(self):
        self.assertTrue(self.out("changed", "--since", "2001-01-01").startswith("from the first commit to the work tree"))
        self.assertIn("no commit before 2001-01-01 00:00", self.refused("changed", "--until", "2001-01-01"))

    def test_find_as_data(self):
        self.assertEqual(json.loads(self.out("find", "submarine", "--json")), {"format": 1, "hits": [], "more": 0})
        said = json.loads(self.out("find", "which", "lock", "--kind", "research", "--json"))
        self.assertEqual(said["hits"], [{"kind": "research", "label": "research", "title": "Locks", "path": "wiki/docs/locks-research.md", "line": 14,
                                         "text": "Which lock?"}])
        for hit in json.loads(self.out("find", "lock", "--json"))["hits"]:   # the line is the one it says
            if hit["text"] != hit["title"]:
                self.assertIn(hit["text"], self.read(hit["path"]).split("\n")[hit["line"] - 1])
        for n in range(45):
            self.out("new", "Padlock %d" % n, "--from", "a test")
        said = json.loads(self.out("find", "padlock", "--json"))
        self.assertEqual((len(said["hits"]), said["more"]), (40, 5))
        self.assertIn("\n5 more: ", self.out("find", "padlock"))

    def test_tree(self):
        out = self.out("tree")
        self.assertIn("  todos: 2 (todo 2)\n    0 to 99: 0 of 2 done\n  documents: 1\n    research: 1\n  decisions: 1 day\n    2030-03-04: 2\n  log: 1 day\n",
                      out)
        self.assertEqual(self.out("tree", "0"),
                         "0 to 99: 2 todos\n  1 [todo] A brass lock (parts=1/2 waits=owner,2)\n    1/2 [done] the key\n  2 [todo] The garden\n")
        self.assertRegex(self.out("tree", "research"), r"^research: 1\n  \d{4}-\d\d-\d\d Locks  wiki/docs/locks-research\.md\n$")
        self.assertIn("    11:00 The lock is brass\n", self.out("tree", "decisions"))
        self.assertEqual(self.out("tree", "7"), "700 to 799: 0 todos\n")
        self.assertIn("no branch attic: ", self.refused("tree", "attic"))

    def test_show(self):
        for name in ("wiki/docs/locks-research.md", "locks", "docs/locks", "LOCKS-RESEARCH.md"):
            self.assertEqual(self.out("show", name), self.read("wiki/docs/locks-research.md"))
        self.assertEqual(self.out("show", "decisions/2030-03-04"), self.read("wiki/decisions/2030-03-04.md"))
        self.assertIn("12 ## Question", self.out("show", "locks", "--head"))
        self.assertIn("no documents, days and short files have settings in", self.refused("show", "settings"))
        self.assertIn("no documents, days and short files have ../../etc", self.refused("show", "../../etc/hosts"))
        self.refused("show", "locks", "--refs", code=2)
        os.makedirs(os.path.join(self.root, "wiki/log"), exist_ok=True)
        self.write({"wiki/log/2030-03-04.md": "# Log of 2030-03-04\n"})
        out, err = self.run_wiki("show", "2030-03-04", code=1)
        self.assertEqual((out.count("\n"), err), (2, "wiki.py: 2 documents, days and short files have 2030-03-04 in their path\n"))

    def test_list(self):
        said = json.loads(self.out("list", "--json"))
        self.assertEqual([said[k] for k in ("format", "version", "tool", "folder", "open_list", "faults")], [1, w.VERSION, w.VERSION, "wiki", "TODO.md", []])
        self.assertEqual(said["counts"], {"todo": 2, "designed": 0, "in-progress": 0, "partly": 0, "done": 0, "dropped": 0})
        self.assertEqual(said["todos"], [
            {"number": 1, "path": "wiki/00xx/0001-a-brass-lock.md", "title": "A brass lock", "status": "todo", "lane": "", "note": "the bolt is next",
             "waits_for": ["owner", "2"], "parts": [1, 2]},
            {"number": 2, "path": "wiki/00xx/0002-the-garden.md", "title": "The garden", "status": "todo", "lane": "", "note": "", "waits_for": [],
             "parts": None}])
        self.assertEqual([(d["path"], d["kind"], d["title"], d["status"], d["todos"]) for d in said["documents"]],
                         [("wiki/docs/locks-research.md", "research", "Locks", "current", [1])])
        self.assertEqual([(d["at"], d["title"], d["todos"]) for d in said["decisions"]],
                         [("2030-03-04 11:00", "The lock is brass", [1]), ("2030-03-04 10:20", "A brass lock", [1])])
        self.assertEqual([(x["kind"], x["title"]) for x in said["log"]], [("round", "closed")])
        self.assertEqual([(o["kind"], o["number"], o["title"], o["text"], o["since"]) for o in said["owner"]], [
            ("his-alone", 2, "The garden", "Which colour?. Recommended: red.", "2030-03-04"), ("waits", 1, "A brass lock", "A brass lock", ""),
            ("sent", None, "", "A holiday.", "2030-03-03")])
        for x in said["decisions"] + said["log"] + said["owner"]:
            self.assertTrue(self.read(x["path"]).split("\n")[x["line"] - 1].strip(), x)
        self.write({"wiki/00xx/0003-broken.md": "no head\n"})
        self.assertEqual([f["path"] for f in json.loads(self.out("list", "--json"))["faults"]], ["wiki/00xx/0003-broken.md"])
        os.remove(os.path.join(self.root, "wiki", "wiki.py"))
        self.assertEqual(json.loads(self.out("list", "--json"))["tool"], "")
        self.refused("list", code=2)


class PushTest(Project):
    HOOK = '#!/bin/sh\n[ -f wiki/wiki.py ] || exit 0\nexec "%s" -B wiki/wiki.py pre-push\n' % sys.executable.replace("\\", "/")

    def setUp(self):
        super().setUp()
        self.start()
        self.with_remote()
        hook = os.path.join(self.root, ".git", "hooks", "pre-push")
        os.makedirs(os.path.dirname(hook), exist_ok=True)
        with open(hook, "w", encoding="utf-8", newline="\n") as f:
            f.write(self.HOOK)
        os.chmod(hook, 0o755)

    def push(self, what, code=0):
        run = subprocess.run(["git", "-C", self.root, "push", "origin", what], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        said = run.stdout.decode("utf-8")
        self.assertEqual(run.returncode, code, said)
        return said

    def test_the_first_push_and_those_after_it(self):
        self.out("new", "A lock", "--from", "the plan", text="See todo 9.")
        self.out("pin")
        self.commit("Todo 1: page")
        self.assertIn("E8 wiki/00xx/0001-a-lock.md:10: todo 9 has no page", self.push("HEAD:main", 1))   # a remote that has nothing yet
        self.write({"wiki/00xx/0001-a-lock.md": self.read("wiki/00xx/0001-a-lock.md").replace("todo 9", "the plan")})
        self.commit("Todo 1: page: mended")
        self.assertIn("check: 0 errors, 0 warnings", self.push("HEAD:main"))
        self.assertEqual(self.out("check"), "check: 0 errors, 0 warnings; brings nothing\n")
        self.commit("Todo 1: a bolt", {"door.txt": "a bolt\n"})
        self.assertIn("E19 wiki/00xx/0001-a-lock.md: no commit of this push changes the page of todo 1: ", self.push("HEAD:main", 1))
        self.push("HEAD:refs/heads/parked/a")   # no other branch is asked
        self.out("set", "1", "note", "the bolt is in")
        self.commit("Todo 1: page: the bolt")
        self.assertIn("this push brings another commit to main: git checkout --detach <it>, then git push origin HEAD:main", self.push("HEAD~1:main", 1))
        self.assertIn("check: 0 errors, 0 warnings; brings 2 commits, 1 page, 1 file of code\n", self.push("HEAD:main"))   # and not a word of a turn
        self.push("HEAD:main")

    def test_a_fault_in_the_settings_stops_only_a_push_to_the_branch(self):
        self.push("HEAD:main")
        good = json.loads(self.read("wiki/settings.json"))
        for said in (json.dumps(dict(good, colour="red")), '{"project_wiki": 1, "branch": "main", oops'):
            self.commit("A fault", {"wiki/settings.json": said})
            self.push("HEAD:refs/heads/side")
            self.push("HEAD:refs/tags/t%d" % len(said))
            self.assertRegex(self.push("HEAD:main", 1), r"wiki\.py: wiki/settings\.json: .* \(git push --no-verify goes around this check\)\n")

    def test_settings_that_do_not_say_the_branch(self):
        """Then every branch that may be it is stopped, and no other: a hook that is silent there would let everything through."""
        self.push("HEAD:main")
        good = json.loads(self.read("wiki/settings.json"))
        self.git("update-ref", "refs/remotes/origin/trunk", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")   # what the remote calls its own
        for said, why in ((None, "the settings of the wiki are gone"), ({"brnch": "main"}, "unknown key brnch"), ({"branch": ""}, "branch: '' is no name")):
            with self.subTest(why):
                if said:
                    self.commit("A fault", {"wiki/settings.json": json.dumps(dict({k: v for k, v in good.items() if k != "branch"}, **said))})
                else:
                    os.remove(os.path.join(self.root, "wiki", "settings.json"))
                    self.commit("A fault")
                for branch in ("main", "master", "trunk"):
                    self.assertIn(why, self.push("HEAD:refs/heads/" + branch, 1))
                self.push("HEAD:refs/heads/side")

    @unittest.skipIf(os.name == "nt", "a socket is no standard input on Windows")
    def test_what_git_says_does_not_come(self):
        """A hook that is started by another program may have a socket there. What comes on it is read; silence lets no push through."""
        ours, theirs = socket.socketpair()
        with ours, theirs, mock.patch.object(w.select, "select", lambda *_: ([], [], [])):
            with mock.patch.object(sys, "stdin", theirs.makefile(encoding="utf-8")), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(w.main(["pre-push"], self.root), 1)
        self.assertIn("nothing came on standard input, where git says what is pushed", err.getvalue())

    def test_the_branch_is_taken_away(self):
        self.push("HEAD:main")
        self.assertIn("pre-push: this push takes main away from origin, where it counts as finished; git push --no-verify goes around this check\n",
                      self.push(":main", 1))
        self.push("HEAD:refs/heads/side")
        self.push(":side")

    def test_a_first_push_to_an_empty_remote_with_a_branch_that_is_there(self):
        """The first push goes out as well; without the word of the hook the check cannot know, and says what is missing."""
        self.push("HEAD:refs/heads/other")
        self.assertIn("no commit that HEAD and origin/main have in common", self.refused("check"))
        self.assertIn("check: 0 errors", self.push("HEAD:main"))
        self.assertIn("brings nothing", self.out("check"))

    def test_a_rebase_that_has_stopped(self):
        self.push("HEAD:main")
        self.commit("Ours", {"a.txt": "ours\n"})
        self.git("checkout", "-q", "-b", "theirs", "HEAD~1")
        self.commit("Theirs", {"a.txt": "theirs\n"})
        subprocess.run(["git", "-C", self.root, "rebase", "main"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.assertIn("a rebase is not finished here", self.refused("check"))
        self.assertIn("a rebase is not finished here", self.refused("pre-push", text=""))

    def test_two_pages_of_one_number(self):
        self.push("HEAD:main")
        other = os.path.join(self.top, "other")
        w.git(self.top, "clone", "-q", "-b", "main", self.remote, other)
        mine, self.root = self.root, other
        self.out("new", "Theirs", "--from", "a test")
        self.commit("Todo 1: page")
        self.git("push", "-q", "origin", "main")
        self.root = mine
        self.git("remote", "set-url", "origin", os.path.join(self.top, "gone"))
        self.assertIn("not fetched", self.run_wiki("new", "Ours", "--from", "a test")[1])
        self.git("remote", "set-url", "origin", self.remote)
        self.commit("Todo 1: page")
        self.git("fetch", "-q")
        self.git("rebase", "-q", "origin/main")
        found = [x for x in self.out("check", code=1).split("\n") if x.startswith("E")]
        self.assertEqual(len(found), 1, found)
        self.assertIn("git mv wiki/00xx/0001-ours.md wiki/00xx/0002-ours.md", found[0])
        self.git("mv", "wiki/00xx/0001-ours.md", "wiki/00xx/0002-ours.md")
        self.write({"wiki/00xx/0002-ours.md": self.read("wiki/00xx/0002-ours.md").replace("id: 1", "id: 2")})
        self.git("add", "-A")
        command = re.search(r"which made the page: (python3 wiki/wiki\.py subject 1 2)$", found[0]).group(1).split()[1:]   # with the copy that lies here
        self.assertEqual(subprocess.run([sys.executable, "-B"] + command, cwd=self.root, stdout=subprocess.PIPE).stdout, b"Todo 2: page\n")
        self.assertEqual(self.git("log", "-1", "--format=%s"), "Todo 2: page\n")
        self.out("pin")
        self.commit("Wiki: pinned")
        self.push("HEAD:main")
        run = subprocess.run([sys.executable, "-B", "wiki/wiki.py", "subject", "2", "3"], cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual((run.returncode, run.stderr), (1, b"wiki.py: the last commit is on origin/main already: what others have is not written again\n"))

    def test_a_clone_of_another_branch_alone(self):
        """git keeps nothing of `main` there by itself: `new` still knows its numbers, and the check says how to get it."""
        self.out("new", "A lock", "--from", "the plan")
        self.commit("Todo 1: page")
        self.push("HEAD:refs/heads/side")
        self.out("new", "A bell", "--from", "the plan")
        self.commit("Todo 2: page")
        self.git("push", "-q", "--no-verify", "origin", "HEAD:main")
        self.root = os.path.join(self.top, "clone")
        w.git(self.top, "clone", "-q", "--single-branch", "-b", "side", self.remote, self.root)
        way = re.search(r"\(is it here\? (git fetch origin refs/heads/main:refs/remotes/origin/main)\)", self.refused("check")).group(1)
        self.git(*way.split()[1:])
        self.assertIn("check: 0 errors", self.out("check"))
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        self.assertEqual(self.run_wiki("new", "A key", "--from", "the plan"), ("wiki/00xx/0003-a-key.md\n", ""))

    def test_the_ssh_that_is_set_is_the_one_that_asks(self):
        """With its key and its port. A program of that name that does not know the option is left as it is."""
        real = subprocess.run
        for said, configured, want in ((None, None, "ssh -o BatchMode=yes"), (None, "ssh -i key", "ssh -i key -o BatchMode=yes"),
                                       ({"GIT_SSH_COMMAND": "ssh -p 7"}, "ssh -i key", "ssh -p 7 -o BatchMode=yes"), ({"GIT_SSH": "my-ssh"}, None, None),
                                       (None, "C:/putty/plink.exe", None)):
            seen = []

            def run(words, **more):
                if "fetch" not in words:
                    return real(words, **more)
                seen.append(more["env"].get("GIT_SSH_COMMAND"))
                return mock.Mock(returncode=0)
            with self.subTest(want=want), mock.patch.dict(os.environ, said or {}), mock.patch.object(w.subprocess, "run", run):
                self.git("config", "core.sshCommand", configured or "")
                w.fetch_branch(self.root)
                self.assertEqual(seen, [want])


class CheckTest(Project):
    def test_the_start_stays_the_start(self):
        """A squashed branch or a copy keeps it; what was taken away and put back is still found."""
        self.start()
        self.out("new", "A lock", "--from", "the plan")
        self.out("pin")
        self.commit("Todo 1: page")
        start = w.start_commit(w.place_of(self.root))[0]
        self.assertEqual(start, self.git("rev-parse", "HEAD~1").strip())
        text = self.read("wiki/start.json")
        os.remove(os.path.join(self.root, "wiki/start.json"))
        self.commit("Gone")
        self.assertIn("E15 wiki/start.json: it is gone", self.out("check", code=1))
        self.commit("Back", {"wiki/start.json": text})
        self.assertEqual(w.start_commit(w.place_of(self.root))[0], start)
        self.assertIn("E15 wiki/start.json: commit ", self.out("check", code=1))
        self.git("checkout", "-q", "--orphan", "squashed")
        self.commit("All in one")
        self.assertEqual(w.start_commit(w.place_of(self.root))[0], self.git("rev-parse", "HEAD").strip())
        self.assertEqual(self.out("check").count("\n"), 1)

    def errors(self):
        return [x for x in self.run_wiki("check", code=1)[0].split("\n") if x.startswith("E")]

    def test_numbers_in_the_plan(self):
        """Without `bare_numbers` only the word makes one a todo: a plan is full of other numbers."""
        self.start()
        self.commit("Wiki: the plan", {"wiki/plan.md": "# The plan\n\nRoom 101, 250 screws, 1200 in all, before 2031.\n"})
        self.assertIn("check: 0 errors", self.out("check"))
        self.commit("Wiki: the plan", {"wiki/plan.md": "# The plan\n\nRoom 101, then todo 102.\n"})
        self.assertEqual(self.errors(), ["E17 wiki/plan.md:3: 102 has no page"])
        said = json.loads(self.read("wiki/settings.json"))
        self.commit("Wiki: settings", {"wiki/settings.json": json.dumps(dict(said, bare_numbers=True))})
        self.assertEqual(self.errors(), ["E17 wiki/plan.md:3: 101 has no page", "E17 wiki/plan.md:3: 102 has no page"])

    def test_a_file_with_a_number_that_is_no_page(self):
        self.start()
        self.commit("Wiki: files", {"wiki/00xx/0001-door.png": "PNG", "wiki/photos/2030-03-door.jpg": "JPG", "wiki/notes/2030-plan.md": "# A plan\n"})
        self.assertIn("check: 0 errors", self.out("check"))
        self.commit("Wiki: files", {"wiki/0002-a-lock.md": '---\nstatus: todo\nid: 2\ntitle: "A lock"\n---\n', "wiki/00xx/0003-a-bell": "x\n"})
        self.assertEqual([x.split(":")[0] for x in self.errors()], ["E1 wiki/0002-a-lock.md", "E1 wiki/00xx/0003-a-bell"])

    def test_done_without_limits(self):
        self.start()
        self.out("new", "A lock", "--from", "the plan")
        self.assertIn('wiki.py: 1 has no ## Limits yet: what is not done or not tested, or "None known."', self.run_wiki("set", "1", "status", "done")[1])
        self.out("pin")
        self.commit("Todo 1: page")
        self.assertEqual(self.errors(), ['E11 wiki/00xx/0001-a-lock.md:2: done, and it has no ## Limits ("None known." is an answer)'])

    def test_a_made_file_that_git_ignores(self):
        self.start()
        self.git("rm", "-q", "--cached", "TODO.md")
        self.commit("Wiki: ignored", {".gitignore": "TODO.md\n"})
        found, = self.errors()
        self.assertEqual(found, "E14 TODO.md: it is gone (wiki/wiki.py pin); it lies here, and .gitignore:1: TODO.md ignores it: take that line out, or git add -f TODO.md")
        self.git(*found.rsplit("git ", 1)[1].split())
        self.git("commit", "-q", "-m", "Wiki: back")
        self.assertIn("check: 0 errors", self.out("check"))

    def test_a_fence_of_a_day_that_nobody_closed(self):
        self.start()
        self.out("decide", "Brass", "--at", "2030-03-04 10:00", "--todos", "none")
        day = "wiki/decisions/2030-03-04.md"
        self.commit("Wiki: a day", {day: self.read(day) + "\n```\nof brass\n"})
        self.assertEqual(self.errors(), ["E15 %s:7: a fence that is never closed: nobody reads an entry behind it" % day])
        before = self.files()
        self.assertIn("%s:7: a fence that is never closed" % day, self.refused("decide", "Steel", "--at", "2030-03-04 11:00", "--todos", "none"))
        self.assertEqual(self.files(), before)

    def test_a_sum_of_64_digits_is_no_commit_here(self):
        self.start()
        self.out("new", "A lock", "--from", "the plan", text="`%s` is the file, `3f2a9bc1` a commit." % ("3f2a9bc1" * 8))
        self.out("pin")
        self.commit("Todo 1: page")
        self.assertEqual([x[:49] for x in self.errors()], ["E5 wiki/00xx/0001-a-lock.md:10: `3f2a9bc1` is a c"])

    def test_a_repository_whose_hashes_have_64_digits(self):
        try:
            self.git("init", "-q", "-b", "main", "--object-format=sha256")
        except AssertionError:
            self.skipTest("this git has no such repositories")
        self.commit("The project", {"door.txt": "a door\n"})
        self.out("init")
        self.commit("Wiki: set up")
        there = self.git("rev-parse", "HEAD~1").strip()
        self.out("new", "A lock", "--from", "the plan", text="`%s` made the door, `%s` nothing." % (there, there[::-1]))
        self.out("part", "1", "2", "--add", "the bolt")
        self.assertIn("commits: `%s`" % there, self.out("part", "1", "2", "--done", "--commits", there))
        self.out("set", "1", "status", "partly")
        self.out("pin")
        self.commit("Todo 1 part 2: page")
        self.assertEqual([x.split("` ")[0] for x in self.errors()], ["E5 wiki/00xx/0001-a-lock.md:10: `" + there[::-1]])

    def test_the_settings_of_a_machine_change_nothing(self):
        self.start()
        self.out("new", "A lock", "--from", "the plan")
        self.out("pin")
        self.commit("Todo 1: page")
        want = self.out("check"), self.out("show", "1"), self.out("changed", "--since", "HEAD~1")
        for key, value in (("log.showSignature", "true"), ("log.follow", "true"), ("color.ui", "always"), ("log.date", "relative"),
                           ("diff.renames", "copies"), ("diff.noprefix", "true"),
                           ("log.diffMerges", "combined"), ("log.decorate", "full"), ("status.short", "true"), ("diff.mnemonicPrefix",
                                                                                                                "true"), ("core.quotePath", "true")):
            self.git("config", key, value)
        self.assertEqual((self.out("check"), self.out("show", "1"), self.out("changed", "--since", "HEAD~1")), want)


class WindowsTest(Project):
    """What can be tried here of how it is there."""

    def test_a_work_tree_with_its_line_ends(self):
        self.start()
        self.out("new", "A lock", "--from", "the plan", text="The task.")
        self.out("pin")
        want = self.files()
        for path, content in want.items():
            self.write({path: content.decode("utf-8").replace("\n", "\r\n")})
        with mock.patch.object(w.os, "linesep", "\r\n"):
            self.assertEqual(self.out("open"), "1. [TODO] A lock\n")
            self.assertIn("nothing to write", self.out("pin"))
            self.out("set", "1", "note", "x")
            self.assertNotIn("\r", self.read("wiki/00xx/0001-a-lock.md"))

    def test_a_folder_that_git_checked_out_with_its_line_ends_read_on_another_system(self):
        self.start()
        self.with_remote()
        self.out("new", "A lock", "--from", "the plan", text="The task.")
        self.out("doc", "Locks", "--kind", "guide", text="Three.")
        self.out("pin")
        self.commit("Todo 1: page")
        self.git("push", "-q", "origin", "main")
        self.git("symbolic-ref", "HEAD", "refs/heads/main", root=self.remote)
        self.root = os.path.join(self.top, "clone")
        w.git(self.top, "-c", "core.autocrlf=true", "clone", "-q", "-c", "core.autocrlf=true", self.remote, self.root)
        self.assertIn("\r\n", self.read("wiki/00xx/0001-a-lock.md"))
        self.assertEqual(self.out("open"), "1. [TODO] A lock\n")
        self.assertIn("nothing to write", self.out("pin"))
        self.assertIn("guide: 1", self.out("tree"))
        self.out("set", "1", "note", "x")
        self.out("pin")
        self.commit("Todo 1: page: a note")
        self.assertIn("check: 0 errors, 0 warnings", self.out("check"))

    def test_paths_with_its_separator(self):
        self.start()
        self.out("new", "A lock", "--from", "the plan")
        with mock.patch.object(w.os, "sep", "\\"):
            self.assertEqual(w.the_one({"wiki/docs/a.md": ""}, ["wiki/docs/a.md"], "docs\\a.md", "documents"), "wiki/docs/a.md")
        self.assertEqual(w.relative(self.root, self.top), "project")

    def test_the_program_writes_plain_line_ends_and_utf_8(self):
        self.start()
        env = dict(os.environ, PYTHONIOENCODING="cp1252")
        call = [sys.executable, "-B", os.path.join(self.root, "wiki", "wiki.py")]
        run = subprocess.run(call + ["new", "\u039a\u03bb\u03b5\u03b9\u03b4\u03af", "--from", "x"], input="\u00fc\r\n".encode("utf-8"), stdout=subprocess.PIPE,
                             env=env)
        self.assertEqual((run.returncode, run.stdout), (0, b"wiki/00xx/0001-todo.md\n"))
        run = subprocess.run(call + ["show", "1"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, env=env)
        self.assertIn('title: "\u039a\u03bb\u03b5\u03b9\u03b4\u03af"', run.stdout.decode("utf-8"))
        self.assertIn("\n\u00fc\n", run.stdout.decode("utf-8"))
        self.assertNotIn(b"\r", run.stdout)
        run = subprocess.run(call + ["docs", "\u03bb"], stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
        self.assertIn("\u03bb", run.stderr.decode("utf-8"))
        self.assertTrue(run.stderr.endswith(b"\n") and b"\r" not in run.stderr, run.stderr)

    @unittest.skipUnless(os.name == "nt", "elsewhere the shell of an agent gives a socket, which another test asks")
    def test_a_pipe_that_stays_open(self):
        """As the shell of an agent gives it: nothing comes on it, and it does not end. Text that is late is waited for."""
        self.start()
        call = [sys.executable, "-B", os.path.join(self.root, "wiki", "wiki.py")]
        with subprocess.Popen(call + ["new", "A lock", "--from", "the plan"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as run:
            self.assertEqual(run.stdout.read(), b"wiki/00xx/0001-a-lock.md\n")   # it ends although nobody has closed its input
            self.assertIn(b"no text came on standard input", run.stderr.read())
        with subprocess.Popen(call + ["new", "A bell", "--from", "the plan"], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as run:
            time.sleep(2)
            run.communicate(b"It is late.\n")
        self.assertIn("It is late.", self.read("wiki/00xx/0002-a-bell.md"))

    def test_without_a_lock_on_files(self):
        self.start()
        with mock.patch.object(w, "fcntl", None):
            self.out("new", "A lock", "--from", "the plan")
        self.assertEqual(self.out("path", "1"), "wiki/00xx/0001-a-lock.md\n")

    @unittest.skipUnless(w.fcntl, "it has its own lock, which another test asks")
    def test_one_writer_at_a_time_with_its_lock(self):
        """Its `msvcrt` is made here from the lock of this system: it takes a file, not a folder, and refuses with another error."""
        self.start()
        self.out("new", "A lock", "--from", "the plan")
        self.commit("Todo 1: page")
        program = """if True:
            import fcntl, subprocess, sys, types
            def locking(file, how, count):
                try:
                    fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise PermissionError(13, "Permission denied") from None
            sys.modules.update(fcntl=None, msvcrt=types.SimpleNamespace(LK_NBLCK=2, locking=locking))
            sys.path.insert(0, sys.argv[1])
            import wiki
            sys.exit(wiki.main(sys.argv[2:]))"""
        calls = [subprocess.Popen([sys.executable, "-B", "-c", program, TOOL, "--root", self.root, "part", "1", str(n), "--add", "part %d" % n],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL) for n in range(1, 13)]
        self.assertEqual([c.wait() for c in calls], [0] * 12)
        self.assertEqual(self.read("wiki/00xx/0001-a-lock.md").count("\n- [ ] part "), 12)
        self.assertEqual(self.git("status", "--short"), " M wiki/00xx/0001-a-lock.md\n")   # the file of the lock lies in git's own folder

    def test_git_is_not_there(self):
        """This system names the program that it did not find, and that one does not."""
        for error in (FileNotFoundError(2, "No such file or directory", "git"), FileNotFoundError(2, "The system cannot find the file specified")):
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(w.tell_stop(error), 1)
            self.assertEqual(err.getvalue(), "wiki.py: git is not here: install it, or put it on the PATH\n")


@unittest.skipUnless(pty, "no terminal to try on this system")
class ScreenTest(Project):
    def shown(self, *args):
        """What a command writes to a terminal."""
        ours, theirs = pty.openpty()
        run = subprocess.Popen([sys.executable, "-B", os.path.join(TOOL, "wiki.py"), "--root", self.root] + list(args),
                               stdin=subprocess.DEVNULL, stdout=theirs, stderr=theirs)
        os.close(theirs)
        out = b""
        while True:
            try:
                got = os.read(ours, 65536)
            except OSError:   # Linux says so when the other end is closed
                break
            if not got:
                break
            out += got
        run.wait()
        os.close(ours)
        return out.decode("utf-8", "surrogateescape")

    def test_text_of_the_project_moves_nothing_on_the_screen(self):
        self.start()
        text = "# Doc \x1b]0;title\x07\x1b[31mred \u009b2J \u202eback, \u03b1\u0301 \U0001f511\tend\n"
        self.write({"wiki/docs/x.md": text})
        for args in (("show", "docs/x"), ("find", "red"), ("tree", "documents"), ("show", "\x1b[31m")):
            said = self.shown(*args)
            self.assertNotRegex(said, "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202e]", args)
        self.assertIn("# Doc ?]0;title??[31mred ?2J ?back, \u03b1\u0301 \U0001f511\tend", self.shown("show", "docs/x").replace("        ", "\t"))
        self.assertEqual(self.out("show", "docs/x"), text)   # in a pipe every byte stays


class ToolTest(unittest.TestCase):
    def test_its_version(self):
        run = subprocess.run([sys.executable, "-B", os.path.join(TOOL, "wiki.py"), "--version"], stdout=subprocess.PIPE)
        self.assertEqual(run.stdout.decode("utf-8").strip(), "project-wiki " + w.VERSION)

    def of_the_plugin(self, *path):
        return w.read_file(os.path.join(os.path.dirname(TOOL), *path))

    def test_what_each_agent_reads_says_the_same(self):
        """Claude Code, and the open format that Codex and others read; the two marketplace files name the same plugin at the top of the repository."""
        claude, open_format = json.loads(self.of_the_plugin(".claude-plugin", "plugin.json")), json.loads(self.of_the_plugin("plugin.json"))
        self.assertEqual(claude["version"], w.VERSION)
        self.assertEqual(open_format.pop("$schema"), "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json")
        self.assertEqual(open_format, {k: v for k, v in claude.items() if k != "displayName"})
        for path in ((".claude-plugin", "marketplace.json"), (".agents", "plugins", "marketplace.json")):
            market = json.loads(self.of_the_plugin(*path))
            self.assertEqual((market["name"], [p["name"] for p in market["plugins"]]), (claude["name"], [claude["name"]]))
            source = market["plugins"][0]["source"]
            self.assertEqual(source if isinstance(source, str) else source["path"], "./")

    def test_the_skills_serve_every_agent(self):
        """The variable that only Claude Code fills in stands once, beside where the tool lies without it; what one agent is told not to start, the other is too."""
        skills = os.path.join(os.path.dirname(TOOL), "skills")
        for name in sorted(os.listdir(skills)):
            text = self.of_the_plugin("skills", name, "SKILL.md")
            self.assertEqual(text.count("${CLAUDE_PLUGIN_ROOT}"), 1, name)
            self.assertIn("**TOOL** stands for this file: `${CLAUDE_PLUGIN_ROOT}/tool/wiki.py`", text)
            self.assertIn("For `/x/skills/%s/SKILL.md` that is\n`/x/tool/wiki.py`" % name, text)
            path = os.path.join(skills, name, "agents", "openai.yaml")
            is_told = os.path.isfile(path) and "\npolicy:\n  allow_implicit_invocation: false\n" in w.read_file(path)
            self.assertEqual("\ndisable-model-invocation: true\n" in text, is_told, name)

    def test_the_lines_for_agents_are_the_same_in_both_places(self):
        with open(os.path.join(TOOL, "..", "README.md"), encoding="utf-8") as f, open(os.path.join(TOOL, "..", "skills", "init", "SKILL.md"), encoding="utf-8") as g:
            lines = [re.search(r"(?ms)^( *)```\n\1(## The wiki\n.*?)^\1```$", text) for text in (f.read(), g.read())]
        self.assertEqual(*(m.group(2).replace("\n" + m.group(1), "\n") for m in lines))

    def test_the_how_to_has_only_the_names_that_are_filled_in(self):
        text = w.read_file(os.path.join(TOOL, "HOWTO.md"))
        self.assertEqual(set(re.findall(r"\{(\w+)\}", text)) - {"tool", "folder", "docs", "remote", "branch", "open_list"}, set())
        self.assertTrue(text.endswith("\n") and "\r" not in text)


if __name__ == "__main__":
    unittest.main()
