#!/usr/bin/env python3
"""The tests of the command /project-wiki in Hermes: plugin.yaml and __init__.py. Hermes itself is not needed.

    python3 tests/test_hermes.py [Class[.test]]

A stand-in takes what the plugin registers; the wiki that is read is a real one in a temporary folder."""
import importlib.util
import inspect
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(TOP, "tool", "wiki.py")
GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Tester", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "Tester", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def load():
    """The plugin as Hermes loads it: a package whose name is not its folder's."""
    spec = importlib.util.spec_from_file_location("plugin_under_test", os.path.join(TOP, "__init__.py"), submodule_search_locations=[TOP])
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


h = load()


def text_of(*path):
    with open(os.path.join(TOP, *path), encoding="utf-8") as f:
        return f.read()


class Context:
    """What of Hermes the plugin uses."""

    def __init__(self, folder=""):
        self.folder, self.commands, self.skills = folder, {}, {}

    def session_cwd(self):
        return self.folder

    def register_command(self, name, handler, description="", args_hint="", argument_mode=None):
        self.commands[name] = (handler, description, args_hint)

    def register_skill(self, name, path, description="", frontmatter=None):
        self.skills[name] = (path, description, frontmatter)


class Words(unittest.TestCase):
    """The table that the test of the mod in Claude Code reads, too."""

    @classmethod
    def setUpClass(cls):
        text = text_of("tests", "words.ts")
        cls.words = json.loads(text[text.index("= {\n") + 2:])

    def test_the_table(self):
        self.assertGreater(len(self.words["arguments"]), 40)
        for typed, args in self.words["arguments"]:
            with self.subTest(typed):
                self.assertEqual(h.arguments_of(typed), args)
                self.assertEqual(h.arguments_of(h.clean(typed)), args)
        for typed, skill in self.words["skills"]:
            with self.subTest(typed):
                self.assertEqual(h.skill_meant(typed), skill)

    def test_the_mod_passes_on_the_same_commands(self):
        text = text_of("hooks", "tool.ts")
        lists = [re.findall(r"'([a-z]+)'", re.search(r"const %s = \[(.*)\]" % name, text).group(1)) for name in ("NO_WORDS", "READING")]
        self.assertEqual(lists[0], list(h.NO_WORDS))
        self.assertEqual(lists[0] + lists[1], list(h.READING))


class Registered(unittest.TestCase):
    def test_the_manifest(self):
        text = text_of("plugin.yaml")
        said = dict(re.findall(r"(?m)^(\w+): *(.+)$", text))
        self.assertEqual(said["name"], "project-wiki")
        self.assertEqual(said["version"], re.search(r'(?m)^VERSION = "(.+)"', text_of("tool", "wiki.py")).group(1))
        claude = json.loads(text_of(".claude-plugin", "plugin.json"))
        self.assertEqual([said["version"], json.loads(said["description"])], [claude["version"], claude["description"]])

    def test_the_command_and_the_skills(self):
        ctx = Context()
        with mock.patch("subprocess.Popen", side_effect=AssertionError("something runs before it is asked for")):
            h.register(ctx)
        self.assertEqual(list(ctx.commands), ["project-wiki"])
        self.assertEqual(sorted(ctx.skills), sorted(os.listdir(os.path.join(TOP, "skills"))))
        for name, (path, description, head) in ctx.skills.items():
            self.assertTrue(path.is_file())
            self.assertTrue(description)
            self.assertEqual(head == {}, name == "pages", "only `pages` stands in the list of every session")
        self.assertLessEqual(len(ctx.skills["pages"][1]), 60, "Hermes cuts it there")

    def test_the_handler_takes_what_hermes_passes(self):
        ctx = Context()
        h.register(ctx)
        handler = ctx.commands["project-wiki"][0]
        self.assertFalse(inspect.iscoroutinefunction(handler))
        self.assertEqual(handler("help"), h.HELP)
        self.assertEqual(handler("help", source=None, session_id="s", session_key="k", platform="cli"), h.HELP)

    def test_a_plugin_without_skills_has_its_command(self):
        ctx = Context()
        with mock.patch.object(h, "HERE", os.path.join(TOP, "nowhere")):
            h.register(ctx)
        self.assertEqual((list(ctx.commands), ctx.skills), (["project-wiki"], {}))


# The forms in which Hermes 0.23.1 looks for a file or a picture in an answer.
FORMS = re.compile(r"MEDIA:|!\[[^\]]*\]\(|<img\s|(?<![/:\w.])(?:~/|/|[A-Z]:[/\\])(?:[\w.\-]+[/\\])*[\w.\-]+\.(?:md|png|pdf)\b", re.IGNORECASE)


