#!/usr/bin/env python3
"""The tests of tool/wiki.py: python3 tests/test_wiki.py [Class[.test]].

Pure functions, and small git repositories in a temporary folder with their own name, mail and dates and without the settings of the machine.
No test asserts a time."""
import contextlib
import datetime
import hashlib
import io
import itertools
import json
import pathlib
import os
import random
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tool"))
import wiki as r  # noqa: E402

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tool", "wiki.py")
HOWTO = os.path.join(os.path.dirname(SCRIPT), "HOWTO.md")   # the real one: tests carry out what it says
SETTINGS_TEXT = """{
  "project_wiki": 1,
  "name": "app",
  "remote": "origin",
  "branch": "main",
  "docs": "docs",
  "open_list": "todo",
  "open_list_line": "# open work, most urgent first",
  "front_page": "STATUS.md",
  "no_code": ["CHANGELOG.md", "NOTES.md"],
  "utc_offset": "+02:00",
  "channel": "Chat",
  "translate": "Greek",
  "beside": [
    {"name": "lib", "path": "../lib", "env": "LIB_DIR", "todos": true},
    {"name": "site", "path": "", "env": "SITE_DIR", "todos": false}
  ],
  "turn": true,
  "bare_numbers": true,
  "tool": "scripts/wiki.py",
  "start": "wiki/begin/start.json"
}
"""
SETTINGS = {"wiki/settings.json": SETTINGS_TEXT}   # what the settings of a project say, for every project of a test
r.use(r.Settings("wiki", json.loads(SETTINGS_TEXT)))   # for the tests that ask one function
GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Tester", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "Tester", "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_AUTHOR_DATE": "2030-03-04T09:00:00+02:00",
           "GIT_COMMITTER_DATE": "2030-03-04T09:00:00+02:00", "GIT_EDITOR": "true"}


def can_symlink():
    with tempfile.TemporaryDirectory(prefix="project-wiki-") as top:
        try:
            os.symlink("nowhere", os.path.join(top, "link"))
        except (OSError, NotImplementedError):
            return False
    return True


needs_symlink = unittest.skipUnless(can_symlink(), "no symbolic links here (Windows without the right)")
needs_sh = unittest.skipUnless(shutil.which("sh"), "no POSIX shell here: the commands that the checks print are run through one")
not_on_windows = lambda why: unittest.skipIf(os.name == "nt", why)


def howto_text():
    """The how-to that `init` would put into a project with these settings."""
    with open(HOWTO, encoding="utf-8") as f:   # a checkout on Windows may have changed the line ends; the text is read as one
        text = f.read()
    s = r.S
    for key, value in (("folder", s.folder), ("docs", s.docs), ("open_list", s.open_list), ("tool", s.tool), ("remote", s.remote), ("branch", s.branch)):
        text = text.replace("{%s}" % key, value)
    return text


def page_text(number, title="A thing", blocks=None, **head):
    """A page of a test: `status` is todo unless it is given."""
    return r.write_head(dict({"status": "todo", "id": number, "title": title}, **head)) + r.write_blocks(blocks or {"Task": ["The task."]})


