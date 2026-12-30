# Changelog

## 1.2.0 (2026-12-31)

- Claude Code says once a day, when a session starts, that a newer version is out, and how to get it. `NO_PLUGIN_UPDATE_CHECK=1` turns that off.
- `tool/updates.py check` and `update` do it at once, for the agent that installed the plugin.
- Mended: `claude plugin update` alone found nothing new, because it only looks at the copy of the marketplace on the computer. The README and the skill now
  refresh that first.

## 1.1.0 (2026-12-27)

- It installs in Codex and in Hermes too, with the same skills, tool and pages: `plugin.json` in the open format, `.agents/plugins/marketplace.json` and
  `agents/openai.yaml` for Codex, `plugin.yaml` and `__init__.py` for Hermes.
- In Hermes `/project-wiki` answers in a terminal and in a chat, with the same words behind it. It only reads.
- `init` writes its lines for the agents where they are read: `CLAUDE.md`, `AGENTS.md`, or `AGENTS.md` with `@AGENTS.md` in `CLAUDE.md`.
- The skills say where the tool lies for agents that do not fill in the plugin's folder.
- `update` knows the tool of 1.0.0 and brings it to this version. The commands and the pages are as they were.
- New: `--no-beside` leaves out the other repositories that the settings name. The command in Hermes always does.
- Mended: `changed --since` with a day before 1970 said that nothing had changed. A number of thousands of digits in a page or a commit, a day of the year 1, a
  pattern that Python does not take and a clone without the old texts ended the tool with a traceback.

## 1.0.0 (2026-12-26)

The first version.

- `tool/wiki.py`: pages for todos, documents, decisions and the log; lists made from the pages; `find`, `tree`, `changed`; a check before a push.
- `/project-wiki` and a pane beside the chat, both read only.
- `/project-wiki:init` sets a wiki up in a project, `/project-wiki:update` brings its copy of the tool and the how-to to the version of the plugin.
