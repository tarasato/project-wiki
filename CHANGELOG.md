# Changelog

## 1.1.0 (2026-12-27)

- It installs in Codex and in Hermes too, with the same skills, tool and pages: `plugin.json` in the open format, `.agents/plugins/marketplace.json` and
  `agents/openai.yaml` for Codex, `plugin.yaml` and `__init__.py` for Hermes.
- In Hermes `/project-wiki` answers in a terminal and in a chat, with the same words behind it. It only reads.
- `init` writes its lines for the agents where they are read: `CLAUDE.md`, `AGENTS.md`, or `AGENTS.md` with `@AGENTS.md` in `CLAUDE.md`.
- The skills say where the tool lies for agents that do not fill in the plugin's folder.
- `update` knows the tool of 1.0.0 and brings it to this version. The commands and the pages are as they were.

## 1.0.0 (2026-12-26)

The first version.

- `tool/wiki.py`: pages for todos, documents, decisions and the log; lists made from the pages; `find`, `tree`, `changed`; a check before a push.
- `/project-wiki` and a pane beside the chat, both read only.
- `/project-wiki:init` sets a wiki up in a project, `/project-wiki:update` brings its copy of the tool and the how-to to the version of the plugin.