class Folder(unittest.TestCase):
    """A test with an app of its own in a temporary folder, `self.app`, and what stands in it before anything else: its settings."""
    FIRST = SETTINGS

    def setUp(self):
        holder = tempfile.TemporaryDirectory(prefix="project-wiki-")
        self.addCleanup(holder.cleanup)
        self.top = holder.name
        self.app = os.path.join(self.top, "app")
        os.mkdir(self.app)
        clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k not in ("LIB_DIR", "SITE_DIR")}
        patch = mock.patch.dict(os.environ, dict(clean, **GIT_ENV), clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.write(self.FIRST)

    def write(self, files, root=None):
        r.write_files(root or self.app, files)

    def read(self, path, root=None):
        with open(os.path.join(root or self.app, path), encoding="utf-8", newline="") as f:
            return f.read()

    def git(self, *args, root=None):
        return r.git(root or self.app, *args)

    @contextlib.contextmanager
    def killed_after(self, files):
        """A command in here ends, as if it was killed, when it has written so many files."""
        real, done = os.replace, []

        def replace(*args):
            if len(done) == files:
                raise KeyboardInterrupt
            done.append(args)
            real(*args)
        with mock.patch.object(r.os, "replace", replace), self.assertRaises(KeyboardInterrupt):
            yield

    def commit(self, subject, files=None, root=None):
        """Writes `files`, commits everything, gives the hash."""
        self.write(files or {}, root)
        self.git("add", "-A", root=root)
        self.git("commit", "-q", "--allow-empty", "-m", subject, root=root)
        return self.git("rev-parse", "HEAD", root=root).strip()

    def start(self, files, subject="Start"):
        """`self.app` as a clone of a bare repository beside it, `files` on main of both."""
        self.origin = os.path.join(self.top, "origin.git")
        r.git(self.top, "init", "-q", "--bare", "-b", "main", self.origin)
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", self.origin)
        self.commit(subject, files)
        self.git("push", "-q", "-u", "origin", "main")

    def run_wiki(self, *args, text="", code=0):
        """One command on `self.app` -> (what it printed, what it said on standard error)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(text)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                got = r.main(list(args), self.app)
            except SystemExit as e:
                got = e.code
        self.assertEqual(got, code, "%s: %s%s" % (args, out.getvalue(), err.getvalue()))
        return out.getvalue(), err.getvalue()


class HeadTest(unittest.TestCase):
    FULL = {"status": "in-progress", "lane": "a", "id": 118, "note": "part 1: \"on\" main; it's next \\ \u03ad\u03c4\u03bf\u03b9\u03bc\u03bf", "title": "The wall: behind the shed",
            "waits_for": ["owner", "147", "147/b"], "asked": "2030-03-04 06:10", "binds": ["docs/gardens-design.md 7.5", "docs/x.md, [a]"],
            "parked": "branch lane-c: 5b0e7d21", "owed": "a drawing", "part": "3b", "layout": "migrated"}

    def test_every_kind_of_value_there_and_back(self):
        text = r.write_head(self.FULL)
        head, body = r.read_head(text + "\n## Task\n\nx\n")
        self.assertEqual(head, self.FULL)
        self.assertEqual(body, "\n## Task\n\nx\n")
        self.assertEqual([line.split(":")[0] for line in text.split("\n")[1:-2]], [k for k in r.KEYS if k in self.FULL])
        self.assertIn("\u03ad\u03c4\u03bf\u03b9\u03bc\u03bf", text)   # Greek stands as it is
        self.assertIn('waits_for: [owner, 147, 147/b]\n', text)
        self.assertEqual(r.read_head(r.write_head({"id": 1, "title": "t", "reading": 2}))[0]["reading"], 2)

    def refused(self, text, why, line):
        with self.assertRaises(r.Stop, msg=text) as e:
            r.read_head(text)
        self.assertIn(why, str(e.exception))
        self.assertEqual(e.exception.line, line, text)

    def test_what_is_refused_with_its_line(self):
        good = '---\nstatus: todo\nid: 5\ntitle: "t"\n---\n'
        r.read_head(good)
        for old, new, why, line in (
                ("id: 5\n", "id: 5\nid: 5\n", "twice", 4),
                ("id: 5\n", "id: 5\ncolour: red\n", "unknown key", 4),
                ("status: todo\nid: 5\n", "id: 5\nstatus: todo\n", "order", 1),
                ('"t"', "'t'", "written form", 4),
                ('"t"', "t", "written form", 4),
                ("id: 5", "id: 5 # five", "written form", 3),
                ("status: todo", "# a comment\nstatus: todo", "unknown key", 2),
                ("id: 5", "id:  5", "written form", 3),
                ("id: 5", "id: 5 ", "written form", 3),
                ("id: 5", "id: 05", "written form", 3),
                ("id: 5", "id: 0", "no number", 3),
                ('"t"', '"a | b"', "a pipe", 4),
                ('"t"', '"a\\nb"', "line break", 4),
                ('"t"', '"a\\u2028b"', "line break", 4),
                ('"t"', '"\\u03bb"', "written form", 4),
                ('"t"', '""', "1 to 400", 4),
                ('"t"', '"%s"' % ("x" * 401), "1 to 400", 4),
                ('"t"', "7", "1 to 400", 4),
                ("todo", "waiting", "none of todo", 2),
                ("id: 5\n", 'id: 5\nnote: "a [b]"\n', "square bracket", 4),
                ('"t"\n', '"t"\nwaits_for: []\n', "no word", 5),
                ('"t"\n', '"t"\nwaits_for: [a,b]\n', "no word", 5),
                ('"t"\n', '"t"\nbinds: "docs/x.md"\n', "no list", 5),
                ('"t"\n', '"t"\nbinds: ["a","b"]\n', "written form", 5),
                ('"t"\n', '"t"\npart: 2/3\n', "no key of a part", 5)):
            self.assertIn(old, good)
            self.refused(good.replace(old, new, 1), why, line)
        for text in ("", "words\n", "---\n---\n", "---\nid: 5\n"):
            with self.assertRaises(r.Stop):
                r.read_head(text)

    def test_the_file_and_its_name(self):
        path, text = "wiki/01xx/0118-a-thing.md", page_text(118)
        self.assertEqual(r.read_page(path, text).label, "118")
        for bad, why in ((text.replace("\nThe task", "\r\nThe task"), "carriage return"), ("\ufeff" + text, "byte order mark"),
                         (text.replace("task", "t\udcff"), "no UTF-8"), (text.replace("status: todo\n", ""), "no status"),
                         (text.replace("id: 118", "id: 119"), "does not fit"), (text.replace("---\n\n", "part: 1\n---\n\n"), "does not fit")):
            with self.assertRaisesRegex(r.Stop, why):
                r.read_page(path, bad)
        for other in ("wiki/02xx/0118-a.md", "wiki/01xx/00352-a.md", "wiki/01xx/0118-p1-a.md", "wiki/01xx/0118-r1-a.md", "wiki/01xx/notes.md"):
            with self.assertRaises(r.Stop, msg=other):
                r.read_page(other, text)
        self.assertEqual(r.read_page("wiki/100xx/10000-a.md", page_text(10000)).label, "10000")


class NameTest(unittest.TestCase):
    def test_titles_and_their_names(self):
        for number, title, path in (
                (118, "The wall behind the shed", "wiki/01xx/0118-the-wall-behind-the-shed.md"),
                (221, "The garden gate: a latch of our own for the shed and the hedge", "wiki/02xx/0221-the-garden-gate-a-latch-of-our.md"),
                (31, "Grandmother's apple tree", "wiki/00xx/0031-grandmother-s-apple-tree.md"),
                (46, "Which paint (Red \u2192 Green \u2192 White, or none at all)", "wiki/00xx/0046-which-paint-red-green-white-or.md"),
                (7, "Clock repair", "wiki/00xx/0007-clock-repair.md"),
                (12345, "x", "wiki/123xx/12345-x.md")):
            self.assertEqual(r.page_path(number, title), path)

    def test_the_cut_and_the_odd_ones(self):
        self.assertEqual(r.slug("a" * 40), "a" * 32)
        self.assertEqual(r.slug("abcdefgh-" + "b" * 40), "abcdefgh")                  # the mark is the ninth character: cut there
        self.assertEqual(r.slug("abcdefg-" + "b" * 40), "abcdefg-" + "b" * 24)        # none after the eighth
        self.assertEqual(r.slug("a" * 20 + " " + "b" * 11 + " c"), "a" * 20 + "-" + "b" * 11)   # 32 and the mark behind them
        self.assertEqual(r.slug("\u03c0\u03cc\u03c1\u03c4\u03b1"), "todo")
        self.assertEqual(r.slug("--"), "todo")

    def test_a_title_that_looks_like_a_part(self):
        for title, name in (("P2P maps", "todo-p2p-maps"), ("Px5 pins", "todo-px5-pins"), ("R2 again", "todo-r2-again"), ("PC desk", "todo-pc-desk"), ("P2P", "p2p"), ("Part 2", "part-2")):
            self.assertEqual(r.slug(title), name)
            path = r.page_path(5, title)
            self.assertEqual(r.read_page(path, page_text(5, title)).label, "5")

    def test_parts_and_readings(self):
        self.assertEqual(r.page_path(118, "The top row", part="12"), "wiki/01xx/0118-p12-the-top-row.md")
        self.assertEqual(r.page_path(118, "Settings", reading=1), "wiki/01xx/0118-r1-settings.md")
        self.assertEqual(r.link_to("wiki/01xx/0147-b.md", "wiki/02xx/0221-a.md", "todo 147"), "[todo 147](../01xx/0147-b.md)")
        self.assertEqual(r.link_to("wiki/01xx/0147-b.md", "wiki/01xx/0118-a.md", "t"), "[t](0147-b.md)")
        self.assertEqual(r.link_to("wiki/01xx/0147-b.md", "STATUS.md", "t"), "[t](wiki/01xx/0147-b.md)")


class OldTextTest(unittest.TestCase):
    """The forms of text that is brought in from an older file."""

    def test_plain_lines(self):
        text = "one\n two\n```text\ntodo 5\n```\n three\n\n four"
        self.assertEqual(r.plain_lines(text, 10), [(10, "one two"), (15, " three"), (16, ""), (17, " four")])


class PageTest(Folder):
    PAGE = {"Task": ["The task."], "Parts": ["- [x] part 1: one \u00b7 commits: `1234567a`, `89abcdef`", "  - built", "", "  more", "- [ ] part 2: two \u00b7 waits: 147/b",
                                             "- part 3b: [three](0118-p3b-three.md)"], "Limits": ["None known."]}

    def setUp(self):
        super().setUp()
        self.path = "wiki/01xx/0118-a-thing.md"
        self.write({self.path: page_text(118, blocks=self.PAGE, status="partly"),
                    "wiki/01xx/0118-p3b-three.md": page_text(118, "three", part="3b", status="in-progress", lane="b", waits_for=["owner"])})

    def page(self, path=None):
        return r.read_page(path or self.path, self.read(path or self.path))

    def test_heads_in_order(self):
        blocks = {h: ["text of " + h] for h in r.HEADS if h != "Parts"}
        text = page_text(118, blocks=dict(reversed(list(blocks.items()))))
        self.assertEqual([line[3:] for line in text.split("\n") if line.startswith("## ")], [h for h in r.HEADS if h != "Parts"])
        page = r.read_page(self.path, text)
        self.assertEqual(page.blocks, blocks)
        self.assertEqual(page.text(), text)
        for head, line in page.starts.items():
            self.assertEqual(text.split("\n")[line - 1], "text of " + head)
        for bad, why in (("## Limits\n\nx\n\n## Task\n\ny\n", "stands before"), ("## Task\n\nx\n\n## Task\n\ny\n", "a second time"), ("## Notes\n\nx\n", "not one of a page"),
                         ("words\n\n## Task\n\nx\n", "before the first head"), ("## Task\n\n```\n## Limits\n", "never closed")):
            with self.assertRaisesRegex(r.Stop, why):
                r.read_page(self.path, r.write_head({"status": "todo", "id": 118, "title": "t"}) + "\n" + bad)
        inside = "\n## Task\n\n````text\n```\n## Notes\n````\n"
        self.assertEqual(len(r.read_page(self.path, r.write_head({"status": "todo", "id": 118, "title": "t"}) + inside).blocks["Task"]), 4)

    def test_the_lines_of_parts(self):
        one, two, three = self.page().parts
        self.assertEqual((one.key, one.done, one.title, one.commits, one.waits, one.page), ("1", True, "one", ["1234567a", "89abcdef"], [], None))
        self.assertEqual((one.at, one.end), (0, 4))
        self.assertEqual((two.done, two.waits, two.commits), (False, ["147/b"], []))
        self.assertEqual((three.done, three.title, three.page), (None, "three", "0118-p3b-three.md"))
        lines = self.read(self.path).split("\n")
        for part in (one, two, three):
            self.assertEqual(r.write_part(part), lines[part.line - 1])
        for bad in ("- [X] part 1: x", "- [ ] part: x", "- [ ] part 12bc: x", "- [ ] part 1: x \u00b7 waits: ", "- part 4: no link", "- [ ] part 4: x \u00b7 commits: 1234567a"):
            with self.assertRaisesRegex(r.Stop, "no part", msg=bad):
                r.read_page(self.path, page_text(118, blocks={"Parts": [bad]}))
        with self.assertRaisesRegex(r.Stop, "twice"):
            r.read_page(self.path, page_text(118, blocks={"Parts": ["- [ ] part 1: a", "- [x] part 1: b"]}))

    def test_a_part_is_added(self):
        out, _ = self.run_wiki("part", "118", "14", "--add", "the last one", "--waits", "147/b,209")
        line = "- [ ] part 14: the last one \u00b7 waits: 147/b, 209"
        self.assertTrue(out.endswith(line + "\n"))
        self.assertEqual(self.page().blocks["Parts"], self.PAGE["Parts"] + [line])
        for key in ("14", "3b"):
            self.assertEqual(self.run_wiki("part", "118", key, "--add", "again", code=1)[1], "wiki.py: 118 has part %s already\n" % key)
        self.assertIn("no line of a part", self.run_wiki("part", "118", "15", "--add", "x \u00b7 waits: y", code=1)[1])

    def test_a_part_is_added_to_a_page_without_parts(self):
        self.write({"wiki/00xx/0007-b.md": page_text(7)})
        self.run_wiki("part", "7", "a", "--add", "first")
        self.assertEqual(self.read("wiki/00xx/0007-b.md"), page_text(7, blocks={"Task": ["The task."], "Parts": ["- [ ] part a: first"]}))

    def test_the_first_part_of_a_page_that_lists_none(self):
        """An old page is told of its missing list, and what is told works."""
        self.write({"wiki/00xx/0007-b.md": page_text(7)})
        said = self.run_wiki("part", "7", "20", "--done", code=1)[1]
        self.assertEqual(said, 'wiki.py: 7 has no part 20: none is listed yet (first: part 7 20 --add "what it is")\n')
        self.run_wiki(*shlex.split(re.search(r"first: (.*)\)", said).group(1)))
        self.assertTrue(self.run_wiki("part", "7", "20", "--done")[0].endswith(": - [x] part 20: what it is\n"))

    def test_a_part_is_ticked(self):
        self.run_wiki("part", "118", "2", "--done")
        self.assertEqual(self.page().blocks["Parts"][4], "- [x] part 2: two")
        self.run_wiki("part", "118", "2", "--done", "--commits", "abcdef1,1234567")
        self.assertEqual(self.page().blocks["Parts"][4], "- [x] part 2: two \u00b7 commits: `abcdef1`, `1234567`")
        self.assertEqual(self.run_wiki("part", "118", "14", "--done", code=1)[1], "wiki.py: 118 has no part 14\n")

    def test_a_part_with_its_own_page_is_ticked_there(self):
        self.run_wiki("part", "118", "3b", "--done")
        self.assertEqual(self.page("wiki/01xx/0118-p3b-three.md").head, {"status": "done", "id": 118, "title": "three", "part": "3b"})
        self.assertEqual(self.page().blocks, self.PAGE)

    def test_a_part_becomes_a_page(self):
        before = self.read(self.path)
        out, _ = self.run_wiki("part", "118", "2", "--page", "--lane", "e")
        path = "wiki/01xx/0118-p2-two.md"
        self.assertTrue(out.endswith(path + "\n"))
        self.assertEqual(self.read(self.path), before.replace("- [ ] part 2: two \u00b7 waits: 147/b", "- part 2: [two](0118-p2-two.md)"))
        self.assertEqual(self.page(path).head, {"status": "in-progress", "lane": "e", "id": 118, "title": "two", "waits_for": ["147/b"], "part": "2"})
        self.assertIn("has a page already", self.run_wiki("part", "118", "2", "--page", code=1)[1])

    def test_a_page_of_the_part_that_lies_there_already_is_not_written_over(self):
        for path, text in (("wiki/01xx/0118-p2-two.md", page_text(118, "two", part="2", lane="e", blocks={"Record": ["A day of notes of lane e."]})),
                           ("wiki/01xx/0118-p2-by-another-name.md", page_text(118, "x", part="2")), ("wiki/01xx/0118-p2-two.md", "---\nno head\n")):
            with self.subTest(text):
                self.write({path: text})
                before = self.read(self.path)
                self.assertEqual(self.run_wiki("part", "118", "2", "--page", "--lane", "f", code=1)[1], "wiki.py: part 2 of 118 has a page already: %s\n" % path)
                self.assertEqual((self.read(path), self.read(self.path)), (text, before))
                os.remove(os.path.join(self.app, path))
        self.write({"wiki/01xx/0118-p14-x.md": "no head\n"})
        self.assertIn("118 has part 14 already", self.run_wiki("part", "118", "14", "--add", "again", code=1)[1])

    def test_a_part_page_that_was_killed_half_way_is_finished(self):
        """The page of the part is there and its line is not: the same command again writes the line; another one still stops."""
        self.run_wiki("part", "118", "2", "--page", "--lane", "e")
        whole = {p: self.read(p) for p in (self.path, "wiki/01xx/0118-p2-two.md")}
        self.assertIn("has a page already", self.run_wiki("part", "118", "2", "--page", "--lane", "e", code=1)[1])   # nothing is missing
        os.remove(os.path.join(self.app, "wiki/01xx/0118-p2-two.md"))
        self.write({self.path: page_text(118, blocks=self.PAGE, status="partly")})
        with self.killed_after(1):
            self.run_wiki("part", "118", "2", "--page", "--lane", "e")
        self.assertIn("- [ ] part 2: two", self.read(self.path))
        self.assertIn("has a page already", self.run_wiki("part", "118", "2", "--page", "--lane", "f", code=1)[1])
        self.assertTrue(self.run_wiki("part", "118", "2", "--page", "--lane", "e")[0].endswith("wiki/01xx/0118-p2-two.md\n"))
        self.assertEqual({p: self.read(p) for p in whole}, whole)

    def test_what_stands_under_a_part_goes_along(self):
        self.assertIn("no lane builds it", self.run_wiki("part", "118", "1", "--page", "--lane", "e", code=1)[1])
        self.run_wiki("part", "118", "1", "--page")
        page = self.page("wiki/01xx/0118-p1-one.md")
        self.assertEqual(page.head["status"], "done")
        self.assertEqual(page.blocks["Record"], ["- built", "", "more"])
        self.assertEqual(self.page().blocks["Parts"][:2], ["- part 1: [one](0118-p1-one.md) \u00b7 commits: `1234567a`, `89abcdef`", "- [ ] part 2: two \u00b7 waits: 147/b"])

    def test_set(self):
        body = self.page().body
        out, _ = self.run_wiki("set", "118", "status", "in-progress", "lane", "a", "waits_for", "209, owner", "binds", "docs/a.md 7.5; docs/b.md", "note", "n", "parked", "p")
        self.assertEqual(out, '---\nstatus: in-progress\nlane: a\nid: 118\nnote: "n"\ntitle: "A thing"\nwaits_for: [209, owner]\nbinds: ["docs/a.md 7.5", "docs/b.md"]\nparked: "p"\n---\n')
        self.assertEqual(self.read(self.path), out + body)
        out, _ = self.run_wiki("set", "118", "status", "done", "note", "", "parked", "")
        head = '---\nstatus: done\nid: 118\ntitle: "A thing"\nbinds: ["docs/a.md 7.5", "docs/b.md"]\n---\n'
        self.assertEqual(out, head + 'taken out: note: "n"; parked: "p"; lane: a; waits_for: [209, owner]\n')
        self.assertEqual(self.read(self.path), head + body)
        self.assertTrue(self.run_wiki("set", "118/3b", "status", "dropped")[0].endswith("---\ntaken out: lane: b; waits_for: [owner]\n"))
        self.assertEqual(self.page("wiki/01xx/0118-p3b-three.md").head, {"status": "dropped", "id": 118, "title": "three", "part": "3b"})

    def test_set_says_what_a_new_value_takes_the_place_of(self):
        """The old words stand only in git then, and nobody is sent there: `note` says what comes next, `parked` where somebody's work lies."""
        old = {"note": "what comes next", "waits_for": "209, owner", "binds": "docs/a.md 7", "parked": "branch lane-a: the hinges, half done", "owed": "a drawing"}
        new = {"note": "part 15 is next", "waits_for": "207", "binds": "docs/b.md", "parked": old["parked"], "owed": "two"}
        self.run_wiki("set", "118", *[w for pair in old.items() for w in pair])
        out, _ = self.run_wiki("set", "118", "status", "in-progress", "lane", "a", *[w for pair in new.items() for w in pair])
        self.assertTrue(out.endswith('---\ntaken out: note: "what comes next"; waits_for: [209, owner]; binds: ["docs/a.md 7"]; owed: "a drawing"\n'), out)
        self.assertEqual((self.page().head["note"], self.page().head["waits_for"], self.page().head["parked"]), ("part 15 is next", ["207"], old["parked"]))
        self.assertTrue(self.run_wiki("set", "118", "status", "partly", "waits_for", "207")[0].endswith("---\n"))   # a status and what stays are no loss

    def test_a_page_that_another_lane_holds(self):
        """Nothing is written. Both ways on are told, and both work: a part of it as a page of its own, or the whole when main gave it."""
        self.run_wiki("set", "118", "status", "in-progress", "lane", "a", "note", "of lane a")
        before = self.read(self.path)
        said = self.run_wiki("set", "118", "status", "in-progress", "lane", "b", "note", "of lane b", code=1)[1]
        self.assertEqual(said, "wiki.py: lane a holds 118: take one part of it as a page of its own (part 118 K --page --lane b), or, when the whole page was given to you: "
                               'set 118 lane "" lane b\n')
        self.assertEqual(self.read(self.path), before)
        self.run_wiki("set", "118", "lane", "a", "status", "partly")   # its own lane writes on
        part, whole = re.search(r"\((.*?)\)", said).group(1).replace(" K ", " 2 "), re.search(r"(set .*)\n", said).group(1)
        self.run_wiki(*shlex.split(part))
        self.assertEqual((self.page("wiki/01xx/0118-p2-two.md").head["lane"], self.page().head["lane"]), ("b", "a"))
        self.assertEqual(self.run_wiki("set", "118/2", "lane", "e", code=1)[1], 'wiki.py: lane b holds 118/2: when the whole page was given to you: set 118/2 lane "" lane e\n')
        self.assertTrue(self.run_wiki(*shlex.split(whole))[0].endswith("---\ntaken out: lane: a\n"))
        self.assertEqual(self.page().head["lane"], "b")

    def test_what_is_parked_is_never_dropped_in_silence(self):
        """`parked` is what somebody wrote about work that lies elsewhere: a page is closed only when that was dealt with."""
        for label, path, close in (("118", self.path, ("set", "118", "status", "done")), ("118", self.path, ("set", "118", "status", "dropped", "note", "by his word")),
                                   ("118/3b", "wiki/01xx/0118-p3b-three.md", ("part", "118", "3b", "--done", "--commits", "1234567a")),
                                   ("118/3b", "wiki/01xx/0118-p3b-three.md", ("set", "118/3b", "status", "done"))):
            with self.subTest(close):
                self.run_wiki("set", label, "parked", "branch lane-a: the paint, still wet")
                before = self.read(path), self.read(self.path)
                said = self.run_wiki(*close, code=1)[1]
                self.assertRegex(said, r'^wiki\.py: %s has parked: "branch lane-a: the paint, still wet"[^\n]* Limits[^\n]*\n$' % label)
                self.assertEqual((self.read(path), self.read(self.path)), before)
                way_out = re.search(r"(set %s [^\n]*parked \"\")" % label, said).group(1)   # it is told, and it works
                self.run_wiki(*[w.strip('"') for w in way_out.split(" ")])
                self.assertNotIn("parked", self.read(path))
                self.run_wiki(*close)
                self.assertIn("status: d", self.read(path))
                self.run_wiki("set", label, "status", "partly", "note", "")

    def test_a_box_is_ticked_beside_what_is_parked(self):
        """What the page has parked belongs to another part, and it stays."""
        self.run_wiki("set", "118", "parked", "branch lane-a: part 9")
        self.assertTrue(self.run_wiki("part", "118", "2", "--done")[0].endswith("- [x] part 2: two\ntaken out: waits: 147/b\n"))
        self.assertEqual(self.page().head["parked"], "branch lane-a: part 9")

    def test_set_refuses(self):
        before = self.read(self.path)
        for args, why in ((("118", "id", "5"), "id is never changed"), (("118", "part", "5"), "part is never changed"), (("118", "note", "a [b]"), "value of note: a square bracket"),
                          (("118", "colour", "red"), "unknown key colour"), (("118", "status", "ready"), "value of status"), (("118", "status", ""), "no status"),
                          (("999", "lane", "a"), "no page 999"), (("118/2", "lane", "a"), "has no page of its own"), (("118/9", "lane", "a"), "no page 118/9")):
            self.assertIn("wiki.py: ", self.run_wiki("set", *args, code=1)[1])
            self.assertIn(why, self.run_wiki("set", *args, code=1)[1])
        for args in (("set", "118", "lane"), ("set", "118"), ("set", "x", "lane", "a"), ("part", "118", "2", "--done", "--lane", "e"), ("part", "118", "2"), ("nothing",)):
            self.run_wiki(*args, code=2)
        self.assertEqual(self.read(self.path), before)

    def test_path_and_link(self):
        self.assertEqual(self.run_wiki("path", "118")[0], self.path + "\n")
        self.assertEqual(self.run_wiki("path", "118/3b")[0], "wiki/01xx/0118-p3b-three.md\n")
        self.assertEqual(self.run_wiki("link", "118", "--in", "wiki/02xx/0221-x.md")[0], "[todo 118](../01xx/0118-a-thing.md)\n")
        self.assertEqual(self.run_wiki("link", "118/3b", "--in", os.path.join(self.app, "STATUS.md"))[0], "[todo 118 part 3b](wiki/01xx/0118-p3b-three.md)\n")
        self.assertIn("outside this repository", self.run_wiki("link", "118", "--in", "../x.md", code=1)[1])
        self.assertIn("no folder app/ in this repository: FILE is a path from its top", self.run_wiki("link", "118", "--in", "app/wiki/plan.md", code=1)[1])   # as one would write it a folder higher

    def test_two_pages_and_a_page_that_cannot_be_read(self):
        self.write({"wiki/01xx/0118-other.md": page_text(118), "wiki/01xx/0131-b.md": page_text(131).replace('"A thing"', "'x'")})
        self.assertEqual(self.run_wiki("path", "118", code=1)[1], "wiki.py: 118 has two pages: wiki/01xx/0118-a-thing.md, wiki/01xx/0118-other.md\n")
        self.assertIn("wiki/01xx/0131-b.md:4: value of title", self.run_wiki("show", "131", code=1)[1])

    def test_show(self):
        self.start({})
        self.commit("Todo 118 part 3b: the third")
        self.commit("Todo 45 part 2: another")
        self.git("push", "-q", "origin", "main")
        self.commit("Todo 118 part 2: not pushed")
        out, _ = self.run_wiki("show", "118")
        self.assertTrue(out.startswith(self.read(self.path)))
        self.assertIn("part 3b: in-progress, lane b: three (wiki/01xx/0118-p3b-three.md)", out)
        self.assertRegex(out, r"\napp [0-9a-f]{8} 2030-03-04 09:00 Todo 118 part 3b: the third\n")
        self.assertNotIn("another", out)
        self.assertNotIn("not pushed", out)
        self.assertIn("lib: not looked at", out)
        out, _ = self.run_wiki("show", "118", "--head")
        self.assertNotIn("The task.", out)
        self.assertNotIn("None known.", out)
        self.assertIn("- [ ] part 2: two", out)
        self.assertIn("the third", out)
        self.assertEqual(self.run_wiki("show", "999", code=1)[1], "wiki.py: no page 999\n")

    def test_show_lists_what_lies_there(self):
        """Not only what the page links to: a reading or a part that no line names would be found by nobody."""
        blocks = dict(self.PAGE, Readings=["- [reading 1: the lock](0118-r1-the-lock.md), frost: ok"])
        reading = lambda k, title: r.write_head({"id": 118, "title": title, "reading": k}) + r.write_blocks({"Record": ["x"]})
        self.write({self.path: page_text(118, blocks=blocks, status="partly"), "wiki/01xx/0118-r1-the-lock.md": reading(1, "the lock"), "wiki/01xx/0118-r10-late.md": reading(10, "late"),
                    "wiki/01xx/0118-r2-bad.md": "no head\n", "wiki/01xx/0118-p3b-other.md": page_text(118, "other", part="3b"), "wiki/01xx/0117-r1-x.md": "no head\n"})
        for args in (("show", "118"), ("show", "118", "--head")):
            self.assertIn("\nIts parts and readings with a page of their own:\n"
                          "part 3b: todo: other (wiki/01xx/0118-p3b-other.md); no line of the page links to it\n"
                          "part 3b: in-progress, lane b: three (wiki/01xx/0118-p3b-three.md)\n"
                          "reading 1: the lock (wiki/01xx/0118-r1-the-lock.md)\n"
                          "reading 2: not read: line 1: no head (wiki/01xx/0118-r2-bad.md); no line of the page links to it\n"
                          "reading 10: late (wiki/01xx/0118-r10-late.md); no line of the page links to it\n\n", self.run_wiki(*args)[0])
        os.remove(os.path.join(self.app, "wiki/01xx/0118-p3b-other.md"))
        self.assertNotIn("with a page of their own", self.run_wiki("show", "118/3b")[0])


class ReadingTest(Folder):
    TEXT = "Three conditions, `a`:\n```\n## High\n```\n1. the first"

    def test_a_reading_page_and_its_line(self):
        page = "wiki/01xx/0118-a.md"
        self.write({page: page_text(118, blocks={"Task": ["x"], "See also": ["- y"]}), "wiki/01xx/0118-r2-broken.md": "no head\n"})
        words = ("--side", "frost", "--who", "lane a", "--read", "docs/a.md at d19a40e3", "--verdict", "three conditions; all bind")
        with mock.patch.object(r, "now", lambda: "2030-03-04 09:00"):
            out, _ = self.run_wiki("reading", "118", "The lock", *words, text=self.TEXT + "\n")
        path = "wiki/01xx/0118-r3-the-lock.md"   # a page that cannot be read keeps its number
        self.assertEqual(out, path + "\n")
        self.assertEqual(self.read(path), '---\nid: 118\ntitle: "The lock"\nreading: 3\n---\n\n## Record\n\n'
                         "Side: frost. Reader: lane a. Date: 2030-03-04. Read: docs/a.md at d19a40e3.\n\n````text\n" + self.TEXT + "\n````\n")
        self.assertEqual(r.read_page(page, self.read(page)).blocks["Readings"], ["- [reading 3: The lock](0118-r3-the-lock.md), frost, lane a, 2030-03-04: three conditions; all bind"])
        self.assertIn("no text", self.run_wiki("reading", "118", "x", *words, code=1)[1])
        self.assertIn("no page 119", self.run_wiki("reading", "119", "x", *words, text="x", code=1)[1])

    def test_a_reading_that_was_killed_half_way_is_finished(self):
        """The reading is there and its line is not: the same command again, also on another day, writes the line and makes no second page."""
        page, path = "wiki/01xx/0118-a.md", "wiki/01xx/0118-r1-the-lock.md"
        self.write({page: page_text(118)})
        words = ("reading", "118", "The lock", "--side", "frost", "--who", "lane a", "--read", "docs/a.md", "--verdict", "all bind")
        with mock.patch.object(r, "now", lambda: "2030-03-04 23:59"), self.killed_after(1):
            self.run_wiki(*words, text=self.TEXT)
        self.assertNotIn("Readings", self.read(page))
        with mock.patch.object(r, "now", lambda: "2030-03-05 06:01"):
            self.assertEqual(self.run_wiki(*words, text=self.TEXT)[0], path + "\n")
            self.assertEqual(sorted(os.listdir(os.path.join(self.app, "wiki/01xx"))), ["0118-a.md", "0118-r1-the-lock.md"])
            self.assertEqual(r.read_page(page, self.read(page)).blocks["Readings"], ["- [reading 1: The lock](0118-r1-the-lock.md), frost, lane a, 2030-03-04: all bind"])
            self.assertEqual(self.run_wiki(*words, text=self.TEXT, code=1)[1], "wiki.py: this reading is there already: %s\n" % path)
            self.assertEqual(self.run_wiki(*words, text=self.TEXT + " and more")[0], "wiki/01xx/0118-r2-the-lock.md\n")   # another reading

    def test_the_name_a_page_should_have_is_told(self):
        for head, name in (({"reading": 1}, "0118-r1-"), ({"part": "3b"}, "0118-p3b-"), ({}, "0118-<name>, and no part or reading in it")):
            with self.assertRaisesRegex(r.Stop, "does not fit the name of the file, which has to begin with %s" % re.escape(name)):
                r.read_page("wiki/01xx/0118-%s.md" % ("reading-1" if head else "p1-x"), page_text(118, **head))


class NewTest(Folder):
    def test_a_new_page_with_the_owner_s_words(self):
        self.start({"wiki/02xx/0221-a.md": page_text(221)})
        other = os.path.join(self.top, "other")   # somebody pushes 222 meanwhile
        r.git(self.top, "clone", "-q", self.origin, other)
        self.commit("Todo 222: another", {"wiki/02xx/0222-b.md": page_text(222)}, root=other)
        self.git("push", "-q", "origin", "main", root=other)
        said = "> \u03ac\u03bd\u03bf\u03b9\u03be\u03b5 \u03c0\u03cc\u03c1\u03c4\u03b1\n\nTranslation: \"open the door\""
        out, err = self.run_wiki("new", "Paint the fence", "--asked", "2030-03-04 08:20", text=said + "\n")
        self.assertEqual((out, err), ("wiki/02xx/0223-paint-the-fence.md\n", ""))
        self.assertEqual(self.read(out.strip()), '---\nstatus: todo\nid: 223\ntitle: "Paint the fence"\nasked: "2030-03-04 08:20"\n---\n\n## Task\n\n'
                         "**Owner, Chat 2030-03-04 08:20**\n" + said + "\n")
        day = "# Decisions of 2030-03-04\n\n## [2030-03-04 08:20] decision | Paint the fence\n\nTodos: 223.\n\n[todo 223](../02xx/0223-paint-the-fence.md)\n"
        self.assertEqual(self.read("wiki/decisions/2030-03-04.md"), day)
        self.run_wiki("new", "Earlier", "--asked", "2030-03-04 06:10", text="> before that")
        self.assertIn("no words of the owner", self.run_wiki("new", "x", "--asked", "2030-03-04 08:20", code=1)[1])
        self.assertEqual(self.read("wiki/decisions/2030-03-04.md"), day + "\n## [2030-03-04 08:20] decision | Earlier\n\nTodos: 224.\n\n"
                         "(said at 06:10)\n\n[todo 224](../02xx/0224-earlier.md)\n")

    def test_a_new_page_from_elsewhere_without_the_remote(self):
        self.start({"wiki/02xx/0221-a.md": page_text(221)})
        self.git("remote", "set-url", "origin", os.path.join(self.top, "gone.git"))
        out, err = self.run_wiki("new", "A leak", "--from", "found by lane a beside todo 118", text="In `pipes/x.txt`.")
        self.assertEqual(err, "wiki.py: not fetched: the number may be taken\n")
        self.assertTrue(self.read(out.strip()).endswith("\n## Task\n\nNo words of the owner: found by lane a beside todo 118.\nIn `pipes/x.txt`.\n"))
        self.assertFalse(os.path.exists(os.path.join(self.app, "wiki/decisions")))

    def test_the_number_of_a_page_that_cannot_be_read_is_taken(self):
        self.start({"wiki/02xx/0221-a.md": page_text(221), "wiki/02xx/0222-b.md": "no head\n"})
        self.assertEqual(self.run_wiki("new", "x", "--from", "y")[0], "wiki/02xx/0223-x.md\n")

    def test_the_fetch_asks_nobody_and_ends(self):
        real = subprocess.run

        def slow(words, **more):   # git answers what lies here, and the remote does not
            if "fetch" in words:
                raise subprocess.TimeoutExpired("git", 20)
            return real(words, **more)
        with mock.patch.object(r.subprocess, "run", side_effect=slow) as run:
            self.assertFalse(r.fetch_branch(self.app))
        env, limit = run.call_args[1]["env"], run.call_args[1]["timeout"]
        self.assertEqual((env["GIT_SSH_COMMAND"], env["GIT_TERMINAL_PROMPT"], limit), ("ssh -o BatchMode=yes", "0", 20))

    def test_what_new_refuses(self):
        self.assertIn("no page under wiki/", self.run_wiki("new", "x", "--from", "y", code=1)[1])
        self.start({"wiki/02xx/0221-a.md": page_text(221)})
        for args in (("new", "a | b", "--from", "x"), ("new", "a", "--asked", "2030-03-04"), ("new", "a", "--asked", "2030-13-04 08:00"), ("new", "a", "--from", "x\ny")):
            self.run_wiki(*args, code=1)
        self.run_wiki("new", "a", code=2)
        self.assertIn("never closed", self.run_wiki("new", "a", "--from", "x", text="```\ncode", code=1)[1])
        self.assertEqual(self.git("status", "--short"), "")


class TreeTest(Folder):
    FILES = {"todo": "old\n", "STATUS.md": "\u03bb\n", "wiki/README.md": "made\n", "wiki/00xx/0005-a.md": page_text(5), "docs/a.md": "# A\n",
             "docs/b.png": "no text\n", "app/x.py": "code\n", "wiki/begin/x.tsv": "a\tb\r\n", **SETTINGS}

    def test_a_folder_and_its_revision_are_the_same_tree(self):
        self.start(self.FILES)
        self.write({"wiki/.obsidian/x.md": "no\n"})
        folder, revision = r.read_folder(self.app), r.read_revision(self.app, "HEAD")
        want = {p: t for p, t in self.FILES.items() if p not in ("docs/b.png", "app/x.py")}
        self.assertEqual(dict(revision), want)
        if os.name == "nt":   # there git may have given every file its line ends, so none is read with them
            want = {p: r.plain_ends(t) for p, t in want.items()}
        self.assertEqual(dict(folder), want)
        self.assertEqual(revision.paths, set(self.FILES))
        self.assertEqual(folder.paths, set(self.FILES) - {"app/x.py"})
        with self.assertRaises(r.Stop):
            r.read_revision(self.app, "nowhere")

    def test_inside_a_hook(self):
        """There git sets GIT_DIR and its like, for another repository than the one that is asked for."""
        self.start(self.FILES)
        with mock.patch.dict(os.environ, {"GIT_DIR": os.path.join(self.top, "nowhere.git"), "GIT_WORK_TREE": self.top, "GIT_INDEX_FILE": "x", "GIT_PREFIX": "y/"}):
            self.assertEqual(set(r.read_revision(self.app, "HEAD").paths), set(self.FILES))

    def test_two_git_processes_however_many_pages(self):
        self.start({"wiki/00xx/%04d-a.md" % n: page_text(n) for n in range(1, 60)})
        with mock.patch.object(r.subprocess, "run", wraps=subprocess.run) as run:
            self.assertEqual(len(r.Pages(r.read_revision(self.app, "HEAD")).todos), 59)
        self.assertEqual(run.call_count, 2)

    def test_a_byte_that_is_no_text_is_kept(self):
        os.makedirs(os.path.join(self.app, "wiki"), exist_ok=True)
        with open(os.path.join(self.app, "wiki", "x.md"), "wb") as f:
            f.write(b"a\xff\r\n")
        tree = r.read_folder(self.app)
        self.write({"wiki/y.md": tree["wiki/x.md"]})
        with open(os.path.join(self.app, "wiki", "y.md"), "rb") as f:
            self.assertEqual(f.read(), b"a\xff\n")
        self.assertEqual(sorted(os.listdir(os.path.join(self.app, "wiki"))), ["settings.json", "x.md", "y.md"])   # no temporary file stays


class WriteTest(Folder):
    """How files are written: whole or not at all, one command at a time, and never outside the app."""
    PATH, LOG = "wiki/01xx/0118-a.md", "wiki/log/2030-03-04.md"

    def setUp(self):
        super().setUp()
        self.write({self.PATH: page_text(118)})
        clock = mock.patch.object(r, "now", lambda: "2030-03-04 09:00")
        clock.start()
        self.addCleanup(clock.stop)

    def test_what_another_command_wrote_while_this_one_waited_for_its_text(self):
        for command in (("log", "note", "entry A"), ("decide", "entry A", "--at", "2030-03-04 09:00", "--todos", "none")):
            with self.subTest(command[0]):
                path = self.LOG if command[0] == "log" else "wiki/decisions/2030-03-04.md"
                kind = "note" if command[0] == "log" else "decision"

                def slow(_):   # another entry comes before the text of this one is there
                    self.write({path: r.add_entry("", kind, "2030-03-04 08:00", "entry B", "of B", "none" if kind == "decision" else None)})
                    return "of A"
                with mock.patch.object(r, "read_input", slow):
                    self.run_wiki(*command)
                self.assertEqual([e.title for e in r.read_entries(self.read(path))], ["entry B", "entry A"])

    def test_one_writer_at_a_time(self):
        self.git("init", "-q")   # Windows has the lock in git's own folder
        calls = [subprocess.Popen([sys.executable, "-B", "-c", "import sys; sys.path.insert(0, %r); import wiki as r; sys.exit(r.main(sys.argv[1:], %r))" % (
            os.path.dirname(SCRIPT), self.app), "part", "118", str(n), "--add", "part %d" % n], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL) for n in range(1, 13)]
        self.assertEqual([c.wait() for c in calls], [0] * 12)
        self.assertEqual(len(r.read_page(self.PATH, self.read(self.PATH)).parts), 12)

    def test_a_file_that_another_program_has_open(self):
        """Windows refuses it for as long as that lasts, so there it is tried again for a while. Elsewhere a refusal is one."""
        real, denied = os.replace, PermissionError(13, "Access is denied")
        for system, refusals, patience in (("nt", 2, 5), ("nt", 2, 0), ("posix", 1, 5)):
            left = [denied] * refusals

            def replace(*args):
                if left:
                    raise left.pop()
                real(*args)
            with self.subTest((system, patience)), mock.patch.object(r.os, "name", system), mock.patch.object(r, "PATIENCE", patience), mock.patch.object(r.os, "replace", replace):
                if system == "nt" and patience:
                    r.write_files(self.app, {self.PATH: "it is written\n"})
                else:
                    with self.assertRaisesRegex(r.Stop, "^%s cannot be written: Access is denied$" % self.PATH):
                        r.write_files(self.app, {self.PATH: "it is not\n"})
        self.assertEqual(self.read(self.PATH), "it is written\n")
        self.assertEqual(os.listdir(os.path.join(self.app, "wiki/01xx")), ["0118-a.md"])

    @unittest.skipUnless(r.fcntl, "no flock on this system")
    def test_it_does_not_wait_for_ever(self):
        folder = os.open(self.app, os.O_RDONLY)
        self.addCleanup(os.close, folder)
        r.fcntl.flock(folder, r.fcntl.LOCK_EX)
        with mock.patch.object(r, "WAIT", 0):
            self.assertEqual(self.run_wiki("set", "118", "lane", "a", code=1)[1], "wiki.py: another command has been writing here for 0 s: nothing written, try again\n")
            self.run_wiki("path", "118")   # who only reads does not wait
        self.assertNotIn("lane", self.read(self.PATH))

    def test_whole_or_not_at_all(self):
        before = self.read(self.PATH)
        for error in (KeyboardInterrupt, OSError(28, "No space left on device")):
            with mock.patch.object(r.os, "replace", side_effect=error), self.assertRaises((KeyboardInterrupt, r.Stop)):
                r.write_files(self.app, {self.PATH: "half"})
            self.assertEqual((self.read(self.PATH), os.listdir(os.path.join(self.app, "wiki/01xx"))), (before, ["0118-a.md"]))
        with mock.patch.object(r.os, "replace", side_effect=[None, OSError(28, "No space left on device")]):
            with self.assertRaisesRegex(r.Stop, "^wiki/b.md cannot be written: No space left on device; written before it: wiki/a.md$"):
                r.write_files(self.app, {"wiki/a.md": "a", "wiki/b.md": "b", "wiki/c.md": "c"})

    @needs_symlink
    def test_what_the_system_refuses_is_one_line(self):
        folder = os.path.join(self.app, "wiki", "01xx")
        os.symlink("nowhere", os.path.join(folder, "0119-gone.md"))
        self.run_wiki("set", "118", "note", "x")   # a link that points at nothing stops nobody
        with mock.patch.dict(os.environ, {"PATH": self.top}):
            self.assertRegex(self.run_wiki("check", code=1)[1], r"^wiki\.py: git is not here: install it, or put it on the PATH\n$")
        self.write({self.PATH: self.read(self.PATH).replace('note: "x"', "binds: " + "[" * 200000)})
        self.assertIn("not in the written form", self.run_wiki("show", "118", code=1)[1])

    def test_what_a_command_leaves_behind_is_ignored_by_git(self):
        """The file of a killed write, the copy of a made file that was changed by hand, and the modules another program imported."""
        self.start({".gitignore": ".*.tmp\n*.by-hand-*\n__pycache__/\n"})   # what the README tells a project to ignore
        with mock.patch.object(r.os, "replace", side_effect=KeyboardInterrupt), mock.patch.object(r.os, "remove"), self.assertRaises(KeyboardInterrupt):
            self.run_wiki("set", "118", "lane", "a")
        self.assertEqual(len(os.listdir(os.path.join(self.app, "wiki/01xx"))), 2)
        self.write({"todo.by-hand-1a2b3c4d": "x\n", "wiki/01xx/README.md.by-hand-1a2b3c4d": "x\n", "scripts/__pycache__/wiki.cpython-39.pyc": "x\n"})
        self.assertEqual(self.git("status", "--short", "--untracked-files=all"), "")

    @needs_symlink
    def test_never_through_a_link_to_a_folder(self):
        away = os.path.join(self.top, "away")
        self.write({"2030-03-04.md": "an old entry\n"}, away)
        os.symlink(away, os.path.join(self.app, "wiki", "log"))
        self.assertEqual(self.run_wiki("log", "note", "x", code=1)[1], "wiki.py: %s lies behind a link: not written\n" % self.LOG)
        self.assertEqual(self.read("2030-03-04.md", away), "an old entry\n")


class PlaceTest(Folder):
    def test_the_site_of_a_lane(self):
        """A lane's work tree is one of a submodule of the site, and git says so in its file .git."""
        space = os.path.join(self.top, "the space")
        self.write({".gitmodules": "", ".git/modules/garden shed/worktrees/lane/HEAD": ""}, space)
        self.assertIsNone(r.place_of(self.app).beside["site"])
        self.write({".git": "gitdir: %s/.git/modules/garden shed/worktrees/lane\n" % space})
        self.assertEqual(r.place_of(self.app).beside["site"], space)
        with mock.patch.dict(os.environ, {"SITE_DIR": self.top}):
            self.assertIsNone(r.place_of(self.app).beside["site"])   # what is set goes first, also when it is wrong


class ScriptTest(Folder):
    """The script as it is called, in an app that holds it."""

    def call(self, *args, script="wiki.py"):
        run = subprocess.run([sys.executable, os.path.join(self.app, "scripts", script)] + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return run.returncode, run.stdout.decode("utf-8"), run.stderr.decode("utf-8")

    def setUp(self):
        super().setUp()
        with open(SCRIPT, encoding="utf-8") as f:
            self.write({"scripts/wiki.py": f.read(), "wiki/00xx/0005-a.md": page_text(5, "\u03c0\u03cc\u03c1\u03c4\u03b1")})

    def test_exit_codes(self):
        self.assertEqual(self.call("path", "5"), (0, "wiki/00xx/0005-a.md\n", ""))
        self.assertEqual(self.call("path", "6"), (1, "", "wiki.py: no page 6\n"))
        self.assertEqual(self.call("path")[0], 2)
        self.assertIn("\u03c0\u03cc\u03c1\u03c4\u03b1", self.call("show", "5")[1])
        self.assertFalse(os.path.exists(os.path.join(self.app, "scripts", "__pycache__")))
        self.assertTrue(os.name == "nt" or os.access(SCRIPT, os.X_OK))   # the how-to calls it by its name alone; Windows has no such mode

    @not_on_windows("a socket is no standard input on Windows")
    def test_where_the_text_comes_from(self):
        """A pipe and a file are read; an open socket, which is what an agent's shell hands over, is waited for only a moment."""
        def log(stdin):
            subprocess.run([sys.executable, os.path.join(self.app, "scripts", "wiki.py"), "log", "note", "x"], stdin=stdin, stdout=subprocess.DEVNULL, check=True, timeout=60)
            folder = os.path.join(self.app, "wiki", "log")
            text = "".join(self.read(os.path.join("wiki", "log", name)) for name in os.listdir(folder))
            shutil.rmtree(folder)
            return text.split("note | x\n")[1]
        ours, theirs = socket.socketpair()
        with ours, theirs:
            self.assertEqual(log(theirs), "")
        ours, theirs = socket.socketpair()
        with ours, theirs:
            ours.sendall(b"on a socket\n")
            ours.shutdown(socket.SHUT_WR)
            self.assertEqual(log(theirs), "\non a socket\n")
        out, into = os.pipe()
        os.write(into, b"piped\n")
        os.close(into)
        with open(out, "rb") as pipe:
            self.assertEqual(log(pipe), "\npiped\n")
        self.write({"text": "from a file\n"})
        with open(os.path.join(self.app, "text"), "rb") as f:
            self.assertEqual(log(f), "\nfrom a file\n")


class MergeTest(Folder):
    """Two writers in one page: which meetings git's own three-way merge takes, for a page with and without note, lane and waits_for."""
    BLOCKS = {"Task": ["the task"], "Parts": ["- [x] part 1: one", "  - tests: `a`", "- [ ] part 2: two", "- [ ] part 3: three", "- [ ] part 4: four"],
              "Limits": ["- a limit (2030-03-03, lane a)"], "Options": ["- [ ] option a", "- [ ] option b"]}

    @staticmethod
    def edit(page, does):
        """One change of a page: ("head", key, value or None), ("line", block, old, new lines) or ("end", block, line)."""
        kind, where, *what = does
        if kind == "head":
            page.head.pop(where, None)
            if what[0] is not None:
                page.head[where] = what[0]
        elif kind == "line":
            at = page.blocks[where].index(what[0])
            page.blocks[where][at:at + 1] = what[1]
        else:
            page.blocks[where].append(what[0])

    def meet(self, ours, theirs, note, lane, waits):
        """Whether the merge goes through, and that what comes out is a good page."""
        head = {"id": 118, "title": "The wall behind the shed", "status": "in-progress" if lane else "partly"}
        head.update(dict(note="part 1 on main") if note else {}, **dict(lane="a") if lane else {})
        head.update(dict(waits_for=["owner"]) if waits else {})
        path, files = "wiki/01xx/0118-a.md", []
        base = r.write_head(head) + r.write_blocks(self.BLOCKS)
        for name, edits in (("ours", ours), ("base", ()), ("theirs", theirs)):
            page = r.read_page(path, base)
            for does in edits:
                self.edit(page, does)
            self.write({name: page.text()})
            files.append(os.path.join(self.app, name))
        run = subprocess.run(["git", "merge-file", "-p"] + files, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if run.returncode == 0:
            r.read_page(path, run.stdout.decode("utf-8"))
        return run.returncode == 0

    def test_the_thirteen_meetings(self):
        tick = [("line", "Parts", "- [ ] part 2: two", ["- [x] part 2: two", "  - tests: `b`"])]
        part = tick + [("head", "note", "part 2 on main")]
        hand_over = [("head", "lane", "b")]
        parks, waits = [("head", "parked", "lane-a: 1234567")], [("head", "waits_for", ["147"])]
        limit, answer = [("end", "Limits", "- another (lane c)")], [("line", "Options", "- [ ] option a", ["- [x] option a: yes"])]
        ends = [("head", "status", "done"), ("head", "lane", None)]
        take = lambda lane: [("head", "lane", lane), ("head", "status", "in-progress")]
        any_, no, yes = (0, 1), (0,), (1,)
        for name, ours, theirs, lanes, waiting, merges in (
                ("a part in flight; its lane parks at once", part, parks, yes, any_, True),
                ("a part in flight; its lane waits at once", part, waits, yes, any_, True),
                ("a part in flight; main hands the page over", part, hand_over, yes, any_, True),
                ("a part in flight; the owner answers", part, answer + [("head", "waits_for", None)], any_, yes, True),
                ("the lane waits; main hands the page over", waits, hand_over, yes, any_, True),
                ("the lane parks; main hands the page over", parks, hand_over, yes, any_, True),
                ("the last part in flight; a finder adds a limit", part + ends, limit, any_, any_, True),
                ("a finder adds a limit; the owner answers", limit, answer, any_, any_, True),
                ("two lanes take one free page", take("a"), take("c"), no, any_, False),
                ("the lane ends; main hands the page over", ends, hand_over, yes, any_, False),
                ("two finders add a limit each", limit, [("end", "Limits", "- a third (lane g)")], any_, any_, False),
                ("the lane adds an option; the owner answers the last one", [("end", "Options", "- [ ] option c")],
                 [("line", "Options", "- [ ] option b", ["- [x] option b: no"])], any_, any_, False),
                ("two lanes tick neighbouring parts", tick, [("line", "Parts", "- [ ] part 3: three", ["- [x] part 3: three"])], any_, any_, False)):
            for note, lane, wait in itertools.product(any_, lanes, waiting):
                with self.subTest(name, note=note, lane=lane, waits=wait):
                    self.assertEqual(self.meet(ours, theirs, note, lane, wait), merges)


class SubjectTest(unittest.TestCase):
    def test_the_subjects(self):
        for subject, numbers, keys in (
                ("Todo 21 part 12: x", {21}, ["12"]),
                ("Todo 34 part 3b: y", {34}, ["3b"]),
                ("Todo 40 part b2: the hedge", {40}, ["b2"]),
                ("Todo 61 parts b, b2 and c: x", {61}, ["b", "b2", "c"]),
                ("Todo 13 (app) parts a, c: the lamp", {13}, ["a", "c"]),
                ("todo 2 / 5 / 31-33: the shed", {2, 5, 31, 32, 33}, []),
                ("Todos 7 and 8 part 2: v", {7, 8}, []),
                ("Todo 9: a part of the rule", {9}, []),
                ("Todo 9 part 2/3: u", {9}, ["2"]),
                ("Todo 14 parts 2-5 are painted", {14}, ["2", "3", "4", "5"]),
                ("Todo 14: parts 2-5 are painted", {14}, []),   # behind the colon a subject only talks about parts
                ("Todo 17: waits for 16 part 2", {17}, []),
                ("Todo 21: lane b takes part 6", {21}, []),
                ("Todo 16: the part a visitor sees", {16}, []),
                ("Todo 18 docs (parts 1-2): the pond", {18}, ["1", "2"]),
                ("Todo 19 part 1 (lib): the bell", {19}, ["1"]),
                ("TODO 5: x", {5}, []),
                ("Todo 5 to 7: x", {5, 6, 7}, []),
                ("Todo 1-900: x", {1, 900}, []),
                ("Todo 29, 2030-03-03: x", {29}, []),
                ("Todo 5: twenty-five letters stand in between, part 2", {5}, []),
                ("Todo: together (38)", set(), []),
                ("Wiki: todo 5", set(), [])):
            self.assertEqual(r.subject_names(subject), (numbers, keys), subject)
        commit = r.Commit("a" * 40, "", "Todo 118 part 12: x")
        self.assertEqual([r.names_todo(commit, *x) for x in ((118,), (118, "12"), (118, "1"), (45,))], [True, True, False, False])

    def test_todos_named_in_text(self):
        text = "see todo 5, and todos 7 to 9 / 12 or Todo 163, 2030-03-03; not 77"
        self.assertEqual([(n.numbers, n.written) for n in r.todos_named(text)], [({5}, 1), ({7, 8, 9, 12}, 3), ({163}, 1)])
        for text, numbers in (("the file todo 40 KB long", []), ("todo 118, 300 lines long", [{118}]), ("todos 7 and 8 MB", [{7}]), ("todo 118 blocks todo 209", [{118}, {209}]),
                              ("todo 118 tests it", [{118}])):
            self.assertEqual([n.numbers for n in r.todos_named(text)], numbers, text)   # a measure is no todo, "blocks" may be a verb


def twelve_pages():
    """A small tree with everything the made files look at: 12 pages, two days of decisions, owner.md and documents."""
    long_note = "The first half of a note that is far too long for one line of a list, " * 3
    pages = [
        ("wiki/00xx/0005-shelf.md", page_text(5, "Shelf", status="done", blocks={"Task": ["x"], "Options": [
            "- [ ] A second row of hooks (his-alone since 2030-02-01). Recommended: no.", "- [x] The colour (open since 2030-02-01): blue"]})),
        ("wiki/00xx/0009-a-bench-by-the-wall.md", page_text(9, "A bench by the wall", status="dropped", note="his word of 2030-02-02")),
        ("wiki/01xx/0118-the-wall-behind-the-shed.md", page_text(118, "The wall behind the shed", status="partly", note="part 14 is next", waits_for=["209", "owner"], blocks={
            "Task": ["x"], "Parts": ["- [x] part 1: one", "  - [x] part 9: no part of its own", "- [ ] part 2: two", "- part 3b: [three](0118-p3b-three.md)"]})),
        ("wiki/01xx/0118-p3b-three.md", page_text(118, "Three", status="done", part="3b", owed="a drawing of part 3b")),
        ("wiki/01xx/0118-r1-settings.md", r.write_head({"id": 118, "title": "Settings", "reading": 1}) + r.write_blocks({"Task": ["todo 9 is open"]})),
        ("wiki/01xx/0131-garden-gnomes.md", page_text(131, "Garden gnomes: `hose`", status="in-progress", lane="a", waits_for=["owner"], blocks={"Task": ["x"], "Options": [
            "- [ ] A hat of its own, see [todo 5](../00xx/0005-shelf.md)", "  and the manual (his-alone since 2030-03-03 22:10)", "- [ ] The bell (open since 2030-03-03). Recommended: brass.",
            "- [ ] The picture (sent since 2030-03-04).", "- [ ] a box without its word"]})),
        ("wiki/01xx/0140-long.md", page_text(140, "Long", status="designed", note=long_note.strip())),
        ("wiki/01xx/0141-door.md", page_text(141, "\u6249\u306e\u9375", status="todo", note="\u6249" * 200)),
        ("wiki/02xx/0209-build.md", page_text(209, "Build", owed="the numbers")),
        ("wiki/02xx/0221-the-old-gate.md", page_text(221, "The old gate", status="in-progress", lane="d")),
        ("wiki/02xx/0222-urns.md", page_text(222, "Urns", status="done")),
        ("wiki/100xx/10000-far.md", page_text(10000, "Far")),
    ]
    tree = r.Tree(pages)
    tree["wiki/decisions/2030-03-03.md"] = r.add_entry(r.add_entry("", "decision", "2030-03-03 09:00", "One", "words", "5"), "decision", "2030-03-03 10:00", "Two", "words", "none")
    tree["wiki/decisions/2030-03-04.md"] = r.add_entry("", "decision", "2030-03-04 06:10", "Three, see [todo 5](../00xx/0005-shelf.md)", "words", "221")
    tree["wiki/owner.md"] = "# With the owner, belonging to no todo\n\n- [ ] The paint (his-alone since 2030-03-03).\n- [ ] A green check (owed since 2030-03-03).\n- [x] Old (open since 2030-02-01)\n"
    tree["docs/a.md"] = "# A\n\n## 1. One\n\n```sh\n# no heading\n```\n\n### 1.1 Deeper, [linked](b.md)\n"
    tree["docs/audit/README.md"] = "# The audit\n"
    tree["docs/audit/01-x.md"] = "# A fault\n"
    tree["docs/audit/deep/y.md"] = "# Deeper\n"
    tree["docs/other/z.md"] = "# No README beside it\n"
    tree["docs/INDEX.md"] = "made\n"
    tree["wiki/log/2030-03-03.md"] = r.add_entry("", "round", "2030-03-03 09:00", "closed", "")
    tree["wiki/archive/old.md"] = "old\n"
    return tree


class MadeTest(Folder):
    NOTE = "The first half of a note that is far too long for one line of a list, " * 2
    TODO = [
        "# As of the last pin. For now: scripts/wiki.py open. One todo by its number, done or not: scripts/wiki.py show N.",
        "# open work, most urgent first",
        "",
        "118. [PARTLY; part 14 is next] The wall behind the shed (parts=2/3 waits=209,owner)",
        "131. [IN PROGRESS] Garden gnomes: `hose` (lane=a waits=owner)",
        "140. [DESIGNED; " + NOTE + "The first half ...] Long",
        "141. [TODO; " + "\u6249" * 156 + " ...] \u6249\u306e\u9375",
        "209. [TODO] Build",
        "221. [IN PROGRESS] The old gate (lane=d)",
        "10000. [TODO] Far",
        "",
        "# Done: 0-99: 2 of 2, 100-199: 0 of 4, 200-299: 1 of 3, 10000-10099: 0 of 1"]
    FRONT = [
        "As of the last pin. For now: scripts/wiki.py open. One todo by its number, done or not: scripts/wiki.py show N.",
        "",
        "# Progress",
        "",
        "Where everything is: [how a page is written](@HOWTO.md) \u00b7 [plan](@plan.md) \u00b7 [lanes](@lanes.md) \u00b7 [with the owner](@owner.md) \u00b7 [decisions](@decisions/) "
        "\u00b7 [log](@log/) \u00b7 [old sections](@archive/) \u00b7 the documents: docs/INDEX.md",
        "",
        "## Waits for the owner",
        "",
        "- [5](@00xx/0005-shelf.md) A second row of hooks. Recommended: no.",
        "- [131](@01xx/0131-garden-gnomes.md) A hat of its own, see todo 5 and the manual",
        "- The paint.",
        "- [118](@01xx/0118-the-wall-behind-the-shed.md) The wall behind the shed",
        "",
        "Besides: 2 open, each standing at its recommendation; 1 sent; 3 owed: [all of it](@waiting.md).",
        "",
        "## Newest decisions",
        "",
        "- [2030-03-04 06:10](@decisions/2030-03-04.md) Three, see todo 5",
        "- [2030-03-03 10:00](@decisions/2030-03-03.md) Two",
        "- [2030-03-03 09:00](@decisions/2030-03-03.md) One",
        "",
        "## Documents",
        "",
        "- other: 3",
        "",
        "## Todo status",
        "",
        "todo 3, designed 1, in-progress 2, partly 1, done 2, dropped 1.",
        "",
        "| # | Item | Status | Notes |",
        "|---|---|---|---|",
        "| 118 | [The wall behind the shed](@01xx/0118-the-wall-behind-the-shed.md) | partly (parts=2/3 waits=209,owner) | part 14 is next |",
        "| 131 | [Garden gnomes: `hose`](@01xx/0131-garden-gnomes.md) | in-progress (lane=a waits=owner) |  |",
        "| 140 | [Long](@01xx/0140-long.md) | designed | " + NOTE + "The first half ... |",
        "| 141 | [\u6249\u306e\u9375](@01xx/0141-door.md) | todo | " + "\u6249" * 156 + " ... |",
        "| 209 | [Build](@02xx/0209-build.md) | todo |  |",
        "| 221 | [The old gate](@02xx/0221-the-old-gate.md) | in-progress (lane=d) |  |",
        "| 10000 | [Far](@100xx/10000-far.md) | todo |  |",
        "",
        "## Every todo, by hundred",
        "",
        "| Numbers | Pages | Done | Open |",
        "|---|---|---|---|",
        "| [0 to 99](@00xx/README.md) | 2 | 2 | 0 |",
        "| [100 to 199](@01xx/README.md) | 4 | 0 | 4 |",
        "| [200 to 299](@02xx/README.md) | 3 | 1 | 2 |",
        "| [10000 to 10099](@100xx/README.md) | 1 | 0 | 1 |"]
    WAITING = [
        "As of the last pin. For now: scripts/wiki.py open. One todo by its number, done or not: scripts/wiki.py show N.",
        "",
        "# What waits for the owner, what was sent and what is owed",
        "",
        "It stands under Options of the pages, in `waits_for` and `owed` in their heads, and in [owner.md](owner.md).",
        "",
        "## Only his word moves it",
        "",
        "- [5](00xx/0005-shelf.md) A second row of hooks. Recommended: no.",
        "- [131](01xx/0131-garden-gnomes.md) A hat of its own, see todo 5 and the manual",
        "- The paint.",
        "- [118](01xx/0118-the-wall-behind-the-shed.md) The wall behind the shed",
        "",
        "## Open, each standing at its recommendation",
        "",
        "- [131](01xx/0131-garden-gnomes.md) The bell. Recommended: brass.",
        "- [131](01xx/0131-garden-gnomes.md) a box without its word",
        "",
        "## Sent to him",
        "",
        "- [131](01xx/0131-garden-gnomes.md) The picture.",
        "",
        "## Owed to him",
        "",
        "- [118/3b](01xx/0118-p3b-three.md) a drawing of part 3b",
        "- [209](02xx/0209-build.md) the numbers",
        "- A green check."]
    HUNDRED = [
        "As of the last pin. For now: scripts/wiki.py open. One todo by its number, done or not: scripts/wiki.py show N.",
        "",
        "# Todos 0 to 99",
        "",
        "| # | Item | Status | Notes |",
        "|---|---|---|---|",
        "| 5 | [Shelf](0005-shelf.md) | done |  |",
        "| 9 | [A bench by the wall](0009-a-bench-by-the-wall.md) | dropped | his word of 2030-02-02 |"]
    DOCS = [
        "For the lines of a document: scripts/wiki.py docs NAME.",
        "",
        "# The documents and their headings",
        "",
        "## Other",
        "",
        "- [docs/a.md](a.md)",
        "  - A",
        "    - 1. One",
        "      - 1.1 Deeper, linked",
        "- [docs/audit/README.md](audit/README.md)",
        "  - The audit",
        "- [docs/other/z.md](other/z.md)",
        "  - No README beside it"]

    def test_the_exact_text(self):
        tree = twelve_pages()
        files = r.made_files(tree)
        self.assertEqual(sorted(files), sorted(["todo", "STATUS.md", "docs/INDEX.md", "wiki/README.md", "wiki/waiting.md"] + ["wiki/%sxx/README.md" % c for c in ("00", "01", "02", "100")]))
        self.maxDiff = None
        for path, lines in (("todo", self.TODO), ("STATUS.md", [x.replace("(@", "(wiki/") for x in self.FRONT]), ("wiki/README.md", [x.replace("(@", "(") for x in self.FRONT]),
                            ("wiki/waiting.md", self.WAITING), ("wiki/00xx/README.md", self.HUNDRED), ("docs/INDEX.md", self.DOCS)):
            first, rest = files[path].split("\n", 1)
            self.assertEqual(rest.split("\n"), lines + [""], path)
            self.assertEqual(first, ("# " if path == "todo" else "") + "Made by scripts/wiki.py from the pages under wiki/ (sum %s). Do not edit: write into the page of the todo, "
                             "see wiki/HOWTO.md." % r.hashlib.sha256(rest.encode("utf-8")).hexdigest()[:12])
            self.assertTrue(r.sum_is_right(files[path]))
            self.assertFalse(r.sum_is_right(files[path] + " "))
        self.assertFalse(r.sum_is_right("# a file nobody made\n"))

    def test_two_runs_are_equal_also_with_the_made_files_in_place(self):
        tree = twelve_pages()
        files = r.made_files(tree)
        tree.update(files)
        self.assertEqual(r.made_files(tree), files)
        self.assertEqual(r.made_files(r.Tree(reversed(list(tree.items())))), files)

    def test_every_open_item_is_read_back_through_the_old_anchors(self):
        tree = twelve_pages()
        files, wiki = r.made_files(tree), r.Pages(tree)
        want = {n: p.head["status"] for n, p in wiki.todos.items() if p.head["status"] not in ("done", "dropped")}
        items = [re.match(r"(\d+)\. \[([A-Z ]+)[\];]", line) for line in files["todo"].split("\n") if re.match(r"\d", line)]
        self.assertEqual({int(m.group(1)): m.group(2).lower().replace(" ", "-") for m in items}, want)
        rows = [line.split(" | ") for line in files["STATUS.md"].split("\n") if re.match(r"\| \d+ \|", line)]
        self.assertEqual({int(x[0][2:]): x[2].split(" ")[0] for x in rows}, want)
        self.assertTrue(all(len(x) == 4 for x in rows))
        self.assertFalse({5, 9, 222} & set(want))

    def test_the_ten_newest_decisions(self):
        tree, text = twelve_pages(), ""
        for n in range(12):
            text = r.add_entry(text, "decision", "2030-03-05 10:%02d" % n, "Number %d" % n, "x", "none")
        tree["wiki/decisions/2030-03-05.md"] = text
        front = r.made_files(tree)["STATUS.md"]
        self.assertEqual([int(n) for n in re.findall(r"\) Number (\d+)\n", front)], list(range(11, 1, -1)))
        self.assertNotIn("Three", front.split("## Newest decisions")[1])

    def test_index_prints_the_file_and_writes_nothing(self):
        tree = twelve_pages()
        self.write(tree)
        self.assertEqual(self.run_wiki("index", "todo")[0], r.made_files(tree)["todo"])
        self.assertEqual(self.run_wiki("index", "wiki/../STATUS.md")[0], r.made_files(tree)["STATUS.md"])
        self.assertIn("README.md is no made file; these are: todo, STATUS.md, ", self.run_wiki("index", "README.md", code=1)[1])
        self.assertEqual(dict(r.read_folder(self.app)), dict(tree, **SETTINGS))

    def test_a_page_that_cannot_be_read_stops_it(self):
        tree = twelve_pages()
        tree["wiki/01xx/0131-garden-gnomes.md"] = tree["wiki/01xx/0131-garden-gnomes.md"].replace("lane: a", "lane:  a")
        tree["wiki/02xx/0209-again.md"] = page_text(209)
        with self.assertRaises(r.Stop) as e:
            r.made_files(tree)
        self.assertEqual(str(e.exception), "wiki/01xx/0131-garden-gnomes.md:3: value of lane: ' a' is no word (and 1 more)")
        self.assertEqual(len(r.Pages(tree).problems()), 2)


class PinTest(Folder):
    """`pin`: what it writes, what it keeps, and that a page that cannot be read stops all of it."""

    def setUp(self):
        super().setUp()
        tree = twelve_pages()
        del tree["docs/INDEX.md"]   # it stands there as a file somebody wrote
        self.start(tree, "The pages")
        self.run_wiki("pin")
        self.commit("Pinned")

    def changed(self):
        return self.git("status", "--short").split()[1::2]

    def test_clean(self):
        self.assertTrue(self.run_wiki("pin")[0].startswith("nothing to write"))
        self.assertEqual(self.changed(), [])
        self.assertEqual({p: self.read(p) for p in r.made_files(twelve_pages())}, r.made_files(twelve_pages()))

    def test_late_files_are_written(self):
        self.run_wiki("set", "209", "note", "its design is next")
        os.remove(os.path.join(self.app, "wiki/waiting.md"))
        out, _ = self.run_wiki("pin")
        self.assertTrue(out.startswith("written: todo, STATUS.md, wiki/README.md, wiki/waiting.md, wiki/02xx/README.md\n"), out)
        self.assertNotIn("by hand", out)
        self.assertIn("209. [TODO; its design is next] Build\n", self.read("todo"))
        self.assertTrue(self.run_wiki("pin")[0].startswith("nothing to write"))

    def test_a_change_by_hand_is_kept_and_named_and_the_others_are_written(self):
        mine = self.read("todo").replace("209. [TODO] Build", "209. [DONE 1234567] Build")
        self.commit("Somebody's old script", {"todo": mine})
        self.commit("And again", {"todo": mine + "one more\n"})
        self.run_wiki("set", "209", "note", "its design is next")
        out, _ = self.run_wiki("pin", code=1)
        self.assertIn("todo: changed by hand, not written over\n", out)
        for line in ("-209. [TODO] Build", "+209. [DONE 1234567] Build", "+one more"):
            self.assertIn("\n" + line + "\n", out)
        self.assertNotIn("[TODO] Far", out)   # only what differs, against the last version the script wrote
        self.assertEqual(self.read("todo"), mine + "one more\n")
        self.assertIn("| its design is next |", self.read("STATUS.md"))
        self.assertNotIn("written: todo", out)
        self.assertNotIn("nothing to write", self.run_wiki("pin", code=1)[0])   # false for the one that is kept

    def test_the_way_on_after_a_change_by_hand(self):
        """The change is carried into the page; then the file is as the pages give it, or the command that `pin` prints takes it back."""
        by_hand = {"todo": self.read("todo").replace("209. [TODO] Build", "209. [TODO; by hand] Build")}
        self.commit("Somebody's old script", by_hand)
        out, _ = self.run_wiki("pin", code=1)
        self.assertTrue(out.startswith("written: none; kept: todo\n"), out)
        self.run_wiki("set", "209", "note", "by hand")
        out, _ = self.run_wiki("pin")
        self.assertIn("written: todo, ", out)
        self.assertTrue(self.run_wiki("pin")[0].startswith("nothing to write"))
        self.commit("Carried")
        self.commit("Again", {"todo": self.read("todo") + "a line that stands in no page\n"})
        out, _ = self.run_wiki("pin", code=1)
        command = re.search(r"(?m)^todo: when it stands in its page: (git checkout [0-9a-f]{8} -- todo), then pin again$", out).group(1)
        subprocess.run(command.split(), cwd=self.app, check=True)
        self.run_wiki("pin")

    def test_a_long_change_is_cut(self):
        self.write({"todo": "# old\n" + "a line\n" * 400})
        out, _ = self.run_wiki("pin", code=1)
        self.assertRegex(out, r"\n\(\d+ lines more: git diff [0-9a-f]{8} -- todo\)\n")
        self.assertLess(out.count("a line"), 101)

    def test_a_file_changed_by_hand_is_kept_whole_beside_it(self):
        """Nothing that was typed is lost, also when the screen cuts what is printed: the file lies there under the sum of its content."""
        long = " ".join("word%03d" % n for n in range(100))
        mine = self.read("todo").replace("209. [TODO] Build", "209. [TODO] Build " + long) + "a line\n" * 400
        copy = "todo.by-hand-" + hashlib.sha256(mine.encode("utf-8")).hexdigest()[:8]
        self.write({"todo": mine})
        for _ in range(2):   # the second time it lies there already
            out, _ = self.run_wiki("pin", code=1)
            self.assertIn("+209. [TODO] Build %s\n" % long, out)   # whole lines
            self.assertRegex(out, r"\ntodo: saved whole as %s\ntodo: when it stands in its page: git checkout [0-9a-f]{8} -- todo, then pin again\n" % copy)
            self.assertEqual([f for f in os.listdir(self.app) if "by-hand" in f], [copy])
            self.assertEqual(self.read(copy), mine)
        self.write({copy: "somebody wrote into the copy\n"})   # never over another content
        out, _ = self.run_wiki("pin", code=1)
        longer = re.search(r"\ntodo: saved whole as (.*)\n", out).group(1)
        self.assertTrue(longer.startswith(copy) and longer != copy, longer)
        self.assertEqual((self.read(copy), self.read(longer)), ("somebody wrote into the copy\n", mine))
        self.write({"todo": mine + "more\n"})   # another change has another name
        self.run_wiki("pin", code=1)
        self.assertEqual(len([f for f in os.listdir(self.app) if "by-hand" in f]), 3)

    def test_what_cannot_be_kept_stops_the_pin(self):
        self.run_wiki("set", "209", "note", "its design is next")
        self.write({"todo": self.read("todo") + "by hand\n"})
        before = self.read("STATUS.md")
        with mock.patch.object(r.os, "replace", side_effect=OSError(28, "No space left on device")):
            self.assertRegex(self.run_wiki("pin", code=1)[1], r"^wiki\.py: todo\.by-hand-[0-9a-f]{8} cannot be written: No space left on device\n$")
        self.assertEqual(self.read("STATUS.md"), before)

    def test_words_in_line_1_are_kept_too(self):
        """The sum is of what stands behind line 1; words typed into that line are somebody's as well."""
        mine = self.read("todo").replace("see wiki/HOWTO.md.", "see wiki/HOWTO.md. Ask N about 209.", 1)
        self.write({"todo": mine})
        out, _ = self.run_wiki("pin", code=1)
        self.assertIn("todo: changed by hand, not written over\n", out)
        self.assertRegex(out, r"\n\+# Made by [^\n]* Ask N about 209\.\n")
        self.assertEqual(self.read("todo"), mine)

    def test_a_made_file_that_was_never_right(self):
        self.write({"wiki/05xx/0500-a.md": page_text(500), "wiki/05xx/README.md": "mine\n"})
        out, _ = self.run_wiki("pin", code=1)
        self.assertIn("wiki/05xx/README.md: changed by hand, not written over\nno version of it in git", out)
        self.assertIn("\nwiki/05xx/README.md: when it stands in its page: rm wiki/05xx/README.md, then pin again\n", out)

    def test_a_bad_head_stops_it_before_it_writes(self):
        self.run_wiki("set", "209", "note", "its design is next")
        self.write({"wiki/01xx/0140-long.md": page_text(140).replace("status: todo", "status: 'todo'"), "wiki/02xx/0222-other.md": page_text(222)})
        before = dict(r.read_folder(self.app))
        out, err = self.run_wiki("pin", code=1)
        self.assertIn("wiki/01xx/0140-long.md:2: value of status", out)
        self.assertIn("222 has two pages: wiki/02xx/0222-other.md, wiki/02xx/0222-urns.md", out)
        self.assertEqual(err, "wiki.py: nothing written: 2 pages cannot be read or share a number\n")
        self.assertEqual(dict(r.read_folder(self.app)), before)


class AskTest(Folder):
    """The questions, on the twelve pages."""

    def setUp(self):
        super().setUp()
        self.write(twelve_pages())

    def test_open(self):
        out, _ = self.run_wiki("open")
        self.assertEqual(out.split("\n")[:-1], MadeTest.TODO[3:10])

    def test_what_cannot_be_read_is_named_beside_the_list(self):
        self.write({"wiki/02xx/0209-build.md": "no head\n"})
        for command in ("open", "owner", "parked"):
            out, err = self.run_wiki(command, code=1)
            self.assertEqual(err, "wiki.py: not read: wiki/02xx/0209-build.md:1: no head\n")
        self.assertIn("[his-alone]", self.run_wiki("owner", code=1)[0])

    def test_before_the_start(self):
        self.app = os.path.join(self.top, "empty")
        os.mkdir(self.app)
        self.assertIn("no wiki in ", self.run_wiki("open", code=1)[1])
        self.write(SETTINGS)
        for command in ("open", "owner", "parked", "pin"):
            self.assertIn("no page under wiki/", self.run_wiki(command, code=1)[1])

    def test_owner(self):
        self.assertEqual(self.run_wiki("owner")[0], "5. [his-alone] A second row of hooks. Recommended: no.\n"   # a done page
                         "131. [his-alone] A hat of its own, see todo 5 and the manual\n- [his-alone] The paint.\n118. [waits] The wall behind the shed\n"
                         "Besides: 2 open, each standing at its recommendation; 1 sent; 3 owed\n")
        self.assertEqual(self.run_wiki("owner", "open")[0], "131. [open] The bell. Recommended: brass.\n131. [open] a box without its word\n")
        self.assertEqual(self.run_wiki("owner", "sent")[0], "131. [sent] The picture.\n")
        self.assertEqual(self.run_wiki("owner", "owed")[0], "118/3b. [owed] a drawing of part 3b\n209. [owed] the numbers\n- [owed] A green check.\n")
        self.assertEqual(self.run_wiki("owner", "all")[0].count("\n"), 10)
        self.run_wiki("owner", "mine", code=2)
        self.write({"wiki/owner.md": "- [ ] %s (sent since 2030-03-03).\n" % ("word " * 100)})
        self.assertTrue(all(len(line) <= 200 for line in self.run_wiki("owner", "all")[0].split("\n")))

    def test_a_part_that_waits_for_the_owner(self):
        """`owner` names it and `decide` shows its line, as they do for a head. A head that waits speaks for all of its parts, a closed page waits for nobody."""
        waits = lambda: re.findall(r"(?m)^(\S+)\. \[waits\]", self.run_wiki("owner")[0])
        self.run_wiki("part", "209", "7", "--add", "try: a new test", "--waits", "owner,118")
        self.run_wiki("part", "209", "8", "--add", "the rest", "--waits", "118")
        self.run_wiki("part", "118", "9", "--add", "of the page that waits itself", "--waits", "owner")
        self.assertIn("\n209/7. [waits] try: a new test\n", self.run_wiki("owner")[0])
        self.assertEqual(waits(), ["118", "209/7"])
        path = self.run_wiki("path", "209")[0].strip()
        lines = ["%s:%d: %s\n" % (path, n, line) for n, line in enumerate(self.read(path).split("\n"), 1) if " \u00b7 waits: " in line]
        self.assertEqual(len(lines), 2)
        self.assertTrue(self.run_wiki("decide", "A new test", "--at", "2030-03-04 09:15", "--todos", "209", text="> ok\n")[0].endswith("".join(lines)))
        self.run_wiki("part", "209", "8", "--done")
        self.assertNotIn(lines[1], self.run_wiki("decide", "Another", "--at", "2030-03-04 09:16", "--todos", "209", text="> ok\n")[0])
        self.run_wiki("set", "209", "status", "dropped", "note", "by his word")
        self.assertEqual(waits(), ["118"])

    def test_parked(self):
        """Work that lies elsewhere, all of it or that of one lane: what the lane holds, and what lies on its branch or in its folder."""
        self.run_wiki("set", "118/3b", "parked", "lanes/b/drawings/door.patch")
        self.run_wiki("set", "140", "parked", "branch lane-c: 5b0e7d21", "lane", "a")
        self.run_wiki("set", "141", "parked", "branch lane-cellar")   # not of lane c
        door, long, key = "118/3b. [done] Three: lanes/b/drawings/door.patch", "140. [designed] Long (lane=a): branch lane-c: 5b0e7d21", "141. [todo] \u6249\u306e\u9375: branch lane-cellar"
        asked = lambda *lane: self.run_wiki("parked", *lane)[0].split("\n")[:-1]
        self.assertEqual(asked(), [door, long, key])
        for lane, want in (("a", [long]), ("b", [door]), ("C", [long]), ("d", [])):   # large and small letters are the same
            self.assertEqual(asked("--lane", lane), want, lane)
        self.run_wiki("set", "140", "parked", "lane b: branch b-hinges; lane c: branch c-paint", "lane", "")
        self.run_wiki("set", "141", "parked", "lanes/d/notes/from-lane-a/a.txt, the list of lane a")   # it lies with lane d, and only speaks of the other
        for lane, want in (("b", ["118/3b", "140"]), ("c", ["140"]), ("d", ["141"]), ("a", [])):
            self.assertEqual([x.split(". ")[0] for x in asked("--lane", lane)], want, lane)
        self.run_wiki("set", "141", "parked", "branch parked/lane-a-2 5b0e7d21, not tried yet")   # as a script that parks a branch prints it
        self.assertEqual([x.split(". ")[0] for x in asked("--lane", "a")], ["141"])

    def test_decisions(self):
        day25, day26 = "wiki/decisions/2030-03-03.md", "wiki/decisions/2030-03-04.md"
        one, two = day25 + ":3: ## [2030-03-03 09:00] decision | One\n", day25 + ":9: ## [2030-03-03 10:00] decision | Two\n"
        three = day26 + ":3: ## [2030-03-04 06:10] decision | Three, see [todo 5](../00xx/0005-shelf.md)\n"
        self.assertEqual(self.run_wiki("decisions")[0], one + two + three)
        self.assertEqual(self.run_wiki("decisions", "--last", "2")[0], "(1 older ones: --last 3)\n" + two + three)
        self.assertEqual(self.run_wiki("decisions", "--todo", "5")[0], one + three)
        self.assertEqual(self.run_wiki("decisions", "--todo", "221")[0], three + "\nTodos: 221.\n\nwords\n")   # a single one is printed whole
        self.assertEqual(self.run_wiki("decisions", "--todo", "5", "--grep", "ONE")[0], one + "\nTodos: 5.\n\nwords\n")
        self.assertEqual(self.run_wiki("decisions", "--todo", "77", code=1)[1], "wiki.py: no decision fits\n")
        self.run_wiki("decisions", "--grep", "(", code=2)

    def test_a_number_in_text(self):
        def find(text, number=118):
            return [words for s in r.spans(text, fences=True) for words, _ in r.find_number(s, number).values()]
        for text in ("todo 118", "Todos 7, 118", "todos 116 to 131", "Todos: 5, 118.", "a broken todo\n 118 here"):
            self.assertEqual(find(text), [True], text)
        for text in ("the mend of 118", "(118)", "118, 119", "118/b", "118."):
            self.assertEqual(find(text), [False], text)
        for text in ("Chat 118", "message 118", "1.118", "118.5", "4:118", "12:118", "2030-118-1", "docs/118", "a118b", "`118af01`", "#118", "118 %", "118%", "118 MB", "118 tests", "118 runs", "1,118", "118,000"):
            self.assertEqual(find(text), [], text)
        self.assertEqual(r.find_number(r.spans("one\n two todo 118\n three\n four 118", 10)[0], 118), {11: (True, 8), 13: (False, 28)})

    def test_refs(self):
        self.write({"wiki/archive/handover-a.txt": "x\nlane a holds 118\n", "wiki/begin/table.tsv": "118\tfirst\ttodo 9\n8\tof 118\tx\n",
                    "wiki/01xx/0140-long.md": page_text(140, blocks={"Task": ["word " * 100 + "todo 118 " + "word " * 100, "```text", "row 118", "```"]}), "wiki/HOWTO.md": "todo 118\n"})
        self.assertEqual(self.run_wiki("show", "9", "--refs")[0], "wiki/01xx/0118-r1-settings.md:9: todo 9 is open\nwiki/begin/table.tsv:1: first\ttodo 9\n")
        lines = self.run_wiki("show", "118", "--refs")[0].split("\n")
        self.assertRegex(lines[0], r"^wiki/01xx/0140-long\.md:9: \.\.\. .*todo 118 .* \.\.\.$")
        self.assertLess(len(lines[0]), 240)
        self.assertEqual(lines[1:], ["", "by number only:", "wiki/01xx/0140-long.md:11: row 118", "wiki/archive/handover-a.txt:2: lane a holds 118",
                                     "wiki/begin/table.tsv:2: of 118\tx", ""])
        self.assertIn("\nnamed elsewhere: 4 lines (show 118 --refs)\n", self.run_wiki("show", "118")[0])
        self.assertEqual(self.run_wiki("show", "10000", "--refs")[0], "named nowhere else\n")

    def test_a_small_number_is_only_counted(self):
        self.write({"wiki/plan.md": "5 of them, 5 again\nand todo 5\nof 5\n"})
        out, _ = self.run_wiki("show", "5", "--refs")
        self.assertIn("wiki/plan.md:2: and todo 5\n", out)
        self.assertTrue(out.endswith("\nby number only: 2 lines, see them with: scripts/wiki.py show 5 --refs --all\n"), out)
        self.assertIn("\nby number only:\nwiki/plan.md:1: 5 of them, 5 again\nwiki/plan.md:3: of 5\n", self.run_wiki("show", "5", "--refs", "--all")[0])
        self.run_wiki("show", "5", "--all", code=2)

    def test_docs(self):
        out, _ = self.run_wiki("docs")
        self.assertEqual([line.split() for line in out.split("\n")[:-1]][0], [str(len(twelve_pages()["docs/a.md"])), "docs/a.md"])
        self.assertEqual(self.run_wiki("docs", "a")[0], "docs/a.md\n    1 # A\n    3 ## 1. One\n    9 ### 1.1 Deeper, [linked](b.md)\n")   # the whole name goes before a part of one
        out, err = self.run_wiki("docs", "AUDIT", code=1)
        self.assertEqual((out.count("\n"), err), (3, "wiki.py: 3 documents have AUDIT in their path\n"))
        self.assertEqual(self.run_wiki("docs", "nothing", code=1)[1], "wiki.py: no documents have nothing in their path\n")

    def test_decide(self):
        out, _ = self.run_wiki("decide", "The bell stays", "--at", "2030-03-04 09:15", "--todos", "131, 118", text="> brass\n")
        path = "wiki/decisions/2030-03-04.md"
        self.assertTrue(self.read(path).endswith("\n\n## [2030-03-04 09:15] decision | The bell stays\n\nTodos: 131, 118.\n\n> brass\n"))
        self.assertTrue(out.startswith(path + ":9: ## [2030-03-04 09:15] decision | The bell stays\nwiki/01xx/0131-garden-gnomes.md: waits_for: owner\n"), out)
        self.assertIn("wiki/01xx/0131-garden-gnomes.md:17: - [ ] The bell (open since 2030-03-03). Recommended: brass.\n", out)
        self.assertIn("wiki/01xx/0118-the-wall-behind-the-shed.md: waits_for: 209, owner\n", out)
        self.assertEqual(self.read("wiki/01xx/0131-garden-gnomes.md").split("\n")[16], "- [ ] The bell (open since 2030-03-03). Recommended: brass.")
        self.run_wiki("decide", "Earlier", "--at", "2030-03-04 06:01", "--todos", "none", text="> ok")   # a time before the last entry
        self.assertTrue(self.read(path).endswith("## [2030-03-04 09:15] decision | Earlier\n\nTodos: none.\n\n(said at 06:01)\n\n> ok\n"))   # his words stay a quote
        before = self.read(path)
        self.assertIn("no page 999", self.run_wiki("decide", "x", "--at", "2030-03-04 10:00", "--todos", "118,999", code=1)[1])
        self.run_wiki("decide", "x", "--at", "2030-03-04", "--todos", "none", code=1)
        self.run_wiki("decide", "x", "--at", "2030-03-04 10:00", "--todos", "all", code=2)
        self.assertEqual(self.read(path), before)

    @unittest.skipUnless(hasattr(time, "tzset"), "no tzset on Windows")
    def test_log(self):
        with mock.patch.object(r, "now", lambda: "2030-03-04 06:45"):
            self.assertEqual(self.run_wiki("log", "round", "begun: the fence is next")[0], "wiki/log/2030-03-04.md:3: ## [2030-03-04 06:45] round | begun: the fence is next\n")
            self.run_wiki("log", "lane", "b started", text="with the hinges")
        self.assertEqual(self.read("wiki/log/2030-03-04.md"), "# Log of 2030-03-04\n\n## [2030-03-04 06:45] round | begun: the fence is next\n\n"
                         "## [2030-03-04 06:45] lane | b started\n\nwith the hinges\n")
        self.run_wiki("log", "pin", "x", code=2)
        self.assertEqual(r.check_stamp(r.now()), r.now())
        with mock.patch.dict(os.environ, {"TZ": "America/Los_Angeles"}):
            time.tzset()
            try:   # +02 wherever the machine stands
                ahead = datetime.datetime.strptime(r.now(), "%Y-%m-%d %H:%M") - datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
            finally:
                del os.environ["TZ"]
                time.tzset()
        self.assertEqual(round(ahead.total_seconds() / 3600), 2)


class Started(Folder):
    """An app after its start, with a lib and a site beside it, each a clone with its own origin, everything pushed. It is made
    once a class and copied for each test; the origins are named by relative paths, so that the copy uses its own."""
    P7, P118, P3, READING = "wiki/00xx/0007-clock.md", "wiki/01xx/0118-the-wall.md", "wiki/01xx/0118-p3-three.md", "wiki/01xx/0118-r1-settings.md"
    P209, P221, DAY, LOG = "wiki/02xx/0209-build.md", "wiki/02xx/0221-fences.md", "wiki/decisions/2030-03-03.md", "wiki/log/2030-03-04.md"
    FIRST = {}   # its settings came with the start
    OLD_TODO = "old\n"   # as it was before the start
    OLD_7 = ["First sentence here. It was slow; now fast \u00b7 done. Fast. Fast.", "  (A) an indented line with todo 5"]

    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory(prefix="project-wiki-")
        cls.addClassCleanup(holder.cleanup)
        cls.model = os.path.join(holder.name, "model")
        os.mkdir(cls.model)
        clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        with mock.patch.dict(os.environ, dict(clean, **GIT_ENV), clear=True):
            cls.build()

    @classmethod
    def build(cls):
        repos = {name: os.path.join(cls.model, name) for name in ("app", "lib", "site")}
        for name, repo in repos.items():
            r.git(cls.model, "init", "-q", "--bare", "-b", "main", os.path.join(cls.model, name + ".git"))
            r.git(cls.model, "init", "-q", "-b", "main", repo)
            r.git(repo, "remote", "add", "origin", "../%s.git" % name)

        def commit(name, subject, files=None):
            r.write_files(repos[name], files or {})
            r.git(repos[name], "add", "-A")
            r.git(repos[name], "commit", "-q", "--allow-empty", "-m", subject)
            return r.git(repos[name], "rev-parse", "--short=8", "HEAD").strip()

        with mock.patch.dict(os.environ, {"GIT_AUTHOR_DATE": "2030-02-24T09:00:00+02:00", "GIT_COMMITTER_DATE": "2030-02-24T09:00:00+02:00"}):
            early = commit("lib", "Todo 118 (app): an early mend")
            commit("lib", "Todo 77 (app) part 1: older than the wiki")
            cls.pin_hash = commit("site", "Pin a pair")
            commit("app", "The old files", {"todo": cls.OLD_TODO, "STATUS.md": "old\n", "app/a.py": "code\n", "docs/a.md": "# A\n\n## 7. The gate\n\n### 7.5 Its latch\n"})
            one = commit("app", "Todo 118 part 1: one")
            cls.source = r.git(repos["app"], "rev-parse", "HEAD").strip()
        commit("app", "Todo 221 part 2: the gate is hung", cls.pages(one, early))
        for repo in repos.values():
            r.git(repo, "push", "-q", "-u", "origin", "main")

    @classmethod
    def pages(cls, one, early):
        block = ["```text", "todo marker: [DONE]", "row status: done", "```"]
        tree = r.Tree({
            "wiki/00xx/0005-shelf.md": page_text(5, "Shelf", status="done", layout="migrated", blocks={"Task": ["Hooks."], "Before the migration": block}),
            cls.P7: page_text(7, "Clock", status="partly", layout="migrated", blocks={"Task": cls.OLD_7, "Record": ["Built: Fast."], "Before the migration": block}),
            cls.P118: page_text(118, "The wall", status="partly", waits_for=["209", "owner", "7/b"], blocks={"Task": ["x"], "Parts": [
                "- [x] part 1: one", "- [x] part 2: two \u00b7 commits: `%s`" % early, "- part 3: [three](0118-p3-three.md)", "- [ ] part 4: four"],
                "Options": ["- [ ] The bell (open since 2030-03-03). Recommended: brass."], "Readings": ["- [reading 1: settings](0118-r1-settings.md)"]}),
            cls.P3: page_text(118, "three", part="3", status="in-progress", lane="b", blocks={"Task": ["y"]}),
            cls.READING: r.write_head({"id": 118, "title": "settings", "reading": 1}) + r.write_blocks({"Record": ["`abcdef99` and todo 999"]}),
            cls.P209: page_text(209, "Build", binds=["docs/a.md 7.5"], parked="branch lane-c: 5b0e7d21", blocks={"Task": ["See `%s` and [118](../01xx/0118-the-wall.md), docs/a.md." % one]}),
            cls.P221: page_text(221, "Fences", status="in-progress", lane="d"),
            cls.DAY: r.add_entry(r.add_entry("", "decision", "2030-03-03 08:00", "One", "words of todo 5", "5"), "decision", "2030-03-03 09:00", "Two", "words", "none"),
            cls.LOG: r.add_entry("", "note", "2030-03-04 09:00", "The start", ""),
            "wiki/plan.md": "# The plan\n\n1. [todo 209](02xx/0209-build.md): build, after 118 (pin `%s`)\n" % cls.pin_hash,
            "wiki/lanes.md": "# The lanes\n\n## Lane d\n\n- held: 221\n", "wiki/owner.md": "# With the owner\n\n- [ ] The paint (his-alone since 2030-03-03).\n",
            "wiki/HOWTO.md": "# How\n\nSee [the plan](plan.md) and `[a](b.md)`.\n", "wiki/archive/old.md": "`1234abc` of todo 999\n",
            r.S.start: '{"source":"%s","largest":221}\n' % cls.source, "docs/a.md": "# A\n\n## 7. The gate\n\n### 7.5 Its latch\n", **SETTINGS})
        tree.update(r.made_files(tree))
        return tree

    def setUp(self):
        super().setUp()
        os.rmdir(self.app)
        shutil.copytree(self.model, self.top, dirs_exist_ok=True)
        self.lib, site = os.path.join(self.top, "lib"), os.path.join(self.top, "site")
        os.environ["SITE_DIR"] = site
        self.today = mock.patch.dict(os.environ, {"GIT_COMMITTER_DATE": "2030-03-04T10:00:00+02:00"})
        self.today.start()
        self.addCleanup(self.today.stop)

    def edit(self, path, old, new, root=None):
        """`path` with one text for another; not committed."""
        text = self.read(path, root)
        self.assertIn(old, text)
        self.write({path: text.replace(old, new, 1)}, root)

    def check(self, *args, code=0):
        """The lines of `check`: (the findings, the others)."""
        lines = self.run_wiki("check", *args, code=code)[0].split("\n")[:-1]
        return [x for x in lines if re.match(r"[EW]\d", x)], [x for x in lines if not re.match(r"[EW]\d", x)]

    def typed(self, line, code=0, root=None):
        """One line as somebody types it in the work tree -> all that it said. No copy of the tool lies there: the one that is tested works in its place."""
        for path in re.findall(r"python3 (\S+) subject", line):
            self.assertEqual(os.path.normpath(os.path.join(root or self.app, path)), os.path.join(self.app, *r.S.tool.split("/")))
            line = line.replace("python3 %s subject" % path, "%s %s --root %s subject" % tuple(p.replace(os.sep, "/") for p in (sys.executable, SCRIPT, self.app)))
        run = subprocess.run(["sh", "-c", line], cwd=root or self.app, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        said = run.stdout.decode("utf-8")
        self.assertEqual(run.returncode, code, "%s: %s" % (line, said))
        return said

    def follow(self, hint):
        """Does what the first half of the way out of an E2 says: each `git mv`, the new value in the heads, the new names in the links."""
        key, value = re.search(r"`(id|part|reading): (\w+)` in ", hint).groups()
        for old, new in re.findall(r"git mv (\S+) (\S+?)[,;]", hint):
            self.git("mv", old, new)
            self.write({new: re.sub(r"(?m)^%s: .*$" % key, "%s: %s" % (key, value), self.read(new), count=1)})
            name, now = os.path.basename(old), os.path.basename(new)
            self.write({path: text.replace(name, now) for path, text in r.read_folder(self.app).items() if name in text})

    def put(self, hint):
        """Does what its second half says, each command as it is printed, those of the lib in its work tree. -> what it asked for."""
        own, asked = re.search(r"a commit of its own that begins `(Todo [^`]*: )`", hint), []
        for root, half in zip((self.app, self.lib), hint.split("in the lib's work tree")):
            commands = re.findall(r"git rebase \S+ -x \"[^\"]*\"|git commit --amend --no-edit|(?<!\")python3 \S+ subject [\w/,]+ [\w/,]+", half)
            for command in (["git add -A"] + (["git commit -m %s" % shlex.quote(own.group(1) + "its own number")] if own else []) if root == self.app else []) + commands:
                self.typed(command, root=root)
            asked += commands
        return own.group(1) if own else asked[0]

    def only_here(self, root=None):
        """The start of the hash of a new commit. One of digits alone, or of letters alone, is none for the check: then the next one."""
        some = (self.commit("Wiki: x %d" % n, root=root)[:8] for n in range(20))
        return next(h for h in some if re.search(r"\d", h) and re.search("[a-f]", h))

    def only(self, start, *inside, code=None):
        """Commits what lies here (under a subject that names no todo) and demands exactly one finding: it begins with `start`."""
        self.commit("Wiki: a change")
        found, _ = self.check(code=(1 if start[0] == "E" else 0) if code is None else code)
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith(start), found)
        for text in inside:
            self.assertIn(text, found[0])


class CheckTest(Started):
    """For each check a tree that is wrong in one way: that check finds it, and no other does."""

    def none(self, subject="Wiki: a change", files=None):
        self.commit(subject, files)
        self.assertEqual(self.check()[0], [])

    def test_a_clean_tree_gives_no_line(self):
        self.assertEqual(self.run_wiki("check"), ("check: 0 errors, 0 warnings; brings nothing\n", ""))
        self.assertRegex(self.run_wiki("check", "--pin")[0], r"^check --pin: 0 errors, 0 warnings since the start [0-9a-f]{8}\n$")

    def test_before_the_start(self):
        self.git("checkout", "-q", "HEAD~1")
        self.assertIn("no wiki in ", self.run_wiki("check", code=1)[1])
        self.write(SETTINGS)
        self.assertEqual(self.run_wiki("check"), ("check: no pages yet\n", ""))

    def test_the_start_file_is_gone(self):
        """Without it nothing is checked: that is an error, never "no pages yet", also at a pin. What the finding says leads to the end."""
        self.git("rm", "-q", r.S.start)
        gone = self.commit("Wiki: tidied", {self.P209: self.read(self.P209).replace("See ", "Tidied. See ")})
        for args in ((), ("--pin",)):
            found, others = self.check(*args, code=1)
            self.assertEqual(len(found), 1, found)
            self.assertTrue(found[0].startswith("E15 %s: it is gone, and without it nothing can be checked" % r.S.start), found)
            self.assertIn("commit %s took it away" % gone[:8], found[0])
            self.assertRegex(others[-1], "^check%s: 1 error; nothing else was looked at$" % (" --pin" if args else ""))
        back = re.search(r"git checkout [0-9a-f]{8} -- \S+start\.json", found[0]).group().split()
        self.git(*back[1:])
        self.git("commit", "-q", "--amend", "--no-edit")   # into the same commit, as it says
        self.assertEqual(self.check(), ([], ["check: 0 errors, 0 warnings; brings 1 commit, 1 page, 0 files of code: this push needs no turn"]))
        self.git("reset", "-q", "--hard", "origin/main")
        self.git("revert", "--no-edit", "HEAD")   # the whole start is the way back, and no fault
        self.write(dict(SETTINGS, **{".git/info/exclude": "/wiki/settings.json\n"}))   # they went along, and without them no command runs
        self.assertEqual(self.check(), ([], ["check: no pages yet"]))
        for path in ("todo", self.LOG):   # less than the whole is one: a made file, or any file of the wiki, is left
            self.git("checkout", "-q", "origin/main", "--", path)
            self.commit("Wiki: %s is back" % path)
            self.assertEqual(len(self.check(code=1)[0]), 1)
            self.git("reset", "-q", "--hard", "HEAD~1")

    def test_what_happened_while_the_start_file_was_gone(self):
        """A later commit put it back: the start is still the commit on top of its `source`, so all that was done in between is named."""
        self.git("rm", "-q", r.S.start, "wiki/00xx/0005-shelf.md")
        gone = self.commit("Wiki: tidied")
        self.edit(self.DAY, "words of todo 5\n", "")
        self.commit("Wiki: shorter")
        self.assertEqual(len(self.check(code=1)[0]), 1)
        self.git("checkout", "-q", "HEAD~2", "--", r.S.start)
        self.commit("Wiki: the start-file is back")
        mine = "E15 %s: commit %s changes what is never changed" % (r.S.start, gone[:8])
        for args in ((), ("--pin",)):
            found, _ = self.check(*args, code=1)
            self.assertIn("E13 wiki/00xx/0005-shelf.md: the page is gone, or has another name", found)
            self.assertEqual(len([f for f in found if re.match("E15 %s: commit \\w+ takes 1 lines out" % self.DAY, f)]), 1, found)
            self.assertEqual(len([f for f in found if f.startswith(mine)]), 1, found)

    def test_a_start_file_that_was_put_back_is_let_pass_with_a_reason(self):
        self.git("rm", "-q", r.S.start)
        self.commit("Wiki: tidied")
        self.git("checkout", "-q", "HEAD~1", "--", r.S.start)
        self.commit("Wiki: the start-file is back")
        found, _ = self.check(code=1)
        line = re.search(r"(15 [0-9a-f]{8} )<why>", found[0]).group(1) + "tidied by mistake, back in the next commit\n"
        self.commit("Wiki: let pass", {r.S.allow: line})
        self.assertEqual((self.check()[0], self.check("--pin")[0]), ([], []))
        self.git("push", "-q", "origin", "main")
        self.git("rm", "-q", r.S.allow)
        self.commit("Wiki: without the line")
        self.assertEqual(self.check()[0], [])   # on main now, and no fault of this push
        self.assertEqual(len(self.check("--pin", code=1)[0]), 1)   # but a pin asks for a word on it

    def test_the_start_is_the_commit_on_top_of_its_source(self):
        start = self.git("rev-parse", "HEAD").strip()
        self.assertEqual(r.start_commit(r.place_of(self.app))[0], start)
        self.git("checkout", "-q", "HEAD~1")
        self.commit("Another commit in between")
        self.git("cherry-pick", start)   # the same files, and not on top of the commit they were made from
        for args in ((), ("--pin",)):
            found, _ = self.check(*args, code=1)
            self.assertEqual(found, ["E15 %s: no commit brought it on top of the commit it names as `source`, and without the start nothing can be checked" % r.S.start])
        self.assertIn("no commit brought", self.run_wiki("sortcheck", "7", code=1)[1])
        shallow = os.path.join(self.top, "shallow")   # where the parents are missing nobody can say so
        r.git(self.top, "clone", "-q", "--depth", "1", pathlib.Path(self.app).as_uri(), shallow)
        self.app = shallow
        self.assertTrue(self.check()[1][0].startswith("not checked here: shallow clone"))
        self.git("rm", "-q", r.S.start)
        self.commit("Wiki: tidied")
        self.assertEqual(len(self.check(code=1)[0]), 1)   # but that it is gone can be seen here too

    def test_1_a_page_that_cannot_be_read(self):
        self.edit(self.P209, '"Build"', "'Build'")
        self.only("E1 %s:4: value of title" % self.P209)   # and todo 209, which others name, still has a page

    def test_1_a_page_where_nobody_reads_it(self):
        self.write({"wiki/2xx/0223-a.md": page_text(223)})
        self.only("E1 wiki/2xx/0223-a.md: ")

    def test_1_the_end_of_a_file_and_the_marks_of_a_conflict(self):
        for path in (self.P209, self.READING, self.DAY, "wiki/plan.md"):
            for change in (lambda text: text[:-1], lambda text: text + "\n"):
                with self.subTest(path):
                    self.commit("Wiki: x", {path: change(self.read(path))})
                    self.assertIn("E1 %s: the file does not end in exactly one newline" % path, self.check(code=1)[0])
                    self.git("reset", "-q", "--hard", "origin/main")
        self.write({self.P209: self.read(self.P209) + "\n## Limits\n\n<<<<<<< HEAD\n- a\n=======\n- b\n>>>>>>> 1234abc (x)\n\n```text\n<<<<<<< lane-a\n <<<<<<< an example\n```\n"})
        self.commit("Wiki: y")
        self.assertEqual(self.check(code=1)[0], ["E1 %s:%d: a mark of a conflict: %s" % (self.P209, n, mark) for n, mark in ((15, "<<<<<<< HEAD"), (19, ">>>>>>> 1234abc (x)"), (22, "<<<<<<< lane-a"))])

    def test_1_marks_of_a_conflict_wherever_somebody_writes(self):
        """In a fence, in a page that cannot be read, in a day's file; a reading and what is history hold what others wrote."""
        for path in (self.P221, self.LOG, "wiki/HOWTO.md"):
            with self.subTest(path):
                self.write({path: self.read(path) + "\n```\n||||||| 1234abc\n```\n"})
                self.only("E1 %s:" % path, "a mark of a conflict: ||||||| 1234abc")
                self.git("reset", "-q", "--hard", "origin/main")
        self.edit(self.P221, "The task.", "```\n<<<<<<< HEAD\n```")
        self.edit(self.P221, "status: in-progress", "status: progress")
        self.commit("Wiki: x")
        self.assertEqual([f.split(": ")[1] for f in self.check(code=1)[0]], ["value of status", "a mark of a conflict"])
        self.git("reset", "-q", "--hard", "origin/main")
        marks = "```text\n<<<<<<< HEAD\n```\n"
        self.write({"wiki/archive/more.md": marks, "wiki/01xx/0118-r2-merge.md": r.write_head({"id": 118, "title": "merge", "reading": 2}) + r.write_blocks({"Record": marks.split("\n")[:-1]})})
        self.edit(self.P118, "(0118-r1-settings.md)", "(0118-r1-settings.md)\n- [reading 2: merge](0118-r2-merge.md)")
        self.none()

    def test_2_two_pages_of_one_number(self):
        self.write({"wiki/02xx/0209-other.md": page_text(209)})
        self.only("E2 wiki/02xx/0209-other.md: 209 has two pages: wiki/02xx/0209-build.md, ")

    def test_2_two_pages_of_one_part(self):
        self.write({"wiki/01xx/0118-p3-other.md": page_text(118, part="3")})
        self.commit("Wiki: a change")
        found, _ = self.check(code=1)
        self.assertEqual([f[:3] for f in found], ["E2 ", "E20"])   # and no line links to it
        self.assertTrue(found[0].startswith("E2 wiki/01xx/0118-p3-other.md: 118/3 has two pages"), found)
        self.assertIn("; wiki/01xx/0118-p3-other.md is not on main yet", found[0])

    def test_the_example_of_the_how_to(self):
        """Whoever copies the page in wiki/HOWTO.md has made no mistake with it."""
        example = howto_text().split("```\n")[1].replace("**Owner, ", "**Owner, Chat ")
        self.commit("Todo 12 part 1: an example", {
            "wiki/00xx/0012-a-second-lock-for-the-garden-door.md": example, "docs/doors-design.md": "# Doors\n\n## 7. The door\n",
            "wiki/00xx/0008-a-gate.md": page_text(8, "A gate"),   # the page that part 3 waits for
            "wiki/decisions/2030-03-04.md": r.add_entry("", "decision", "2030-03-04 10:20", "A second lock", "His words.", "12")})
        self.assertEqual(self.check()[0], [])

    def test_a_part_b2(self):
        """A part may have such a key: it is listed, waited for, ticked by the commit that says it, and gets a page."""
        self.run_wiki("part", "118", "b2", "--add", "the other side", "--waits", "owner")
        self.run_wiki("set", "209", "waits_for", "118/b2")
        self.none()
        self.run_wiki("part", "118", "b2", "--done")
        self.commit("Todo 118 part b2: the other side")
        self.assertEqual(self.check()[0], ["W12 %s:5: waits for 118/b2, which is done" % self.P209])
        self.assertEqual(self.run_wiki("part", "118", "b2", "--page")[0].split("\n")[1], "wiki/01xx/0118-pb2-the-other-side.md")
        self.commit("Wiki: its page")
        self.assertEqual(len(self.check()[0]), 1)
        self.assertEqual([r.next_key(keys) for keys in (["1", "3b"], ["a", "b2"], ["a", "z2"])], ["4", "c", "1"])

    @needs_sh
    def test_2_the_way_out_of_two_pages_of_one_number(self):
        """A todo with ticked parts, a part page and a reading, asked by the owner, whose number somebody else has pushed: every step the finding
        names, by the commands it prints, and nothing is left, also at the pin."""
        theirs = {"wiki/02xx/0222-theirs.md": page_text(222, "Theirs", blocks={"Task": ["No words of the owner: x."]})}
        ours = {"wiki/02xx/0222-a-lock.md": page_text(222, "A lock", status="partly", asked="2030-03-04 08:20", blocks={
                    "Task": ["**Owner, Chat 2030-03-04 08:20**", "> a lock"], "Parts": ["- [x] part 1: one", "- [x] part 2: two", "- part 3: [three](0222-p3-three.md)"],
                    "Readings": ["- [reading 1: r](0222-r1-a.md)"]}),
                "wiki/02xx/0222-p3-three.md": page_text(222, "three", part="3", blocks={"Task": ["No words of the owner: part 3 of [todo 222](0222-a-lock.md)."]}),
                "wiki/02xx/0222-r1-a.md": r.write_head({"id": 222, "title": "r", "reading": 1}) + r.write_blocks({"Record": ["x"]}),
                "wiki/decisions/2030-03-04.md": r.add_entry("", "decision", "2030-03-04 08:20", "A lock", "[todo 222](../02xx/0222-a-lock.md)", "222")}
        self.commit("Todo 222: theirs", theirs)
        self.git("push", "-q", "origin", "main")
        self.commit("Todo 222 part 1: a lock\n\nWhat was built.\n\nCo-Authored-By: a helper", ours)
        self.commit("Todo 118: page: also of this push", {self.P118: self.read(self.P118).replace("four", "four, and more")})
        self.commit("Todo 222 part 2: code", {"app/b.py": "code\n"})
        found, _ = self.check(code=1)
        self.assertEqual([f[:3] for f in found], ["E2 "], found)
        self.follow(found[0])
        self.assertIn("a commit of this push that says `Todo 222` for it gets the new number too: git rebase origin/main -x ", found[0])
        self.assertIn("where `todo 222` means it (also in wiki/decisions/2030-03-04.md)", found[0])
        self.edit("wiki/decisions/2030-03-04.md", "Todos: 222.", "Todos: 223.")
        self.edit("wiki/decisions/2030-03-04.md", "[todo 222]", "[todo 223]")
        self.edit("wiki/02xx/0223-p3-three.md", "[todo 222]", "[todo 223]")
        self.assertEqual(self.put(found[0]), "Todo 223 parts 1, 2: ")
        self.assertEqual(self.check()[0], [])
        self.assertEqual(self.git("log", "--format=%s", "origin/main..HEAD").split("\n")[:-1],
                         ["Todo 223 parts 1, 2: its own number", "Todo 223 part 2: code", "Todo 118: page: also of this push", "Todo 223 part 1: a lock"])
        self.assertIn("What was built.\n\nCo-Authored-By: a helper\n", self.git("log", "-1", "--format=%B", "HEAD~3"))
        self.assertEqual(r.Pages(r.read_folder(self.app)).problems(), [])
        self.assertEqual(self.run_wiki("path", "223/3")[0], "wiki/02xx/0223-p3-three.md\n")
        self.git("push", "-q", "origin", "main")
        self.assertEqual(self.check("--pin")[0], [])   # neither the old names nor the lines of the decisions that said 222
        for number, commits in ((222, 1), (223, 3)):
            self.assertEqual(self.run_wiki("show", str(number), "--head")[0].count("\napp "), commits)

    @needs_sh
    def test_2_the_commit_that_made_the_page_was_about_another_todo(self):
        """It keeps its subject: another number there would take the part away from the commit that built it."""
        self.commit("Todo 222: theirs", {"wiki/02xx/0222-theirs.md": page_text(222, "Theirs", blocks={"Task": ["No words of the owner: x."]})})
        self.git("push", "-q", "origin", "main")
        self.edit(self.P118, "- [ ] part 4", "- [x] part 4")
        self.commit("Todo 118 part 4: four, and a fault beside it", {"wiki/02xx/0222-a-lock.md": page_text(222, "A lock", blocks={"Task": ["No words of the owner: found by lane a beside todo 118."]})})
        hint, = self.check(code=1)[0]
        self.follow(hint)
        self.assertEqual(self.put(hint), "git commit --amend --no-edit")
        self.assertEqual((self.check()[0], self.git("log", "-1", "--format=%s")), ([], "Todo 118 part 4: four, and a fault beside it\n"))

    @needs_sh
    def test_2_the_message_of_the_commit_keeps_all_but_the_number(self):
        """The last commit made the page and gets the new number: another todo that it names, a part that is not ticked and its body stay."""
        for subject, parts, now in (
                ("Todos 118 and 222: a lock, 222 of them", [], "Todos 118 and 223: a lock, 222 of them"),
                ("Todo 222 part 2: a lock: its key", ["- [ ] part 2: the key"], "Todo 223 part 2: a lock: its key"),
                ("todo 222 wiki (lane a's reading): a lock", ["- [ ] part 2: the key"], "todo 223 wiki (lane a's reading): a lock"),
                ("Todo 222: a lock", ["- [x] part 1: one", "- [ ] part 2: the key"], "Todo 223 part 1: a lock")):   # nobody else says that part 1 is done
            with self.subTest(subject):
                self.commit("Todo 222: theirs", {"wiki/02xx/0222-theirs.md": page_text(222, "Theirs", blocks={"Task": ["No words of the owner: x."]})})
                self.git("push", "-q", "-f", "origin", "main")
                self.edit(self.P118, "four", "four, and more")
                blocks = {"Task": ["No words of the owner: x."], "Parts": parts, "Limits": ["- None yet."]}
                self.commit(subject + "\n\nWhat was built.\n\nCo-Authored-By: a helper", {"wiki/02xx/0222-a-lock.md": page_text(222, "A lock", blocks={k: v for k, v in blocks.items() if v}, status="designed")})
                hint = next(f for f in self.check(code=1)[0] if f.startswith("E2 "))
                self.follow(hint)
                self.put(hint)
                self.assertEqual(self.git("log", "-1", "--format=%B"), now + "\n\nWhat was built.\n\nCo-Authored-By: a helper\n\n")
                self.assertEqual([f for f in self.check()[0] if f[0] == "E"], [])
                self.git("reset", "-q", "--hard", "HEAD~2")

    @needs_sh
    def test_2_the_way_out_of_two_pages_of_one_part_and_of_one_reading(self):
        """The other one takes the next free key of the same todo; its `id` stays."""
        reading = r.write_head({"id": 118, "title": "the lock", "reading": 1}) + r.write_blocks({"Record": ["x"]})
        part = ("wiki/01xx/0118-p3-other.md", page_text(118, "other", part="3", status="done", blocks={"Task": ["x"], "Limits": ["None known."]}), "(0118-p3-three.md)",
                "- part 3: [other](0118-p3-other.md)")
        for subject, (path, text, block, line), new in (
                ("Todo 118: another", part, ("- part 5: [other](0118-p5-other.md)", "wiki/01xx/0118-p5-other.md", "python3 scripts/wiki.py subject 118 118/5")),
                ("Todo 118 part 3: another", part, ("- part 5: [other](0118-p5-other.md)", "wiki/01xx/0118-p5-other.md", "python3 scripts/wiki.py subject 118/3 118/5")),
                ("Todo 118: another", ("wiki/01xx/0118-r1-the-lock.md", reading, "(0118-r1-settings.md)", "- [reading 1: the lock](0118-r1-the-lock.md), frost: ok"),
                 ("- [reading 2: the lock](0118-r2-the-lock.md), frost: ok", "wiki/01xx/0118-r2-the-lock.md", "git commit --amend --no-edit"))):
            with self.subTest(path, subject=subject):
                self.write({path: text})
                if "-r1-" in path:   # two lines of one part cannot be read; two of one reading can
                    self.edit(self.P118, block, block + "\n" + line)
                self.commit(subject)
                hint = next(f for f in self.check(code=1)[0] if f.startswith("E2 "))
                if "-p3-" in path:
                    self.edit(self.P118, block, block + "\n" + new[0])
                    self.assertIn("its line under Parts: %s" % new[0], hint)
                else:
                    self.edit(self.P118, "[reading 1: the lock]", "[reading 2: the lock]")
                    self.assertIn("its line under Readings: - [reading 2: the lock](0118-r2-the-lock.md)", hint)
                self.follow(hint)
                self.assertEqual(self.put(hint), new[2])
                self.assertEqual(self.git("log", "-1", "--format=%s"), "Todo 118%s: another\n" % (" part 5" if "-p3-" in path else ""))
                self.assertEqual(self.check()[0], [])
                self.assertIn(new[0], self.read(self.P118))
                self.assertEqual(r.read_page(new[1], self.read(new[1])).head["id"], 118)
                self.git("reset", "-q", "--hard", "origin/main")

    def test_5_a_hash_on_no_main(self):
        self.edit(self.P209, "See ", "`abcdef12` was it. See ")
        self.only("E5 %s:11: `abcdef12`" % self.P209)

    def test_5_a_hash_that_is_only_here(self):
        mine = self.only_here()
        self.edit(self.P209, "See ", "`%s` `1234567` `abcdefa` See " % mine)   # the last two have no letter or no digit
        self.only("E5 %s:11: `%s`" % (self.P209, mine))

    def test_5_without_the_site(self):
        os.environ["SITE_DIR"] = os.path.join(self.top, "gone")
        self.edit(self.P209, "See ", "`abcdef12` See ")
        self.only("W5 %s:11: `abcdef12`: not checked here: no site (set SITE_DIR)" % self.P209)

    def test_5_a_hash_that_is_only_here_without_the_site(self):
        os.environ["SITE_DIR"] = os.path.join(self.top, "gone")
        for root in (self.app, self.lib):
            with self.subTest(root):
                mine = self.only_here(root)
                self.edit(self.P209, "See ", "`%s` See " % mine)
                self.only("E5 %s:11: `%s`" % (self.P209, mine))   # no site is needed to know that it lies on no main
                self.git("reset", "-q", "--hard", "origin/main")

    def test_5_a_commit_that_a_rebase_renamed(self):
        """It still lies in the repository under its old name: the finding says the new one, when only one commit on main has its subject."""
        for root in (self.app, self.lib):
            with self.subTest(root):
                old = self.commit("Todo 209: the bridge", root=root)
                self.git("commit", "-q", "--amend", "--allow-empty", "--no-edit", "--date", "2030-03-04T11:00:00+02:00", root=root)
                new = self.git("rev-parse", "HEAD", root=root).strip()
                self.assertNotEqual(old, new)
                self.git("push", "-q", "origin", "main", root=root)
                self.edit(self.P209, "See ", "`%s` and `abcdef12` See " % old[:9])
                self.commit("Wiki: x")
                self.assertEqual(self.check(code=1)[0], ["E5 %s:11: `%s` is a commit on no main; the same subject is on main as %s" % (self.P209, old[:9], new[:8]),
                                                         "E5 %s:11: `abcdef12` is a commit on no main (of another project? no backticks, or a line in %s)" % (self.P209, r.S.allow)])
                if root == self.lib:   # a second one with that subject: nobody can say which of them it is
                    self.commit("Todo 209: the bridge", root=root)
                    self.git("push", "-q", "origin", "main", root=root)
                    self.assertEqual(self.check(code=1)[0][0], "E5 %s:11: `%s` is a commit on no main (of another project? no backticks, or a line in %s)" % (self.P209, old[:9], r.S.allow))
                self.git("reset", "-q", "--hard", "HEAD~1")

    def test_6_a_ticked_part_without_a_commit(self):
        self.edit(self.P118, "- [ ] part 4", "- [x] part 4")
        self.only('E6 %s:17: part 4 is ticked and no commit says "part 4"' % self.P118)

    def test_6_a_part_page_that_is_done_without_a_commit(self):
        self.edit(self.P3, "status: in-progress\nlane: b\n", "status: done\n")
        self.only('E6 %s:2: part 3 is done and no commit says "part 3"' % self.P3)

    def test_6_its_line_names_a_commit_of_another_todo(self):
        self.edit(self.P118, "- [ ] part 4: four", "- [x] part 4: four \u00b7 commits: `%s`" % r.git(self.lib, "rev-parse", "HEAD").strip()[:9])
        self.only("E6 %s:17: part 4 is ticked" % self.P118)

    def test_6_a_commit_that_is_only_here_is_enough_and_one_on_another_branch_is_not(self):
        self.edit(self.P118, "- [ ] part 4", "- [x] part 4")
        self.git("checkout", "-q", "-b", "other")
        self.commit("Todo 118 part 4: four")
        self.assertEqual(self.check()[0], [])
        self.git("checkout", "-q", "main")
        self.edit(self.P118, "- [ ] part 4", "- [x] part 4")
        self.only("E6 ")

    def test_6_a_commit_of_the_lib_beside_it_is_enough(self):
        self.commit("Todo 118 (app) part 4: four", root=self.lib)
        self.edit(self.P118, "- [ ] part 4", "- [x] part 4")
        self.none()

    def test_6_a_commit_whose_part_is_not_ticked(self):
        mine = self.commit("Todo 118 part 4: four", {self.P118: self.read(self.P118) + "\n## See also\n\n- [7](../00xx/0007-clock.md)\n"})
        self.assertEqual(self.check()[0], ["W6 %s: app %s says part 4, which is not ticked" % (self.P118, mine[:8])])

    def test_6_a_commit_that_only_talks_about_a_part(self):
        self.edit(self.P118, "partly", "in-progress\nlane: a")
        self.none("Todo 118: lane a begins with part 4")
        self.edit(self.P118, "- [ ] part 4", "- [x] part 4")
        self.only("E6 %s:18: part 4 is ticked" % self.P118)

    def test_6_the_way_out_of_a_ticked_part(self):
        """Both ways that the finding names lead to the end: the subject of a commit of this push, or a commit that is on main already."""
        self.commit("Todo 118: four, with its code", {"app/b.py": "code\n"})
        self.git("push", "-q", "origin", "main")
        landed = self.git("rev-parse", "HEAD").strip()[:9]
        self.edit(self.P118, "- [ ] part 4", "- [x] part 4")
        self.commit("Todo 118: ticked")
        hint = self.check(code=1)[0][0]
        subject = re.search(r"a commit of this push that begins `(Todo 118 part 4: )`", hint).group(1)
        self.git("commit", "-q", "--amend", "-m", subject + "ticked")
        self.assertEqual(self.check()[0], [])
        self.git("commit", "-q", "--amend", "-m", "Todo 118: ticked")
        command = re.search(r"\((?:.*)(part 118 4 --done --commits) H", hint).group(1)
        self.run_wiki(*command.split(), landed)
        self.commit("Todo 118: with the hash")
        self.assertEqual(self.check()[0], [])

    def test_6_a_commit_of_the_lib_whose_part_is_not_listed(self):
        mine = self.commit("Todo 118 (app) part 9: nine", root=self.lib)
        self.only("W6 %s: lib %s says part 9, which is not listed" % (self.P118, mine[:8]))

    def test_6_what_another_lane_pushed_since_is_not_ours(self):
        other = self.other_clone()
        self.commit("Todo 118 part 4: four", {"app/b.py": "code\n"}, root=other)
        self.git("push", "-q", "origin", "main", root=other)
        self.git("fetch", "-q", "origin")
        self.none()
        self.git("rebase", "-q", "origin/main")
        self.assertEqual(self.check(), ([], ["old, not listed: check 6: 1", "check: 0 errors, 0 warnings; brings 1 commit, 0 pages, 0 files of code: this push needs no turn"]))

    def other_clone(self):
        other = os.path.join(self.top, "other")
        r.git(self.top, "clone", "-q", os.path.join(self.top, "app.git"), other)
        return other

    def test_8_names(self):
        for path, old, new, start in (
                (self.P209, "See ", "[gone](../01xx/0119-x.md) See ", "E8 %s:11: the link ../01xx/0119-x.md points at nothing" % self.P209),
                (self.P209, "0118-the-wall.md)", "0118-the-wall.md#parts)", "E8 %s:11: the link ../01xx/0118-the-wall.md#parts has a #" % self.P209),
                (self.P209, "See ", "todos 5, 6 and 7. See ", "E8 %s:11: todo 6 has no page" % self.P209),
                (self.P209, "docs/a.md 7.5", "docs/a.md 7.6", "E8 %s:5: binds: docs/a.md has no heading 7.6" % self.P209),
                (self.P209, "docs/a.md 7.5", "docs/b.md", "E8 %s:5: binds: docs/b.md does not exist" % self.P209),
                (self.P209, ", docs/a.md.", ", docs/b.md.", "W8 %s:11: docs/b.md does not exist" % self.P209),
                (self.DAY, "words\n", "words\n on todo\n 999\n", "E8 %s:14: todo 999" % self.DAY),
                (self.DAY, "Todos: 5.", "Todos: 5, 6.", None),
                ("wiki/HOWTO.md", "(plan.md)", "(plans.md)", "E8 wiki/HOWTO.md:3: the link plans.md")):
            with self.subTest(new):
                self.edit(path, old, new)
                if start:
                    self.only(start)
                else:   # a line of a day's file that is changed is a finding of its own
                    self.commit("Wiki: a change")
                    self.assertEqual([f.split(" ")[0] for f in self.check(code=1)[0]], ["E8", "E15"])
                self.git("reset", "-q", "--hard", "origin/main")

    def test_8_what_is_no_link(self):
        self.edit(self.P209, "See ", "[a](https://example.invalid/x#y) `[b](c.md)` [d](../../docs/a.md#7-the-gate) [e](../decisions/) lib/docs/z.md See ")
        self.none()

    def test_9_a_new_page_says_who_asked(self):
        path = "wiki/02xx/0222-new.md"
        asked = dict(asked="2030-03-04 08:20")
        for blocks, head, why in (
                (["Something."], {}, "neither `asked`"),
                (["**Owner, Chat 2030-03-04 08:21**", "> make it"], asked, "no line **Owner, Chat 2030-03-04 08:20**"),
                (["**Owner, Chat 2030-03-04 08:20**", "make it"], asked, "none of his words"),
                (["**Owner, Chat 2030-03-04 08:20**", "> \u03ac\u03bd\u03bf\u03b9\u03be\u03b5"], asked, "Translation"),
                (["**Owner, Chat 2030-03-04 08:20**", "> \u03ac\u03bd\u03bf\u03b9\u03be\u03b5", "", 'Translation: "make it"'], asked, None),
                (["**Owner, Chat 2030-03-04 08:20**", "> make it"], asked, None),
                (["No words of the owner: found by lane a."], {}, None)):
            with self.subTest(why):
                self.write({path: page_text(222, "new", blocks={"Task": blocks}, **head), "wiki/decisions/2030-03-04.md": r.add_entry("", "decision", "2030-03-04 08:20", "new", "", "222")})
                if why:
                    self.only("E9 %s:" % path, why)
                else:
                    self.none()

    def test_9_a_page_he_asked_for_stands_in_the_decisions(self):
        """`new` was killed between its two files; the finding names the command that writes the other one."""
        with self.killed_after(1), mock.patch.object(r, "fetch_branch", lambda repo: True):
            self.run_wiki("new", "A lock", "--asked", "2030-03-04 08:20", text="> a lock")
        path = "wiki/02xx/0222-a-lock.md"
        self.only("E9 %s:5: asked, and wiki/decisions/2030-03-04.md has no entry that names todo 222" % path)
        words = shlex.split(re.search(r"\(scripts/wiki\.py (decide .*)\)$", self.check(code=1)[0][0]).group(1))
        self.commit("Wiki: another day", {"wiki/decisions/2030-03-03.md": self.read(self.DAY) + "\n## [2030-03-03 23:00] decision | of 222\n\nTodos: 222.\n"})
        self.assertEqual(len(self.check(code=1)[0]), 1)   # the day he asked is the one that counts
        self.run_wiki(*words)
        self.none()

    def test_9_an_entry_that_a_fence_hides_is_a_fault_of_the_push(self):
        """The page and its entry stand on main, and the push hides the entry: the older tree is asked with the whole of the day's file, although no
        other finding names that file."""
        path, day = "wiki/02xx/0222-a-lock.md", "wiki/decisions/2030-03-04.md"
        asked = {"Task": ["**Owner, Chat 2030-03-04 08:20**", "> a lock"]}
        self.commit("Todo 222: page: a lock", {path: page_text(222, "A lock", blocks=asked, asked="2030-03-04 08:20"), day: r.add_entry("", "decision", "2030-03-04 08:20", "A lock", "", "222")})
        self.git("push", "-q", "origin", "main")
        self.assertEqual(self.check()[0], [])
        self.edit(day, "## [", "```text\n## [")
        self.commit("Wiki: a change")
        self.assertEqual([x.split(" (")[0] for x in self.check(code=1)[0]], [
            "E9 %s:5: asked, and %s has no entry that names todo 222" % (path, day), "E15 %s:3: a fence that is never closed: nobody reads an entry behind it" % day])

    def test_10_a_long_page(self):
        self.edit(self.P209, "See ", "word " * 1600 + "See ")
        self.only("W10 %s: longer than 8000 bytes (8" % self.P209)

    def test_10_the_plan(self):
        self.write({"wiki/plan.md": "word " * 1601 + "\n"})
        self.only("W10 wiki/plan.md: ")

    def test_11_the_status(self):
        limits = self.read(self.P221) + "\n## Limits\n\nNone known.\n"
        for path, text, why in (
                (self.P221, self.read(self.P221).replace("lane: d\n", ""), "in-progress, and it has no lane"),
                (self.P221, self.read(self.P221).replace("in-progress\nlane: d", "done"), "done, and it has no ## Limits"),
                (self.P221, limits.replace("in-progress\nlane: d", "done").replace("\n\nNone known.\n", "\n"), "done, and it has no ## Limits"),
                (self.P221, limits.replace("in-progress", "done"), "done, and it has `lane`"),
                (self.P221, limits.replace("in-progress\nlane: d", "done").replace('title: "Fences"\n', 'title: "Fences"\nparked: "x"\n'), "done, and it has `parked`"),
                (self.P221, self.read(self.P221).replace("in-progress\nlane: d", "dropped"), "dropped, and it has no note"),
                (self.P118, self.read(self.P118).replace("status: partly", "status: todo"), "todo, and part 1, 2 is ticked"),
                (self.P221, limits.replace("in-progress\nlane: d", "done").replace("## Limits", "## Parts\n\n- [ ] part 1: x\n\n## Limits"), "done, and part 1 is open")):
            with self.subTest(why):
                self.write({path: text})
                self.only("E11 %s:2: %s" % (path, why))
                self.git("reset", "-q", "--hard", "origin/main")
        self.none(files={self.P221: limits.replace("in-progress\nlane: d", "done")})

    def test_12_what_is_waited_for(self):
        for new, start in (("999", "E12 %s:5: waits for 999: no page has that number"), ("118/9", "E12 %s:5: waits for 118/9: 118 has no part 9"), ("him", "E12 %s:5: waits for him: neither"),
                           ("5", "W12 %s:5: waits for 5, which is done"), ("118/1", "W12 %s:5: waits for 118/1, which is done")):
            with self.subTest(new):
                self.run_wiki("set", "209", "waits_for", new)
                self.only(start % self.P209)
        self.run_wiki("set", "209", "waits_for", "owner, 118/4, 221/3")   # 221 has no Parts: its parts are not written down yet
        self.none()

    def test_12_what_a_part_waits_for(self):
        """The line of an open part is read as the head is."""
        hint = " (name a part it lists, or list this one: scripts/wiki.py part 118 9 --add TITLE)"
        for new, start in (("999", "E12 %s: part 5 waits for 999: no page has that number"), ("118/9", "E12 %s: part 5 waits for 118/9: 118 has no part 9" + hint), ("him", "E12 %s: part 5 waits for him: neither"),
                           ("5", "W12 %s: part 5 waits for 5, which is done"), ("118/1", "W12 %s: part 5 waits for 118/1, which is done")):
            with self.subTest(new):
                place = self.run_wiki("part", "118", "5", "--add", "five", "--waits", new)[0].split(": ")[0]   # the page and the line of the part
                self.only(start % place)
                self.git("reset", "-q", "--hard", "HEAD~1")
        self.run_wiki("part", "118", "5", "--add", "five", "--waits", "owner,209")
        self.none()

    def test_12_what_is_dropped_is_not_told_as_done(self):
        for label in ("221", "118/3"):
            self.run_wiki("set", label, "status", "dropped", "note", "by his word")
        self.run_wiki("set", "209", "waits_for", "221, 118/3")
        self.commit("Wiki: a change")
        self.assertEqual(self.check()[0], ["W12 %s:5: waits for %s, which is dropped" % (self.P209, word) for word in ("221", "118/3")])

    def test_12_the_first_part_of_a_page_that_another_one_waits_for(self):
        """209 waits for a part of 221, which lists none, and that is let pass. Whoever then lists another part there is told and not stopped: he did not touch
        209. The same in a page that he writes himself is his error."""
        self.run_wiki("set", "209", "waits_for", "221/3")
        self.none()
        self.git("push", "-q", "origin", "main")
        self.run_wiki("part", "221", "1", "--add", "one")
        hint = "scripts/wiki.py part 221 3 --add TITLE"
        self.only("W12 %s:5: waits for 221/3: 221 has no part 3 (name a part it lists, or list this one: %s)" % (self.P209, hint))
        self.run_wiki(*hint.split(" ")[1:])
        self.none()
        self.run_wiki("set", "209", "waits_for", "221/4")
        self.only("E12 %s:5: waits for 221/4: 221 has no part 4" % self.P209)

    def test_12_what_is_parked_has_landed(self):
        self.run_wiki("set", "209", "parked", "branch parked/lane-c %s, the hinges" % self.git("rev-parse", "origin/main~1")[:9])
        self.only("W12 %s:6: parked names " % self.P209)

    def test_13_a_page_of_the_start_is_renamed(self):
        self.git("mv", self.P221, "wiki/02xx/0221-the-fences.md")
        self.only("E13 %s: " % self.P221)

    def test_13_a_page_that_came_later_is_gone(self):
        self.commit("Wiki: 222", {"wiki/02xx/0222-new.md": page_text(222, blocks={"Task": ["No words of the owner: x."]})})
        self.git("push", "-q", "origin", "main")
        self.git("rm", "-q", "wiki/02xx/0222-new.md")
        self.only("E13 wiki/02xx/0222-new.md: ")

    def test_13_what_never_was_on_main_is_not_missing(self):
        one, two = "wiki/02xx/0222-reading-1.md", "wiki/02xx/0222-other.md"
        self.commit("Wiki: 222", {one: page_text(222, blocks={"Task": ["No words of the owner: x."]})})
        self.git("mv", one, two)
        self.none()
        self.git("rm", "-q", two)
        self.none()

    def test_14_a_made_file_changed_by_hand(self):
        self.edit("todo", "Build", "Make")
        self.only("E14 todo:1: ")

    def test_14_a_made_file_that_is_gone(self):
        for path in ("STATUS.md", "docs/INDEX.md", "wiki/01xx/README.md"):
            with self.subTest(path):
                self.git("rm", "-q", path)
                self.only("E14 %s: it is gone (scripts/wiki.py pin)" % path)
                self.git("reset", "-q", "--hard", "origin/main")

    def test_14_a_late_made_file_is_none(self):
        self.run_wiki("set", "209", "note", "later")
        self.none()

    def test_15_only_added_to(self):
        for path, old, new, start in (
                (self.DAY, "words\n", "other words\n", "E15 %s: commit " % self.DAY),
                (self.LOG, "The start", "A start", "E15 %s: commit " % self.LOG),
                ("wiki/archive/old.md", "of", "off", "E15 wiki/archive/old.md: commit "),
                (self.READING, "and", "nor", "E15 %s: commit " % self.READING),
                (r.S.start, "221}", "221 }", "E15 wiki/begin/start.json: commit ")):
            with self.subTest(path):
                self.edit(path, old, new)
                self.only(start)
                self.commit("Wiki: and back", {path: self.read(path).replace(new, old, 1)})
                self.assertEqual(self.check()[0], [])   # not pushed yet: the push as a whole changes nothing
                self.git("push", "-q", "origin", "main")
                found, _ = self.check("--pin", code=int(path == r.S.start))   # a pin fails only for what all the others are counted from
                self.assertEqual(len([f for f in found if path in f]), 2)   # on main both are named: the end alone would hide them
                self.assertEqual(self.check()[0], [])

    def test_15_a_slip_mended_before_the_push(self):
        page = "wiki/02xx/0209-r1-x.md"
        reading = r.write_head({"id": 209, "title": "x", "reading": 1}) + r.write_blocks({"Record": ["a wrog word"]})
        self.commit("Wiki: a rule", {self.LOG: self.read(self.LOG) + "\n## [2030-03-04 09:30] rule | a wrog word\n", page: reading,
                                        self.P209: self.read(self.P209) + "\n## Readings\n\n- [reading 1: x](0209-r1-x.md): ok\n"})
        self.none(files={self.LOG: self.read(self.LOG).replace("wrog", "wrong"), page: reading.replace("wrog", "wrong")})
        self.edit(self.LOG, "The start", "A start")   # and what stood on main is still asked for
        mine = self.commit("Wiki: more")
        self.assertIn("E15 %s: commit %s takes 1 lines out" % (self.LOG, mine[:8]), self.check(code=1)[0])

    def test_15_two_commits_do_not_hide_a_change(self):
        """What one commit takes out and the next puts back with something new beside it is a change of the push."""
        old, page = "wiki/archive/old.md", self.READING
        one, two = self.read(old), self.read(page)
        self.commit("Wiki: one", {old: one.replace("of todo", "of no todo"), page: two.replace("and todo", "or todo")})
        self.commit("Wiki: two", {old: one + "a new sentence\n", page: two + "\na new sentence\n"})
        found, _ = self.check(code=1)
        hashes = self.git("log", "-2", "--format=%h", "--abbrev=8").split()
        self.assertEqual(sorted(found), sorted("E15 %s: commit %s changes what is never changed" % (path, h) for path in (old, page) for h in hashes))
        self.assertEqual(sorted(self.check("--pin")[0]), sorted(found))

    def test_15_a_merge_does_not_hide_a_change(self):
        """What a merge commit itself takes out: of both sides, and of the one side whose lines were not kept."""
        self.commit("Wiki: theirs", {self.DAY: self.read(self.DAY) + "\n## [2030-03-03 10:00] decision | Three\n\nTodos: none.\n",
                                        "wiki/02xx/0222-new.md": page_text(222, blocks={"Task": ["No words of the owner: x."]})})
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", "lane", "HEAD~1")
        self.commit("Wiki: ours", {self.LOG: self.read(self.LOG) + "\n## [2030-03-04 10:00] note | more\n", "wiki/archive/new.md": "x\n"})
        self.git("merge", "-q", "--no-ff", "-m", "Merge main", "origin/main")
        self.assertEqual(self.check()[0], [])   # a merge that keeps both sides changes nothing
        self.edit(self.DAY, "words of todo 5\n", "")
        self.edit("wiki/archive/old.md", "of", "off")
        self.git("add", "-A")
        self.git("commit", "-q", "--amend", "--no-edit")
        merge = self.git("rev-parse", "HEAD")[:8]
        self.assertEqual(self.check(code=1)[0], ["E15 wiki/archive/old.md: commit %s changes what is never changed" % merge, "E15 %s: commit %s takes 1 lines out" % (self.DAY, merge)])
        self.git("reset", "-q", "--hard", "HEAD~1")
        self.git("merge", "-q", "-s", "ours", "-m", "Merge main, and keep only ours", "origin/main")
        merge = self.git("rev-parse", "HEAD")[:8]
        lost = ["E13 wiki/02xx/0222-new.md: the page is gone, or has another name", "E15 %s: commit %s takes 4 lines out" % (self.DAY, merge)]
        self.assertEqual(self.check(code=1)[0], lost)
        self.git("push", "-q", "origin", "lane:main")   # nobody ran it: a pin still names both
        self.assertEqual(self.check("--pin")[0], lost)

    def test_15_what_was_only_added_is_told_so(self):
        """Without --minimal git takes a shorter way through this long file and says that 41 lines went, although each of them is still there."""
        dice, path = random.Random(0), "wiki/log/2030-03-05.md"
        lines = [dice.choice(("", "> ok", "words", "Todos: none.", "> no", "line %d" % n)) + "\n" for n in range(1000)]
        self.commit("Wiki: x", {path: "".join(line for line in lines if dice.random() < .3)})
        self.commit("Wiki: y", {path: "".join(lines)})
        self.assertEqual([(c.path, c.taken) for c in r.changes(self.app, "diff", "HEAD~1", "HEAD")], [(path, 0)])

    def test_15_the_head_lines(self):
        for path, line, start in ((self.DAY, "## [2030-03-03 10:00] note | x", "no head line of decisions/: ## [2030-03-03 10:00] note | x"), (self.LOG, "## [2030-03-04 10:00] pin | x", "no head line of log/"),
                                  (self.DAY, "## Three", "no head line of decisions/: ## Three"), (self.DAY, "## [2030-03-04 10:00] decision | x", "no head line"),
                                  (self.LOG, "## [2030-03-04 25:00] note | x", "no head line"), (self.LOG, "## [2030-03-04 08:59] note | x", "the time goes back: 2030-03-04 08:59 behind 2030-03-04 09:00")):
            with self.subTest(line):
                self.write({path: self.read(path) + "\n" + line + "\n"})
                self.only("E15 %s:" % path, start)
                self.git("reset", "-q", "--hard", "origin/main")

    def test_17_the_plan_names_what_has_a_page(self):
        for new in ("after 117", "after todo 117"):
            self.edit("wiki/plan.md", "after 118", new)
            self.only("E17 wiki/plan.md:3: 117 has no page")
            self.git("reset", "-q", "--hard", "origin/main")
        self.edit("wiki/plan.md", "after 118", "after 118: 300 MB, 99 of them, docs/117, 2030-03-03, box `4242`, todo 118, 300 lines long")
        self.none()

    def test_17_the_number_of_a_list_is_no_todo(self):
        self.write({"wiki/plan.md": "# The plan\n\n" + "".join("%d. todo 209: build\n" % n for n in range(1, 241))})
        self.none()
        self.edit("wiki/plan.md", "240. ", "240. 999 of them: ")
        self.only("E17 wiki/plan.md:242: 999 has no page")

    def test_17_a_finished_todo_still_has_a_place(self):
        """Told at a pin only: main writes the plan. A todo that a line only names has no place there."""
        self.edit("wiki/plan.md", "after 118", "after todo 5")
        self.edit("wiki/plan.md", "`)\n", "`)\n2. [todo 5](00xx/0005-shelf.md): hooks\n3. [todo 118](01xx/0118-the-wall.md) part 4\n4. [todo 5](00xx/0005-shelf.md) part 2:\n more of them\n")
        self.none()
        self.assertEqual(self.check("--pin")[0], ["W17 wiki/plan.md:%d: todo 5 is done and still has a place" % n for n in (4, 6)])

    def test_18_a_page_that_lost_text_before_it_was_sorted(self):
        """It still says `layout: migrated`. What is only added asks nothing."""
        self.edit(self.P7, "Built: Fast.\n", "Built: Fast.\n\nBuilt later.\n\n## Limits\n\n- slow in the rain\n")
        self.none()
        self.edit(self.P7, "It was slow; ", "")
        self.only("E18 %s: old text is missing" % self.P7, "sortcheck 7", ": 1 pieces")

    def test_18_a_sorted_page_that_lost_text(self):
        self.edit(self.P7, "layout: migrated\n", "")
        self.none()
        self.edit(self.P7, "It was slow; ", "")
        self.only("E18 %s: old text is missing" % self.P7, "sortcheck 7", ": 1 pieces")

    def test_18_a_dated_correction_goes_behind_the_end_of_its_sentence(self):
        """As wiki/HOWTO.md says it: inside the sentence it cuts the old text in two, and the last line of `sortcheck` says where it goes."""
        self.assertIn("A sentence that is no longer true stays; a dated correction goes behind it.", TwoClonesTest.howto("A page over 8,000 bytes"))
        self.edit(self.P7, "First sentence here.", "First sentence (2030-03-04, lane a: it is the second) here.")
        self.only("E18 %s: old text is missing" % self.P7, ": 1 pieces")
        self.assertIn("; a correction goes behind the end of its sentence\n", self.run_wiki("sortcheck", "7", code=1)[0])
        self.edit(self.P7, "First sentence (2030-03-04, lane a: it is the second) here.", "First sentence here. (2030-03-04, lane a: it is the second.)")
        self.none()

    def test_19_code_without_its_page(self):
        mine = self.commit("Todo 209: the code", {"app/b.py": "code\n"})
        found, others = self.check(code=1)
        self.assertEqual(found, ["E19 %s: no commit of this push changes the page of todo 209: %s Todo 209: the code (write into that page, or name only your own "
                                 "todo in the subject)" % (self.P209, mine[:8])])
        self.assertEqual(others, ["check: 1 error, 0 warnings; brings 1 commit, 0 pages, 1 file of code: this push needs the turn"])
        self.edit(self.P209, "See ", "Built. See ")
        self.none("Todo 209: its page")
        self.assertEqual(self.check()[1], ["check: 0 errors, 0 warnings; brings 2 commits, 1 page, 1 file of code: this push needs the turn"])

    def test_19_a_part_page_is_enough_and_documents_ask_nothing(self):
        self.edit(self.P3, "y\n", "y, built\n")
        self.none("Todo 118: a part", {"app/b.py": "code\n"})
        self.none("Todo 209: a design", {"docs/b.md": "# B\n", "CHANGELOG.md": "x\n", "NOTES.md": "x\n"})
        self.assertIn(" 1 file of code", self.check()[1][-1])   # that of the first commit

    @needs_sh
    def test_19_the_commit_that_makes_a_page_says_its_number(self):
        """A number that was typed before `new` had printed it. The command of the finding puts the right one into every commit of the push and keeps the rest."""
        lamp = {"wiki/02xx/0223-a-lamp.md": page_text(223, "A lamp", blocks={"Task": ["No words of the owner: found by lane a."]})}
        self.commit("Todo 222: theirs", {"wiki/02xx/0222-theirs.md": page_text(222, "Theirs", blocks={"Task": ["No words of the owner: x."]})})
        self.git("push", "-q", "origin", "main")
        for subject in ("Todo %d: page: a lamp", "todo %d: a lamp", "Todos 118 and %d: a lamp"):
            with self.subTest(subject):
                mine = self.commit(subject % 222 + "\n\nIts body, 222 words.", lamp)
                self.commit("Todo 222: its code", {"app/b.py": "code\n"})
                found, _ = self.check(code=1)
                self.assertEqual([f[:4] for f in found], ["E19 ", "E19 "])
                start = "E19 wiki/02xx/0223-a-lamp.md: commit %s makes this page and its subject says todo 222: %s (is it about todo 222, write into wiki/02xx/0222-theirs.md, " \
                        "which this push does not change; is it about this page: " % (mine[:8], subject % 222)
                self.assertTrue(found[1].startswith(start), found)
                self.typed(found[1][len(start):-1])
                self.assertEqual(self.git("log", "-2", "--format=%B").split("\n\n"), ["Todo 223: its code", subject % 223, "Its body, 222 words.", ""])
                self.assertEqual(self.check()[0], [])
                self.git("reset", "-q", "--hard", "origin/main")

    def test_19_the_page_of_a_fault_beside_work_whose_own_page_was_forgotten(self):
        """The subject is right then, and what is missing is the page it names: the finding says so in front of the command."""
        lamp = {"wiki/02xx/0222-a-lamp.md": page_text(222, "A lamp", blocks={"Task": ["No words of the owner: found by lane a."]})}
        self.commit("Todo 118: the settings file", dict(lamp, **{"app/b.py": "code\n"}))
        found, = self.check(code=1)[0]
        self.assertIn("(is it about todo 118, write into %s, which this push does not change; is it about this page: git rebase " % self.P118, found)
        self.run_wiki("set", "118", "note", "the settings file is there")
        self.commit("Todo 118: page: the settings file is there")
        self.assertEqual(self.check()[0], [])
        self.git("reset", "-q", "--hard", "origin/main")
        self.commit("Todo 228: a lamp", lamp)   # a number that no page has: there is one way out
        found, = self.check(code=1)[0]
        self.assertIn("its subject says todo 228: Todo 228: a lamp (git rebase ", found)

    def test_19_a_later_commit_that_only_changes_a_new_page_does_not_make_it(self):
        """Its subject is right, and what is missing is the page of its own todo."""
        path = "wiki/02xx/0222-a-lamp.md"
        self.commit("Todo 222: page: a lamp", {path: page_text(222, "A lamp", blocks={"Task": ["No words of the owner: found by lane a."]})})
        self.edit(path, "found by lane a.", "found by lane a beside todo 209.")
        self.none("Todo 209: a design", {"docs/b.md": "# B\n"})
        self.edit(path, "beside todo 209.", "beside todo 209, twice.")
        mine = self.commit("Todo 209: the code", {"app/b.py": "code\n"})
        self.assertEqual([f.split(" (")[0] for f in self.check(code=1)[0]], ["E19 %s: no commit of this push changes the page of todo 209: %s Todo 209: the code" % (self.P209, mine[:8])])

    def test_20_a_reading_that_no_line_links_to(self):
        """As it comes out of a rebase that kept main's page: nobody would find the reading. The finding says the line to write."""
        words = ("reading", "209", "The lock [a]", "--side", "frost", "--who", "lane a", "--read", "docs/a.md", "--verdict", "all bind")
        before = self.read(self.P209)
        with mock.patch.object(r, "now", lambda: "2030-03-04 09:00"):
            self.run_wiki(*words, text="Two things.")
        whole = self.read(self.P209)
        self.write({self.P209: before})
        path = "wiki/02xx/0209-r1-the-lock-a.md"
        self.only("E20 %s: no line of %s links to it (write under Readings: " % (path, self.P209))
        line = re.search(r"\(write under Readings: (.*)\)$", self.check(code=1)[0][0]).group(1)
        self.assertEqual(line, "- [reading 1: The lock [a]](0209-r1-the-lock-a.md), frost, lane a, 2030-03-04: <the verdict>")
        self.write({self.P209: before + "\n## Readings\n\n" + line.replace("<the verdict>", "all bind") + "\n"})
        self.assertEqual(self.read(self.P209), whole)
        self.none()

    def test_20_a_part_page_that_no_line_links_to(self):
        """What stands under the part went to its page, so the link takes the place of all of it."""
        self.edit(self.P118, "- [ ] part 4: four", "- [ ] part 4: four\n  Two of them.")
        self.none()
        before = self.read(self.P118)
        self.run_wiki("part", "118", "4", "--page")
        whole = self.read(self.P118)
        self.write({self.P118: before})   # killed between its two files, or lost in a rebase
        self.only("E20 wiki/01xx/0118-p4-four.md: no line of %s links to it (write under Parts, in place of the line of part 4 and of the text below it that this page holds: " % self.P118)
        line = re.search(r"in place of the line of part 4 and of the text below it that this page holds: (.*)\)$", self.check(code=1)[0][0]).group(1)
        self.write({self.P118: before.replace("- [ ] part 4: four\n  Two of them.", line)})
        self.assertEqual(self.read(self.P118), whole)
        self.none()
        self.commit("Wiki: more", {"wiki/01xx/0118-p9-nine.md": page_text(118, "nine", part="9")})
        line = re.search(r"\(write under Parts: (.*)\)$", self.check(code=1)[0][0]).group(1)
        self.edit(self.P118, "- part 4: ", line + "\n- part 4: ")
        self.none()

    def test_20_a_page_of_a_todo_that_has_none(self):
        self.write({"wiki/02xx/0239-p1-x.md": page_text(239, "x", part="1", blocks={"Task": ["No words of the owner: x."]})})
        self.only("E20 wiki/02xx/0239-p1-x.md: todo 239 has no page")

    def test_21_a_question_that_is_not_in_its_form(self):
        """`owner` would tell it as open, hide it in another question or leave it out. It stands in front of a right one, which does not answer for it."""
        for path, right in ((self.P118, "- [ ] The bell (open"), ("wiki/owner.md", "- [ ] The paint (his-alone")):
            line = self.read(path).split(right)[0].count("\n") + 1
            for wrong in ("- [ ] Mine (open since 2030-03-04; his-alone: a guest sees it)", "- [ ] Mine (his alone since 2030-03-04)", "- [ ] Mine (his-alone, since 2030-03-04)",
                          "- [ ] Mine (His-alone since 2030-03-04)", "- [ ] Mine (open since yesterday)", "- [ ] Mine, his alone", "- Mine (open since 2030-03-04)", "- [X] Mine",
                          "* [ ] Mine (open since 2030-03-04)", "1. [ ] Mine (open since 2030-03-04)", "-  [ ] Mine (open since 2030-03-04)", "- [] Mine (open since 2030-03-04)",
                          "  - [ ] Mine (his-alone since 2030-03-04)", "\t* [x] Mine"):
                with self.subTest(wrong, path=path):
                    self.edit(path, right, wrong + "\n" + right)
                    self.only("E21 %s:%d: a question that is not in its form: %s (at the margin: - [ ] " % (path, line, wrong[:60]))
                    self.git("reset", "-q", "--hard", "HEAD~1")

    def test_21_what_may_stand_beside_a_question(self):
        self.edit(self.P118, "Recommended: brass.", "Recommended: brass, since\n  - A: one bell, see [three](0118-p3-three.md)\n  - [x](0118-p3-three.md)\n  1. B: two\n- [x] The colour. He said red.\n"
                  "- [ ] A long one that goes on\n below it (sent since 2030-03-03 22:40).\n\nIn a report:\n\n```text\n* [ ] theirs\n- theirs\n```")
        self.edit("wiki/owner.md", "- [ ] The paint", "- [ ] The drawing (owed since 2030-03-03 22:40).\n- [ ] The paint")
        self.none()

    def test_20_a_link_anywhere_in_the_page_is_enough(self):
        self.edit(self.P118, "- [reading 1: settings](0118-r1-settings.md)", "- the lock: see [it](./0118-r1-settings.md)")
        self.none()

    def test_what_is_not_committed_is_named(self):
        self.edit(self.P209, '"Build"', "'x'")
        self.write({"wiki/02xx/0223-new.md": "x", "app/c.py": "code\n"})
        self.assertEqual(self.check(), ([], ["not committed, not checked: %s, wiki/02xx/0223-new.md" % self.P209, "check: 0 errors, 0 warnings; brings nothing"]))

    def test_the_git_processes_do_not_grow_with_the_pages(self):
        def count():
            with mock.patch.object(r.subprocess, "run", wraps=subprocess.run) as run:
                self.check()
            return run.call_count
        before = count()
        self.commit("Wiki: many", {"wiki/00xx/%04d-a.md" % n: page_text(n, blocks={"Task": ["`%s`" % self.git("rev-parse", "origin/main")[:9]]}) for n in range(20, 80)})
        self.assertEqual(count(), before)
        self.git("push", "-q", "origin", "main")
        self.commit("Wiki: more", {"wiki/00xx/%04d-a.md" % n: page_text(n) for n in range(80, 99)})
        self.assertEqual(count(), before + 2)   # HEAD left main behind the start now: one more revision is read

    def test_a_rebase_that_is_not_finished(self):
        self.edit(self.P209, "See ", "Ours. See ")
        self.commit("Wiki: ours")
        self.git("checkout", "-q", "-b", "other", "origin/main")
        self.edit(self.P209, "See ", "Theirs. See ")
        self.commit("Wiki: theirs")
        with self.assertRaises(r.Stop):
            self.git("rebase", "-q", "main")
        self.assertEqual(self.run_wiki("check", code=1), ("", "wiki.py: a rebase is not finished here: end it (git rebase --continue), then check\n"))

    def test_a_shallow_clone_says_so(self):
        self.edit(self.P118, "- [ ] part 4", "- [x] part 4")   # nobody can say here whether a commit says so
        self.commit("Wiki: x")
        self.git("push", "-q", "origin", "main")
        self.app = os.path.join(self.top, "shallow")
        r.git(self.top, "clone", "-q", "--depth", "1", pathlib.Path(os.path.join(self.top, "app.git")).as_uri(), self.app)
        found, others = self.check()
        self.assertEqual(found, [])
        self.assertTrue(others[0].startswith("not checked here: shallow clone"))
        self.write({"wiki/02xx/0209-other.md": page_text(209)})
        self.only("E2 ")
        self.git("update-ref", "-d", "refs/remotes/origin/main")   # as a CI job may have it
        self.git("symbolic-ref", "-d", "refs/remotes/origin/HEAD")
        self.only("E2 ")

    def test_the_other_repositories_may_lack_main(self):
        r.git(self.lib, "update-ref", "-d", "refs/remotes/origin/main")
        self.edit(self.P118, "- [ ] part 4", "- [x] part 4")
        self.only("W6 %s:17: part 4 is ticked: not checked here: no lib" % self.P118)
        self.git("update-ref", "refs/remotes/origin/other", "HEAD")   # a CI job has the branch it is about; with nothing at all it would be a clone that never pushed
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        self.assertIn("no commit that HEAD and origin/main have in common", self.run_wiki("check", code=1)[1])


class LevelTest(Started):
    """What is listed and what fails: the same error where HEAD left main, and in the push."""

    def push(self):
        self.commit("Wiki: x")
        self.git("push", "-q", "origin", "main")

    def test_the_same_error_on_main_and_in_the_push(self):
        self.edit(self.P209, "See ", "`abcdef12` See ")
        self.push()
        self.assertEqual(self.check(), ([], ["old, not listed: check 5: 1", "check: 0 errors, 0 warnings; brings nothing"]))
        self.edit(self.P209, "See ", "A line more.\n\nSee ")   # another line, the same finding
        self.edit(self.P221, "The task.", "`abcdef12`")
        self.commit("Wiki: y")
        found, others = self.check(code=1)
        self.assertEqual(found, ["E5 %s:10: `abcdef12` is a commit on no main (of another project? no backticks, or a line in %s)" % (self.P221, r.S.allow)])
        self.assertEqual(others[0], "old, not listed: check 5: 1")
        found, others = self.check("--pin")   # never fails
        self.assertEqual([f.split(":")[0] for f in found], ["E5 " + self.P209, "E5 " + self.P221])
        self.assertTrue(found[1].endswith(" (lane d)"), found)
        self.assertRegex(others[-1], r"^check --pin: 2 errors, 0 warnings since the start [0-9a-f]{8}$")

    def test_what_was_wrong_at_the_start_is_a_count_at_a_pin(self):
        self.git("reset", "-q", "--hard", "HEAD~1")
        self.write(self.pages("1234567a", "1234567b"))
        self.commit("Todo 221 part 2: the gate is hung, with two faults")
        self.assertEqual(self.check("--pin")[0], [])
        self.assertTrue(self.check("--pin")[1][0].startswith("old, not listed: check 5: 2, check 6: 1"), self.check("--pin"))

    def test_the_push_of_the_start(self):
        self.git("push", "-q", "-f", "origin", "HEAD~1:main")
        self.edit(self.P209, "See ", "`abcdef12` See ")
        self.git("commit", "-q", "-a", "--amend", "--no-edit")
        found, others = self.check()
        self.assertEqual((found, others[0]), ([], "old, not listed: check 5: 1"))
        self.edit("todo", "Build", "Make")
        self.edit(self.P7, "status: partly", "status: party")
        self.write({"wiki/02xx/0209-other.md": page_text(209)})
        self.git("add", "-A")
        self.git("commit", "-q", "--amend", "--no-edit")
        self.assertEqual([f.split(" ")[0] for f in self.check(code=1)[0]], ["E1", "E2", "E14"])

    def test_what_main_mended_meanwhile_is_not_ours(self):
        """The older tree is where HEAD left main, not main as it is now."""
        self.edit("todo", "Build", "Make")
        self.push()
        self.git("checkout", "-q", "-b", "lane")
        self.commit("Wiki: ours", {"docs/b.md": "# B\n"})
        self.git("checkout", "-q", "main")
        self.edit("todo", "Make", "Build")
        self.push()
        self.git("checkout", "-q", "lane")
        self.assertEqual(self.check()[1][0], "old, not listed: check 14: 1")

    def test_warnings_do_not_fail(self):
        self.edit(self.P209, "docs/a.md.", "docs/b.md.")
        self.commit("Wiki: x")
        self.assertEqual(self.check(code=0)[1], ["check: 0 errors, 1 warning; brings 1 commit, 1 page, 0 files of code: this push needs no turn"])

    def test_what_is_let_pass(self):
        self.git("mv", self.P221, "wiki/02xx/0221-the-fences.md")
        self.edit(self.P209, "See ", "`abcdef12` See ")
        self.edit(self.DAY, "words\n", "other words\n")
        mine = self.commit("Wiki: x")
        self.assertEqual(len(self.check(code=1)[0]), 3)
        self.commit("Wiki: y", {r.S.allow: "# why\n13 %s renamed to 0221-the-fences.md, two lanes took it\n5 abcdef1234 a sum, no commit\n15 %s\n" % (self.P221, mine)})
        found, others = self.check(code=1)
        self.assertEqual([f.split(" ")[0] for f in found], ["E15"])   # a line without a reason lets nothing pass
        self.assertEqual(others[0], "let pass by wiki/check-allow.txt: 2")
        self.commit("Wiki: z", {r.S.allow: self.read(r.S.allow).replace(mine + "\n", mine[:10] + " the wrong hash was mended\n")})
        self.assertEqual(self.check()[0], [])

    def test_pin_prints_what_the_checker_finds_and_does_not_fail(self):
        self.edit(self.P209, "See ", "todo 999. See ")
        self.push()
        out, _ = self.run_wiki("pin")
        self.assertIn("\nE8 %s:11: todo 999 has no page\n" % self.P209, out)
        self.assertNotIn("not committed", out)
        self.git("update-ref", "-d", "refs/heads/main")
        self.assertIn("not checked: ", self.run_wiki("pin")[0])


class ChangedTest(Started):
    """`changed`: what is new and what moved between two states."""
    def setUp(self):
        super().setUp()
        self.start, self.old = self.git("rev-parse", "HEAD").strip(), self.git("rev-parse", "HEAD~1").strip()
        noon = mock.patch.object(r, "now", lambda: "2030-03-04 12:00")
        noon.start()
        self.addCleanup(noon.stop)

    def changed(self, *args, code=0):
        return self.run_wiki("changed", *args, code=code)[0]

    def work(self):
        """One of everything that `changed` tells, in the work tree and in two commits of the lib and one of the site."""
        self.run_wiki("new", "A lock", "--asked", "2030-03-04 11:00", text="**Owner, Chat 2030-03-04 11:00**\n> words\n")
        self.run_wiki("part", "222", "1", "--add", "one", "--waits", "209")
        self.run_wiki("set", "222", "waits_for", "209")
        self.run_wiki("set", "7", "status", "done")
        self.run_wiki("set", "209", "status", "dropped", "note", "by his word", "parked", "")
        self.edit(self.P118, "- [x] part 1: one", "- [ ] part 1: one")
        self.run_wiki("part", "118", "3", "--done")
        self.run_wiki("part", "118", "4", "--page", "--lane", "e")
        self.run_wiki("part", "118", "20", "--add", "twenty")
        self.run_wiki("part", "118", "20", "--done")
        self.run_wiki("part", "118", "5", "--add", "five")
        self.run_wiki("set", "118", "lane", "a", "waits_for", "owner", "owed", "a drawing")
        self.run_wiki("log", "check", "all of it", text="passed")
        self.commit("Todo 118 (app): one", root=self.lib)
        self.commit("Todo 118 (app): two", root=self.lib)
        self.commit("Pin a pair", root=os.environ["SITE_DIR"])

    def told(self, *start):
        """What `work` has to give, behind the first line; `start`: the last commits of the app, the lib and the site before it."""
        return """
new todos: 1 (todo 1)
222 todo: A lock (parts=0/1 waits=209)

status: 2
7 partly -> done: Clock
209 todo -> dropped: Build

parts: 4
118/1 opened again: one
118/3 ticked: three
118/5 added: five
118/20 added and ticked: twenty

waits_for, parked, lane, owed: 4 pages
118: waits_for changed, lane came, owed came
118/3: lane went
118/4: lane came
209: parked went

decisions: 1
wiki/decisions/2030-03-04.md:3: ## [2030-03-04 11:00] decision | A lock

log: 1
wiki/log/2030-03-04.md:5: ## [2030-03-04 12:00] check | all of it

commits:
%slib 2: git -C ../lib log --oneline %s..HEAD
site 1: git -C ../site log --oneline %s..HEAD
""" % start

    def test_every_kind_of_change(self):
        lib, site = [self.git("rev-parse", "HEAD", root=root)[:8] for root in (self.lib, os.environ["SITE_DIR"])]
        self.work()
        first = "from %s (2030-03-04 09:00) to the work tree\n" % self.start[:8]
        self.assertEqual(self.changed("--since", self.start), first + self.told("", lib, site))
        done = self.commit("Todo 118: all of it")   # the same when it is committed, and up to that commit
        app = "app 1: git log --oneline %s..HEAD\n" % self.start[:8]
        self.assertEqual(self.changed("--since", self.start[:9]), first + self.told(app, lib, site))
        self.assertEqual(self.changed("--since", "2030-03-04 09:01"), first + self.told(app, lib, site))
        self.run_wiki("set", "222", "lane", "a")
        until = self.changed("--since", self.start, "--until", "HEAD")
        self.assertIn("(2030-03-04 09:00) to %s (2030-03-04 10:00)\n" % done[:8], until)
        self.assertIn("\n222 todo: A lock (parts=0/1 waits=209)\n", until)
        self.assertIn("\napp 1: git log --oneline %s..%s\n" % (self.start[:8], done[:8]), until)
        self.assertIn("\nlib 2: git -C ../lib log --oneline %s..%s\n" % (lib, self.git("rev-parse", "HEAD", root=self.lib)[:8]), until)
        self.assertEqual(self.changed("--since", done), "from %s (2030-03-04 10:00) to the work tree\n\nwaits_for, parked, lane, owed: 1 page\n222: lane came\n" % done[:8])

    def test_nothing_changed(self):
        nothing = "from %s (2030-03-04 09:00) to the work tree\n\nnothing changed in the wiki\n" % self.start[:8]
        self.assertEqual(self.changed("--since", "HEAD"), nothing)
        self.assertEqual(self.changed("--since", "2030-03-05"), nothing)
        self.commit("Todo 118 part 4: code alone", {"app/a.py": "more code\n"})
        self.assertEqual(self.changed("--since", self.start), nothing + "\ncommits:\napp 1: git log --oneline %s..HEAD\n" % self.start[:8])

    def test_since_before_the_start(self):
        """Without --since: since today began. That was before the start: there were no pages, so all are new, and of the closed ones only the count."""
        out = self.changed()
        self.assertEqual(out, self.changed("--since", "2030-03-04"))
        self.assertEqual(out, self.changed("--since", "2030-03-04 00:00"))
        self.assertEqual(out, """from %s (2030-02-24 09:00) to the work tree; there were no pages yet at %s

new todos: 5 (todo 1, in-progress 1, partly 2, done 1)
7 partly: Clock
118 partly: The wall (parts=2/4 waits=209,owner,7/b)
209 todo: Build
221 in-progress: Fences (lane=d)

log: 1
wiki/log/2030-03-04.md:3: ## [2030-03-04 09:00] note | The start

commits:
app 1: git log --oneline %s..HEAD
""" % ((self.old[:8],) * 3))

    def test_two_states_before_the_start(self):
        self.git("checkout", "-q", "HEAD~1")
        self.write(SETTINGS)
        now = self.commit("Todo 7: a part", {"todo": "another\n"})
        self.assertEqual(self.run_wiki("changed", "--since", self.old, "--until", now, code=1)[1], "wiki.py: there were no pages yet at %s (2030-03-04 10:00)\n" % now[:8])

    def test_what_names_no_state(self):
        for when, why in (("yesterday", "yesterday is no day (2030-03-04), no time (\"2030-03-04 10:20\") and no commit here"), ("2030-13-01", "no time of the form"),
                          ("2030-03-04 25:00", "no time of the form"), ("1234567", "1234567 is no day")):
            for word in ("--since", "--until"):
                self.assertIn(why, self.run_wiki("changed", word, when, code=1)[1])
        self.assertIn("no commit before 2020-01-01 00:00", self.run_wiki("changed", "--until", "2020-01-01", code=1)[1])
        self.assertTrue(self.run_wiki("changed", "--since", "2020-01-01")[0].startswith("from the first commit to the work tree"))

    def test_what_cannot_be_read_is_named_and_not_told_as_gone(self):
        self.edit(self.P7, "id: 7", "id: 8")
        out, err = self.run_wiki("changed", "--since", "HEAD", code=1)
        self.assertTrue(out.endswith("\n\nnothing changed in the wiki\n"), out)
        self.assertTrue(err.startswith("wiki.py: not read: %s:1: id 8 does not fit" % self.P7), err)
        broken = self.commit("Todo 7: page: broken")
        self.edit(self.P7, "id: 8", "id: 7")
        out, err = self.run_wiki("changed", "--since", broken, code=1)
        self.assertTrue(out.endswith("\n\nnothing changed in the wiki\n"), out)
        self.assertTrue(err.startswith("wiki.py: not read at %s: %s:1: id 8 does not fit" % (broken[:8], self.P7)), err)

    def test_without_a_lib(self):
        with mock.patch.dict(os.environ, {"LIB_DIR": os.path.join(self.top, "nowhere")}):
            self.assertTrue(self.changed("--since", "HEAD").endswith("\n\nnothing changed in the wiki\n\ncommits:\nlib: not looked at\n"))


class SortTest(Started):
    """`sortcheck 7`: the old text of the page, moved but whole."""
    SORTED = {"Task": ["It was slow;", "now fast \u00b7 done.", "Fast.", "", "First sentence here. (2030-03-04: no longer true.)"], "Parts": ["- [ ] part 1: x", "  Fast.", "  (A) an indented line with todo 5"],
              "Record": ["Built: Fast."], "Before the migration": ["```text", "todo marker: [DONE]", "row status: done", "```"]}

    MISSING = "sortcheck 7: 1 missing; old text may be cut only behind `. `, `; ` and ` \u00b7 `, and in front of `(a) ` and `(1) `; a correction goes behind the end of its sentence"

    def sortcheck(self, blocks, code=0, files=None):
        self.write(dict({self.P7: page_text(7, "Clock", status="partly", blocks=blocks)}, **files or {}))
        return self.run_wiki("sortcheck", "7", code=code)[0].split("\n")[:-1]

    def test_moved_text_is_all_there(self):
        self.assertEqual(self.run_wiki("sortcheck", "7")[0], "sortcheck 7: the old text is all there\n")
        self.assertEqual(self.sortcheck(self.SORTED), ["sortcheck 7: the old text is all there"])

    def test_a_missing_piece_of_nine_characters(self):
        blocks = dict(self.SORTED, Task=["It was slow;", "now gone \u00b7 done.", "Fast.", "", "First sentence here."])
        self.assertEqual(self.sortcheck(blocks, 1), ["missing (0 of 1): now fast", self.MISSING])

    def test_one_of_two_equal_pieces(self):
        blocks = dict(self.SORTED, Parts=["- [ ] part 1: x", "  (A) an indented line with todo 5"])
        self.assertEqual(self.sortcheck(blocks, 1), ["missing (2 of 3): Fast.", self.MISSING])

    def test_a_changed_block(self):
        blocks = dict(self.SORTED, **{"Before the migration": ["```text", "todo marker: [DONE]", "row status: done ", "```"]})
        self.assertEqual(self.sortcheck(blocks, 1)[1:], [self.MISSING])
        self.assertEqual(self.sortcheck({k: v for k, v in self.SORTED.items() if k != "Before the migration"}, 1)[1:], [self.MISSING])

    def test_a_sentence_that_ends_in_bold_or_in_a_bracket_is_a_piece(self):
        page = r.read_page(self.P7, page_text(7, blocks={"Task": ["**Only dry paint.** (Said twice.) `a.` \"No.\" End"]}))
        apart = r.read_page(self.P7, page_text(7, blocks={"Task": ["End", "", "\"No.\"", "", "`a.`", "", "(Said twice.)"], "Limits": ["**Only dry paint.**"]}))
        self.assertEqual(r.sort_missing(page, [apart]), [])

    def test_a_list_is_cut_in_front_of_its_points(self):
        """The points go under Parts, and the words that lead into them stay where they are. A cut anywhere else is still told."""
        page = r.read_page(self.P7, page_text(7, blocks={"Task": ["The answer: (a) one; (b2) two, see (3) below (or not)"]}))
        one, two = ["- [ ] part 1: x", "  (a) one;", "- [ ] part 2: y"], ["  (b2) two, see", "- [ ] part 3: z", "  (3) below (or not)"]
        for task, parts, missing in (("The answer:", one + two, []), ("It is:", one + two, ["The answer:"]), ("The answer:", one + ["  (b2) two,", "- [ ] part 3: see", two[2]], ["(b2) two, see"])):
            apart = r.read_page(self.P7, page_text(7, blocks={"Task": [task], "Parts": parts}))
            self.assertEqual([piece for piece, _, _ in r.sort_missing(page, [apart])], missing)

    def test_a_dot_beside_another_cut_goes_with_it(self):
        """The dot stands behind the end of a sentence, behind `;` and in front of a point; it may stay at either side of the cut or go."""
        page = r.read_page(self.P7, page_text(7, blocks={"Task": ["One. \u00b7 Two; \u00b7 three \u00b7 four \u00b7 (b) five. \u00b7 (c) six"]}))
        for lines, missing in ((["One.", "Two;", "three", "four", "(b) five.", "(c) six"], []), (["One. \u00b7", "Two; \u00b7", "three \u00b7", "four \u00b7", "(b) five. \u00b7", "(c) six"], []),
                               (["One.", "\u00b7 Two;", "\u00b7 three", "\u00b7 four", "\u00b7 (b) five.", "\u00b7 (c) six"], []), (["One.", "\u00b7 Two;", "\u00b7 four \u00b7 (b) five."], ["three", "(c) six"])):
            apart = r.read_page(self.P7, page_text(7, blocks={"Limits": ["- " + line for line in lines]}))
            self.assertEqual([piece for piece, _, _ in r.sort_missing(page, [apart])], missing)

    def test_text_in_a_part_page_counts_and_a_link_does_not(self):
        blocks = dict(self.SORTED, Parts=["- part 1: [x](0007-p1-x.md)"])
        part = page_text(7, "x", part="1", blocks={"Record": ["Fast.", "  (A) an indented line with todo 5"]})
        self.assertEqual(self.sortcheck(blocks, 0, {"wiki/00xx/0007-p1-x.md": part}), ["sortcheck 7: the old text is all there"])
        blocks = dict(self.SORTED, Parts=["- [ ] part 1: x", "  Fast."], **{"See also": ["- (A) an indented line with todo 5"]})
        os.remove(os.path.join(self.app, "wiki/00xx/0007-p1-x.md"))
        self.assertEqual(self.sortcheck(blocks, 1), ["missing (0 of 1): (A) an indented line with todo 5", self.MISSING])

    def test_what_was_never_migrated(self):
        self.assertIn("209 was no page with `layout: migrated` at the start", self.run_wiki("sortcheck", "209", code=1)[1])
        self.assertEqual(self.run_wiki("sortcheck", "999", code=1)[1], "wiki.py: no page 999\n")


class TwoClonesTest(Started):
    """Two lanes, each with a clone, and one main."""

    def setUp(self):
        super().setUp()
        self.other = os.path.join(self.top, "other")
        r.git(self.top, "clone", "-q", os.path.join(self.top, "app.git"), self.other)

    def push(self, root=None, what="main"):
        self.git("push", "-q", "origin", what, root=root)

    def rebase(self):
        self.git("fetch", "-q", "origin")
        self.git("rebase", "-q", "origin/main")

    @staticmethod
    def new_page(number, title):
        return {r.page_path(number, title): page_text(number, title, blocks={"Task": ["No words of the owner: found by a lane."]})}

    @needs_sh
    def test_two_pages_of_one_number(self):
        self.commit("Todo 222: theirs", self.new_page(222, "Theirs"), root=self.other)
        self.push(self.other)
        self.commit("Todo 222: ours\n\nIts body.", self.new_page(222, "Ours"))
        self.assertEqual(self.check()[0], [])
        with self.assertRaises(r.Stop):
            self.push()
        self.rebase()   # two names: no conflict
        found, _ = self.check(code=1)
        self.assertEqual(found, ["E2 wiki/02xx/0222-ours.md: 222 has two pages: wiki/02xx/0222-ours.md, wiki/02xx/0222-theirs.md; "
                                 "wiki/02xx/0222-ours.md is not on main yet and takes the next free one: git mv wiki/02xx/0222-ours.md wiki/02xx/0223-ours.md; "
                                 "`id: 223` in its head; the new name in every link to it, the new number where `todo 222` means it; `git add` all of it and put it into your last commit, "
                                 "which made the page: python3 scripts/wiki.py subject 222 223"])
        self.git("mv", "wiki/02xx/0222-ours.md", "wiki/02xx/0223-ours.md")   # who pushes second does as it says
        self.edit("wiki/02xx/0223-ours.md", "id: 222", "id: 223")
        self.git("add", "-A")
        self.put(found[0])
        self.assertEqual(self.git("log", "-1", "--format=%B").strip(), "Todo 223: ours\n\nIts body.")
        self.assertEqual(self.check()[0], [])
        self.push()
        self.assertEqual(self.check("--pin")[0], [])

    @needs_sh
    def test_the_commits_of_the_lib_get_the_new_number_too(self):
        """They are not pushed yet. Without it `show` names them under the other todo for good; a part is not taken for one that begins like it."""
        self.commit("Todo 222: theirs", dict(self.new_page(222, "Theirs"), **{"wiki/01xx/0118-p6-theirs.md": page_text(118, "theirs", part="6", blocks={"Task": ["x"]})}), root=self.other)
        self.edit(self.P118, "(0118-p3-three.md)", "(0118-p3-three.md)\n- part 6: [theirs](0118-p6-theirs.md)", root=self.other)
        self.commit("Todo 118: page: part 6 has a page", root=self.other)
        self.push(self.other)
        pushed = self.git("rev-parse", "HEAD", root=self.lib).strip()
        for ours, said, now in (
                (self.new_page(222, "Ours"), ("Todo 222 (app) part 1: the bolt", "Todo 2220 (app): another", "Todo 222 (app): the bucket\n\nIts body."),
                 ["Todo 223 (app): the bucket", "Its body.", "Todo 2220 (app): another", "Todo 223 (app) part 1: the bolt", ""]),
                ({"wiki/01xx/0118-p6-ours.md": page_text(118, "ours", part="6", blocks={"Task": ["x"]})}, ("Todo 118 (app) part 6: the bolt", "Todo 118 (app) part 60: another"),
                 ["Todo 118 (app) part 60: another", "Todo 118 (app) part 7: the bolt", ""])):
            with self.subTest(said[0]):
                self.commit("Todo %s: ours" % ("222" if "222" in said[0] else "118 part 6"), ours)
                for k, message in enumerate(said):
                    self.commit(message, {"src/bucket.py": "code %d\n" % k}, root=self.lib)
                self.rebase()
                hint = next(f for f in self.check(code=1)[0] if f.startswith("E2 "))
                self.assertIn("; in the lib's work tree the same for its commits that say `%s`: git rebase origin/main -x " % said[0].split(":")[0].replace(" part 1", ""), hint)
                self.follow(hint)
                self.put(hint)
                self.assertEqual(self.git("log", "-%d" % len(said), "--format=%B", root=self.lib).split("\n\n"), now)
                self.git("reset", "-q", "--hard", pushed, root=self.lib)
                self.git("reset", "-q", "--hard", "origin/main~2")

    def test_a_page_that_came_second_is_gone_at_no_pin(self):
        """The page, a part and a reading get the next number, and a reading of a page both had gets the next one, in a commit of its own. A page that main
        has is told in the push that gives it another number, and one whose old number nobody has any more is told at every pin."""
        reading = lambda number, k: r.write_head({"id": number, "title": "x", "reading": k}) + r.write_blocks({"Record": ["x"]})
        self.edit(self.P118, "(0118-r1-settings.md)", "(0118-r1-settings.md)\n- [reading 2: y](0118-r2-y.md)", root=self.other)
        self.commit("Todo 222: theirs", dict(self.new_page(222, "Theirs"), **{"wiki/01xx/0118-r2-y.md": reading(118, 2).replace('"x"', '"y"')}), root=self.other)
        self.push(self.other)
        self.commit("Todo 222: ours", {
            "wiki/02xx/0222-ours.md": page_text(222, "Ours", blocks={"Task": ["No words of the owner: x."], "Parts": ["- part 1: [x](0222-p1-x.md)"], "Readings": ["- [reading 1: x](0222-r1-x.md)"]}),
            "wiki/02xx/0222-p1-x.md": page_text(222, "x", part="1", blocks={"Task": ["No words of the owner: x."]}), "wiki/02xx/0222-r1-x.md": reading(222, 1), "wiki/01xx/0118-r2-x.md": reading(118, 2)})
        self.rebase()
        for old, new in (("02xx/0222-ours", "02xx/0223-ours"), ("02xx/0222-p1-x", "02xx/0223-p1-x"), ("02xx/0222-r1-x", "02xx/0223-r1-x"), ("01xx/0118-r2-x", "01xx/0118-r3-x")):
            self.git("mv", "wiki/%s.md" % old, "wiki/%s.md" % new)
            self.write({"wiki/%s.md" % new: self.read("wiki/%s.md" % new).replace("id: 222", "id: 223").replace("(0222-", "(0223-").replace("reading: 2", "reading: 3")})
        self.edit(self.P118, "(0118-r2-y.md)", "(0118-r2-y.md)\n- [reading 3: x](0118-r3-x.md)")
        self.commit("Todo 223: ours")
        self.assertEqual(self.check()[0], [])
        self.push()
        self.assertEqual(self.check("--pin")[0], [])
        self.git("mv", "wiki/02xx/0222-theirs.md", "wiki/02xx/0224-theirs.md")
        self.edit("wiki/02xx/0224-theirs.md", "id: 222", "id: 224")
        self.commit("Todo 224: theirs")
        told = ["E13 wiki/02xx/0222-theirs.md: the page is gone, or has another name"]
        self.assertEqual(self.check(code=1)[0], told)
        self.push()
        self.assertEqual([f for f in self.check("--pin")[0] if "theirs" in f], told)

    def test_the_code_of_the_lib_needs_the_turn(self):
        """The app's commit holds the page alone, and the last line does not send the lib's code to main without the turn."""
        self.commit("Todo 209: the bucket: notes", {"docs/bucket.md": "x\n"}, root=self.lib)
        self.run_wiki("set", "209", "note", "the bucket is built")
        self.commit("Todo 209: page: the bucket")
        last = "check: 0 errors, 0 warnings; brings 1 commit, 1 page, 0 files of code: this push needs no turn"
        self.assertEqual(self.check(), ([], [last]))
        self.commit("Todo 209: the bucket", {"src/bucket.py": "code\n"}, root=self.lib)
        ahead = "; the lib beside it is 2 commits ahead with 1 file of code: pushing those needs the turn"
        self.assertEqual(self.check(), ([], [last + ahead]))
        self.push()
        self.assertEqual(self.check(), ([], ["check: 0 errors, 0 warnings; brings nothing" + ahead]))
        self.push(self.lib)
        self.assertEqual(self.check(), ([], ["check: 0 errors, 0 warnings; brings nothing"]))

    @staticmethod
    def howto(words):
        """The paragraph or list item of wiki/HOWTO.md that holds these words, on one line."""
        items = re.split(r"\n(?=- |\n)", howto_text())
        found = [" ".join(item.split()) for item in items if words in " ".join(item.split())]
        assert len(found) == 1, "wiki/HOWTO.md says %d times: %s" % (len(found), words)
        return found[0]

    def push_at_once(self, note, meanwhile):
        """Does what wiki/HOWTO.md says of a commit of the page alone, from the branch lane-a, each command as it stands there; `meanwhile` happens before
        the push. -> whether that was refused"""
        text, push, refused = self.howto("`git push origin HEAD:main`"), "git push origin HEAD:main", False
        text = text.replace("then back to your branch and", "then `git checkout <your branch>` and")   # the how-to says it in words
        commands = lambda text: re.findall("`(git [^`]+|check)`", text)
        instead = "".join(re.findall(r"\(refused: (.*?)\)", text))

        def do(command):
            if command == "check":
                self.assertEqual(self.check(), ([], ["check: 0 errors, 0 warnings; brings 1 commit, 1 page, 0 files of code: this push needs no turn"]))
            elif command == "git commit":
                self.run_wiki("set", "118", "note", note)
                self.commit("Todo 118: page: " + note)
            else:
                self.git(*command.replace("<your branch>", "lane-a").split()[1:])
        for command in commands(text.replace(instead, "")):
            if command == push:
                meanwhile()
            try:
                do(command)
            except r.Stop:
                self.assertTrue(command == push and instead, "%s fails, and nothing says what then" % command)
                refused = True
                for other in commands(instead) + [push]:
                    do(other)
        return refused

    def test_a_commit_of_the_page_alone_beside_a_part_in_flight(self):
        """By the words of wiki/HOWTO.md: somebody pushed since the last fetch, and then somebody is faster than our own push."""
        def theirs(number):
            self.git("pull", "-q", root=self.other)
            self.commit("Todo %d: page: theirs" % number, self.new_page(number, "Theirs"), root=self.other)
            self.push(self.other)
        self.git("checkout", "-q", "-b", "lane-a")
        self.edit(self.P118, "- [ ] part 4", "- [x] part 4")
        self.commit("Todo 118 part 4: four", {"app/b.py": "code\n"})
        theirs(222)
        for note, refused, meanwhile in (("part 4 is in hand", False, lambda: None), ("part 4 is nearly done", True, lambda: theirs(223))):
            self.assertEqual(self.push_at_once(note, meanwhile), refused)
            self.assertEqual(self.git("diff", "--name-only", "origin/main~1", "origin/main").split(), [self.P118])   # no code went along
            self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD"), "lane-a\n")
            self.assertEqual(self.check(), ([], ["check: 0 errors, 0 warnings; brings 1 commit, 1 page, 1 file of code: this push needs the turn"]))
            self.assertIn(note, self.read(self.P118))

    BETWEEN = ("Between the marks keep the upper lines (theirs) and, of the lower ones (yours), only what you added: text under a part below that part's line, "
               "an item of a list behind theirs, the link to a part's own page in place of its line. The marks go.")

    @staticmethod
    def between_the_marks(text, before, holds=""):
        """These words done to a page. What we added is no line of the page `before` and no other tick or value of one; `holds` is the page of the part."""
        def name(line):
            m = re.match(r"(?:- (?:\[[ x]\] )?(part \w+)|(\w+)): ", line)
            return m and (m.group(1) or m.group(2))

        def one(marks):
            (upper, lower), part = (half.split("\n")[:-1] for half in marks.groups()), None
            for line in lower:
                names, added = [name(x) for x in upper], line not in before.split("\n")
                if name(line) and name(line) in names:
                    part = name(line)
                at = names.index(part) if part else 0
                end = at + 1 + len(list(itertools.takewhile(lambda x: x.startswith("  "), upper[at + 1:])))
                if part and name(line) == part:   # main's line stays, but where ours is the link to a page of the part
                    upper[at:end] = [line] + [x for x in upper[at + 1:end] if x.strip() not in holds] if added and "](" in line else upper[at:end]
                elif part and line.startswith("  "):
                    upper.insert(end, line)
                elif added:
                    upper.append(line)
            return "".join(line + "\n" for line in upper)
        return re.sub(r"<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n", one, text, flags=re.S)

    @needs_sh
    def test_a_rebase_that_stops_in_a_page(self):
        """Every kind of stop, done to the letter of wiki/HOWTO.md: the check finds nothing, and no word of theirs or of ours is lost."""
        page, built = "wiki/02xx/0222-a-door.md", "\n  - built: by %s; tests: `door`, 12 of 12 runs"
        text = self.howto("When a rebase stops in a page")
        self.assertIn(self.BETWEEN, text)
        went, = re.findall("`(git diff [^`]+)`", text)
        add, go_on = "git add <page>", "git rebase --continue"   # the how-to leaves out what git says itself
        run = lambda command: self.git(*command.replace("<page>", page).split()[1:])
        lock, key, bell, limit, own = "part 1: the lock", "part 2: the key", "- [ ] part 3: the bell", "- None yet.", "wiki/02xx/0222-p2-the-key.md"
        start = self.commit("Todo 222: page: a door", {page: page_text(222, "A door", status="designed", blocks={
            "Task": ["No words of the owner: found by lane a."], "Parts": ["- [ ] " + lock, "- [ ] " + key, bell], "Limits": [limit]})})
        done = lambda k, line, who: [("part", "222", k, "--done"), {"- [x] " + line: "- [x] " + line + built % who}]
        take = lambda lane: ("set", "222", "status", "in-progress", "lane", lane, "note", "%s begins" % lane)
        read = lambda who: ("reading", "222", who, "--side", "frost", "--who", "lane " + who, "--read", "app", "--verdict", "ok")

        def act(root, who, steps):
            """In that clone each step, a command or {a line: what takes its place} or {the page of the part: what comes behind it}, in one commit."""
            mine, self.app = self.app, root
            for step in steps:
                if isinstance(step, dict):
                    (line, new), = step.items()
                    if line == own:
                        self.write({own: self.read(own) + new})
                    else:
                        self.edit(page, line, new)
                else:
                    with mock.patch.object(r, "now", lambda: "2030-03-04 09:00"):
                        self.run_wiki(*step, text="What was found.\n" if step[0] == "reading" else "")
            ticks = [step[2] for step in steps if "--done" in step]
            self.commit("Todo 222%s: %s" % (" part " + ticks[0] if ticks else "", who))
            self.git("push" if who != "ours" else "fetch", "-q", "origin", "main")
            self.app = mine

        for kind, before, theirs, ours, again, there in (
                ("two take the page", [], [take("b")], [take("a")], [], "lane: b\nid: 222\nnote: \"b begins\"\n"),
                ("main gave it to another while we had text", [take("a")], [("set", "222", "lane", "", "lane", "b", "note", "b goes on")],
                 done("1", lock, "a") + [{limit: limit + "\n- Not tried on Windows."}, ("set", "222", "note", "part 2 is next")], [],
                 "- [x] " + lock + built % "a" + "\n- [ ] " + key + "\n" + bell + "\n\n## Limits\n\n" + limit + "\n- Not tried on Windows.\n"),
                ("two ticks side by side", [take("a")], done("1", lock, "b"), done("2", key, "a"), [("part", "222", "2", "--done")],
                 "- [x] " + lock + built % "b" + "\n- [x] " + key + built % "a" + "\n" + bell),
                ("a tick beside a part that gets its own page", [take("a")], [("part", "222", "2", "--page", "--lane", "b")], done("1", lock, "a"), [("part", "222", "1", "--done")],
                 "- [x] " + lock + built % "a" + "\n- part 2: [the key](0222-p2-the-key.md)\n" + bell),
                ("a part that gets its own page beside a tick", [take("a")], done("1", lock, "b"), [("part", "222", "2", "--page", "--lane", "a")], [],
                 "- [x] " + lock + built % "b" + "\n- part 2: [the key](0222-p2-the-key.md)\n" + bell),
                ("the same, with text that went to its page, which holds more by then", [take("a"), {"- [ ] " + key: "- [ ] " + key + "\n  It sticks."}], done("1", lock, "b"),
                 [("part", "222", "2", "--page", "--lane", "a"), {own: "\n## Limits\n\n- It turns left only.\n"}], [],
                 "- [x] " + lock + built % "b" + "\n- part 2: [the key](0222-p2-the-key.md)\n" + bell),
                ("the same, while they wrote below that very part", [take("b"), {"- [ ] " + key: "- [ ] " + key + "\n  It sticks."}], [{"  It sticks.": "  It sticks.\n  Seen again by lane b."}],
                 [("part", "222", "2", "--page", "--lane", "a")], [], "- [ ] " + lock + "\n- part 2: [the key](0222-p2-the-key.md)\n  Seen again by lane b.\n" + bell),
                ("an item each at the end of a list", [take("a")], [{limit: limit + "\n- Theirs."}], [{limit: limit + "\n- Ours."}], [], limit + "\n- Theirs.\n- Ours.\n"),
                ("we park while main writes the answer", [take("a"), ("set", "222", "waits_for", "owner")], [("set", "222", "waits_for", "")],
                 [("set", "222", "parked", "lane a: branch parked/lane-a-2 1a2b3c4d, not tried yet")], [], "title: \"A door\"\nparked: \"lane a: branch parked/lane-a-2 1a2b3c4d, not tried yet\"\n---\n"),
                ("two readings of one number", [take("a")], [read("b")], [read("a")], [], "- [reading 1: b](0222-r1-b.md), frost, lane b, 2030-03-04: ok\n- [reading 1: a](0222-r1-a.md), ")):
            with self.subTest(kind):
                self.git("reset", "-q", "--hard", start)
                self.git("push", "-q", "-f", "origin", "main")
                act(self.app, "before", before)
                self.git("fetch", "-q", root=self.other)
                self.git("reset", "-q", "--hard", "origin/main", root=self.other)
                old = self.read(page)
                act(self.other, "theirs", theirs)
                act(self.app, "ours", ours)
                mine = set(self.read(page).split("\n")) - set(old.split("\n"))
                with self.assertRaises(r.Stop):
                    self.git("rebase", "-q", "origin/main")
                self.write({page: self.between_the_marks(self.read(page), old, self.read(own) if os.path.exists(os.path.join(self.app, own)) else "")})
                for command in again:
                    self.run_wiki(*command)
                run(add)
                run(go_on)
                lost = [line[1:] for line in run(went).split("\n") if line[:1] == "-" and line[1:] in mine]
                self.assertEqual([line for line in lost if not re.match("(?:status|lane|note): ", line)], [])
                self.assertIn(there, self.read(page))
                if "readings" in kind:
                    hint, = self.check(code=1)[0]
                    self.follow(hint)
                    self.put(hint)
                self.assertEqual(self.check()[0], [])
                self.git("push", "-q", "origin", "main")
                self.assertEqual(self.check("--pin")[0], [])

    def test_a_made_file_edited_by_hand(self):
        self.edit("STATUS.md", "Build", "Make", root=self.other)
        self.commit("An old script", root=self.other)
        self.push(self.other)
        self.commit("Wiki: ours", self.new_page(222, "Ours"))
        self.rebase()
        self.assertEqual(self.check(), ([], ["old, not listed: check 14: 1", "check: 0 errors, 0 warnings; brings 1 commit, 1 page, 0 files of code: this push needs no turn"]))   # not ours
        self.app = self.other
        self.git("reset", "-q", "--hard", "HEAD~1")
        self.git("push", "-q", "-f", "origin", "main")
        self.edit("STATUS.md", "Build", "Make")
        self.commit("An old script")
        self.assertEqual([f[:3] for f in self.check(code=1)[0]], ["E14"])

    def test_code_pushed_without_its_page(self):
        self.commit("Todo 209: code", {"app/b.py": "code\n"})
        self.assertEqual([f[:3] for f in self.check(code=1)[0]], ["E19"])
        self.push()   # nobody ran it: afterwards it is on main and nobody's push is stopped for it
        self.git("pull", "-q", root=self.other)
        self.app = self.other
        self.assertEqual(self.check(), ([], ["check: 0 errors, 0 warnings; brings nothing"]))

    def test_parked_code_under_a_commit_of_the_page(self):
        self.commit("WIP: parked, not tried", {"app/b.py": "code\n"})
        self.run_wiki("set", "209", "parked", "branch lane-a, not tried")
        self.commit("Todo 209: parked")
        self.assertEqual(self.check(), ([], ["check: 0 errors, 0 warnings; brings 2 commits, 1 page, 1 file of code: this push needs the turn"]))


if __name__ == "__main__":
    unittest.main()