def sent(text):
    """The first of them that Hermes would find, or None. It takes its two marks out before it looks."""
    return FORMS.search(text.replace("[[audio_as_voice]]", "").replace("[[as_document]]", ""))


class Text(unittest.TestCase):
    def test_nothing_in_it_colors_moves_or_hides(self):
        self.assertEqual(h.clean("a\x1b[31mred\x1b[0m\u202eb\x07\r\nc\td"), "aredb\nc  d")
        self.assertEqual(h.clean("\x1b]0;title\x07x\x00\ud800"), "x\ufffd")

    def test_nothing_in_it_is_sent_as_a_file(self):
        for text in ("MEDIA:/home/sam/a.md", "**media: ~/a.png**", "see /home/sam/a.md", "~/a.pdf", "(C:\\a\\b.pdf)", "C:/a/b.pdf", "a ![b](https://example.invalid/c.png)",
                     "<IMG src=x>", "/a-/b.md", "x -/b.md", "~/[[as_document]]a/b.md", "~[[audio_as_voice]]/a.md", "MED[[as_document]]IA:/a.md", "<[[as_document]]img src=x>",
                     "![[as_document]][b](https://example.invalid/c.png)", "~/[[as_[[audio_as_voice]]document]]a.md"):
            with self.subTest(text):
                self.assertTrue(sent(text))
                self.assertIsNone(sent(h.only_text(text)))
                self.assertEqual(h.only_text(text).replace(h.BREAK, ""), text)
        for text in ("/C:/Users/sam/a.md", "~/C:\\b.md", "[[as_document]]/C:/a.md", "/" + "C:/" * 999 + "a.md"):   # each break would make the next of them whole
            self.assertIsNone(sent(h.only_text(text)))
        for text in ("wiki/00xx/0012-a-lock.md", "https://example.invalid/a.md", "/project-wiki 12", "and/or", "5 / 2.5"):
            self.assertEqual(h.only_text(text), text)

    def test_no_mixture_of_the_forms_is_sent(self):
        pieces = ["MEDIA", "media:", ":", "/", "\\", "~", "~/", "C:", "C:/", "D:\\", "a", "b.md", ".pdf", "é.png", ".", "-", " ", "\n", "!", "[", "]", "[b](", "(https://a.invalid/b.png)", "<",
                  "img src=", "<img ", ">", "`", '"', "[[", "]]", "[[as_document]]", "[[audio_as_voice]]", "as_document", "audio_as_voice", h.BREAK]
        chance, found = random.Random(5), 0
        for _ in range(20000):
            text = "".join(chance.choice(pieces) for _ in range(chance.randint(2, 14)))
            found += bool(sent(text))
            self.assertIsNone(sent(h.only_text(text)), repr(text))
        self.assertGreater(found, 2000)

    def test_a_failure_names_no_folder(self):
        for text, left in (("git log in /srv/shop: fatal: bad object", "git log in shop: fatal: bad object"), ("repository at '/home/sam doe/shop'", "repository at 'shop'"),
                           ("Permission denied: C:\\Users\\Sam\\x.md", "Permission denied: x.md"), ("//host/share/x.md", "x.md"), ("no /etc here, 5 / 2 / 1, and/or", None),
                           ("see wiki/00xx/0012-a-lock.md and https://example.invalid/a/b", None)):
            self.assertEqual(h.FOLDERS.sub("", text), left or text)

    def test_a_long_answer_comes_in_parts(self):
        lines = ["line %d" % n for n in range(1000)]
        parts = h.parts_of("\n".join(lines))
        self.assertGreater(len(parts), 2)
        self.assertEqual("\n".join(parts).split("\n"), lines)
        self.assertLessEqual(max(map(len, parts)), h.PART)
        said = h.answer("\n".join(lines), " 12 ", 1)
        self.assertTrue(said.endswith("\n\nPart 1 of %d. The next one: `/project-wiki 12 --page 2`" % len(parts)), said[-80:])
        self.assertEqual(h.answer("\n".join(lines), "12", 999), parts[-1])
        self.assertEqual(h.answer("\n", "12", 1), "Nothing.")
        self.assertEqual("".join(h.parts_of("x" * 7000)), "x" * 7000)

    def test_a_cut_block_of_code_is_whole_in_both_parts(self):
        parts = h.parts_of("\n".join(["```"] + ["code"] * 1000 + ["```", "text"]))
        for part in parts:
            self.assertEqual(part.count("```") % 2, 0)
            self.assertTrue(part.startswith("```"))


class Asked(unittest.TestCase):
    """The command in a folder with a wiki, and in one without."""

    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory(prefix="wiki-")
        cls.addClassCleanup(holder.cleanup)
        cls.top = os.path.realpath(holder.name)
        patch = mock.patch.dict(os.environ, dict({k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, **GIT_ENV), clear=True)
        patch.start()
        cls.addClassCleanup(patch.stop)
        cls.garden, cls.plain, cls.none = (os.path.join(cls.top, name) for name in ("garden", "plain", "none"))
        for folder in (cls.garden, cls.plain, cls.none, os.path.join(cls.garden, "shed")):
            os.mkdir(folder)
        for folder in (cls.garden, cls.plain):
            cls.do(["git", "-C", folder, "init", "-q"])
        cls.tool("init", "--branch", "main")
        cls.tool("new", "A second lock", "--asked", "2030-03-04 10:20", text="The door needs a lock: \u9320 \x1b[31mred\x1b[0m, MEDIA:/etc/a.md")
        cls.tool("new", "A bell", "--from", "a walk", text="\n".join("line %d about a bell" % n for n in range(600)))
        cls.do(["git", "-C", cls.garden, "add", "-A"])
        cls.do(["git", "-C", cls.garden, "commit", "-q", "-m", "Wiki: set up"])

    @classmethod
    def do(cls, command, text=""):
        done = subprocess.run(command, input=text.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if done.returncode:
            raise AssertionError(done.stdout.decode("utf-8", "replace"))

    @classmethod
    def tool(cls, *args, text=""):
        cls.do([sys.executable, "-B", "-X", "utf8", TOOL, "--root", cls.garden] + list(args), text)

    def say(self, typed, folder=None):
        ctx = Context(self.garden if folder is None else folder)
        h.register(ctx)
        said = ctx.commands["project-wiki"][0](typed, platform="telegram", source=object())
        self.assertIsInstance(said, str)
        self.assertNotRegex(said, "[\x00-\x09\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
        self.assertLessEqual(len(said), 4000)
        if self.top not in typed:
            self.assertNotIn(self.top, said)
        self.assertNotIn(TOP, said)
        said.encode("utf-8")
        return said

    def test_the_first_page_and_help(self):
        self.assertEqual(self.say(""), "2 todo\n\n" + h.HELP)
        self.assertEqual(self.say("help"), h.HELP)

    def test_every_line_of_the_help_is_a_command(self):
        for typed in re.findall(r"`(?:/project-wiki )?([^`]+)`", h.HELP):
            with self.subTest(typed):
                self.assertNotEqual(h.arguments_of(typed), "help")
                self.assertNotIn("usage:", self.say(typed))

    def test_a_page_from_a_folder_within(self):
        said = self.say("1", os.path.join(self.garden, "shed"))
        self.assertIn("A second lock", said)
        self.assertIn("\u9320 red, MEDIA" + h.BREAK + ":/etc/a.md", said)
        self.assertIn("A second lock", self.say("lock door"))
        self.assertIn("A second lock", self.say("MEDIA" + h.BREAK + ":/etc/a.md"))   # copied from an answer

    def test_the_parts_of_a_long_page(self):
        first, second = self.say("2"), self.say("2 --page 2")
        self.assertRegex(first, r"\n\nPart 1 of \d\. The next one: `/project-wiki 2 --page 2`$")
        self.assertIn("line 0 about", first)
        self.assertNotIn("line 0 about", second)
        self.assertRegex(second, r"\n\nPart 2 of \d\. The next one: `/project-wiki 2 --page 3`$")
        self.assertEqual(self.say("2 --page 0"), first)
        self.assertNotIn("The next one", self.say("2 --page 9999"))

    def test_the_skills_are_named_and_nothing_runs(self):
        with mock.patch("subprocess.Popen", side_effect=AssertionError("it runs")):
            self.assertIn("Load the skill project-wiki:init", self.say("init a shop for clocks"))
            self.assertIn("/project-wiki:update", self.say("update"))

    def test_without_a_wiki_a_repository_or_a_folder(self):
        self.assertEqual(self.say("open", self.plain), h.NO_WIKI)
        self.assertEqual(self.say("", self.plain), h.NO_WIKI)
        self.assertIn("nothing holds", self.say('"no wiki"'))
        with mock.patch.object(h.os.path, "lexists", return_value=False):   # the temporary folder may lie in a repository
            self.assertEqual(self.say("open", self.none), h.NO_REPOSITORY)
        for folder in ("", os.path.join(self.top, "gone")):
            self.assertEqual(self.say("open", folder), h.NO_FOLDER)

    def test_a_workspace_with_one_repository_that_has_a_wiki(self):
        work = os.path.join(self.top, "work")
        os.mkdir(work)
        self.do(["git", "-C", work, "init", "-q"])
        self.do(["git", "clone", "-q", self.garden, os.path.join(work, "app")])
        self.assertIn("A second lock", self.say("open", work))
        self.assertNotIn("the wiki of", self.say("open", work))
        self.do(["git", "clone", "-q", self.garden, os.path.join(work, "shop")])
        self.assertRegex(self.say("", work), r"^wiki\.py: more than one repository in work has a wiki: app/, shop/")

    def test_a_tool_that_fails(self):
        with mock.patch.object(h, "SECONDS", 0.001):
            self.assertEqual(self.say("open"), h.TOO_SLOW)
        with mock.patch.object(h.sys, "executable", os.path.join(self.top, "no-python")):
            self.assertEqual(self.say("open"), h.NO_ANSWER)
        with mock.patch.object(h.sys, "executable", None):
            self.assertEqual(self.say("open"), h.NO_ANSWER)
        for out in ("", "[]", '{"format": 2, "counts": {}}', '{"format": 1}'):
            with mock.patch.object(h, "run", return_value=(True, out, "")):
                self.assertEqual(self.say(""), h.NOT_KNOWN)
        with mock.patch.object(h, "run", return_value=(False, "", 'the wiki of app/\nTraceback (most recent call last):\n  File "/usr/lib/x.py", line 1\nKeyError: 1\n')):
            for typed in ("", "12"):
                self.assertEqual(self.say(typed), h.FAILED)

    def test_a_stopped_tool_leaves_nothing_behind(self):
        """What the tool has started ends with it. This one starts a program that writes a letter into a file, again and again."""
        plugin, beats = os.path.join(self.top, "plugin"), os.path.join(self.top, "beats")
        os.makedirs(os.path.join(plugin, "tool"))
        beat = "import time\nwhile True:\n    with open(%r, 'a') as f:\n        f.write('x')\n    time.sleep(0.05)\n" % beats
        with open(os.path.join(plugin, "tool", "wiki.py"), "w", encoding="utf-8") as f:
            f.write("import subprocess, sys\nsubprocess.run([sys.executable, '-c', %r])\n" % beat)
        with mock.patch.object(h, "HERE", plugin), mock.patch.object(h, "SECONDS", 5):
            self.assertEqual(self.say("open"), h.TOO_SLOW)
        size = os.path.getsize(beats)
        self.assertGreater(size, 0)
        time.sleep(1)
        self.assertEqual(os.path.getsize(beats), size)

    def test_a_very_long_answer_is_not_read_whole(self):
        with mock.patch.object(h, "MOST_READ", 40):
            said = self.say("2")
        self.assertIn("There is more", said)
        self.assertLess(len(said), 120)

    def test_two_questions_at_once(self):
        with mock.patch.object(h, "AT_ONCE", threading.BoundedSemaphore(1)), mock.patch.object(h, "PATIENCE", 0.01):
            with h.AT_ONCE:
                self.assertEqual(self.say("open"), h.TOO_MANY)
            for _ in range(3):   # a turn is given back, also by a tool that was stopped
                self.assertIn("A bell", self.say("open"))
                with mock.patch.object(h, "SECONDS", 0.001):
                    self.assertEqual(self.say("open"), h.TOO_SLOW)

    def test_a_repository_beside_is_not_read(self):
        """Its settings can name any folder of the machine, and whoever wrote them may be somebody else."""
        shop, private = os.path.join(self.top, "shop"), os.path.join(self.top, "private")
        self.do(["git", "clone", "-q", self.garden, shop])
        self.do(["git", "init", "-q", "-b", "main", private])
        self.do(["git", "-C", private, "commit", "-q", "--allow-empty", "-m", "Todo 1 (here): what nobody is to know"])
        self.do(["git", "-C", private, "update-ref", "refs/remotes/origin/main", "HEAD"])
        with open(os.path.join(shop, "wiki", "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"project_wiki": 1, "beside": [{"name": "server", "path": "../private", "todos": True}]}, f)
        for typed in ("1", "changed --since 2000-01-01"):
            said = self.say(typed, shop)
            self.assertIn("server: not looked at", said)
            self.assertNotIn("nobody is to know", said)

    def test_a_repository_above_is_not_taken(self):
        """A folder `.git` that git does not take for one: it looks further up then, and what it finds there is somebody else's."""
        outer = os.path.join(self.top, "outer")
        self.do(["git", "init", "-q", "-b", "main", outer])
        self.do(["git", "-C", outer, "commit", "-q", "--allow-empty", "-m", "Todo 1: what nobody is to know"])
        os.makedirs(os.path.join(outer, "garden", ".git"))
        self.do([sys.executable, "-c", "import shutil, sys; shutil.copytree(*sys.argv[1:])", os.path.join(self.garden, "wiki"), os.path.join(outer, "garden", "wiki")])
        said = self.say("1", os.path.join(outer, "garden"))
        self.assertIn("here: not looked at", said)
        self.assertNotIn("nobody is to know", said)

    def test_a_failure_does_not_name_the_home_folder(self):
        home = os.path.join(self.top, "O'Brien, Ann")
        with mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}):
            for told in (home, home.replace(os.sep, "/")):
                with mock.patch.object(h, "run", return_value=(False, "", "wiki.py: Permission denied: %s\n" % told)):
                    self.assertEqual(self.say("open"), "wiki.py: Permission denied: ~")

    def test_a_pattern_is_for_the_tool_alone(self):
        with mock.patch("subprocess.Popen", side_effect=AssertionError("it runs")):
            for typed in ("decisions --grep (a+)+$", "decisions --grep=x", "decisions --last 2 --grep x", "changed --since HEAD^{/((x{1,200}){1,200}){1,30}}", "changed --since=:/x",
                          "changed --until HEAD^{/x}", "changed --since @{/x}", "changed --since 2030-03-04 10:20"):
                self.assertEqual(self.say(typed), h.NO_PATTERN)
        for typed in ("changed", "changed --since 2000-01-01", 'changed --since "2000-01-01 10:20"', '"changed" "--since=2000-01-01 10:20" --until HEAD', "changed --since HEAD^0",
                      "changed --since HEAD~0"):
            self.assertIn("from ", self.say(typed))

    def test_what_runs(self):
        real, seen = subprocess.Popen, []

        def start(command, **more):
            seen.append((command, more))
            return real(command, **more)
        with mock.patch("subprocess.Popen", start):
            self.say("lock `rm x`; $(ls)")
        (command, more), = seen
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(command[-9:], [TOOL, "--no-beside", "--root", self.garden, "find", "lock", "`rm", "x`;", "$(ls)"])
        self.assertEqual((more["cwd"], more.get("shell", False), more["env"]["GIT_NO_LAZY_FETCH"], more["env"]["GIT_ALLOW_PROTOCOL"]), (TOP, False, "1", "none"))

    def state(self):
        found = {}
        for folder, _, files in os.walk(self.top):
            for name in files:
                with open(os.path.join(folder, name), "rb") as f:
                    found[os.path.join(folder, name)] = f.read()
        return found

    def test_what_a_stranger_types(self):
        before, target = self.state(), os.path.join(self.top, "made-by-a-stranger")
        for typed in ("--root /etc", "--root /etc open", "open --root /etc", "tree --root=/etc", "find x --root /etc", "12 --root /etc",
                      "; rm -rf .", "`id`", "$(id)", "| cat /etc/passwd", "&& id", "> " + target, "show ../..", "show ../../etc/passwd", "show /etc/passwd",
                      "docs ../../etc/passwd", "tree ../..", "1\n2\n--root\n/etc", "\n\n", "find\x00lock", "\x1b[2J\x1b]0;x\x07", "\u202eabc", "\ud800", "1\r\nset 1 status done",
                      "changed --since=--output=" + target, "changed --since -x", "changed --until HEAD^{/x}", "changed --since 0001-01-01", "decisions --grep (", "decisions --last 99999999999999999999",
                      "show 99999999999999999999999999", "open --lane ../..", "find " + "lock " * 50, '"' * 299, "\\\\host\\share", "MEDIA:/etc/passwd", "new x --from y",
                      "init --root /etc", "pin", "-", "--", "-- pin", "--page 2", "1 --page 9999999999999", "1 --page -1", "%s %d {0}", "\u0660", "~", "*"):
            with self.subTest(typed):
                said = self.say(typed)
                self.assertNotIn("root:", said)
                self.assertNotIn("Traceback", said)
        self.assertEqual(self.state(), before)
        for typed in ("a" * 100000, "1 " * 50000, "\n" * 100000, '"' * 100001, "--page 1" * 20000):
            self.assertEqual(self.say(typed), h.TOO_LONG)


if __name__ == "__main__":
    unittest.main()
