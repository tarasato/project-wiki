---
name: update
description: Brings this project's copy of the wiki's tool and its how-to to the version of the plugin.
disable-model-invocation: true
allowed-tools: Read, Bash(git status --short), Bash(git diff --stat)
---

# Bring the wiki of this project to the version of the plugin

Only a person starts this. If nobody asked for it in this conversation, stop here.

The project has its own copy of the tool and of `HOWTO.md`, so that agents, hooks and machines without the plugin work too. This brings both to the
version of the plugin. The pages are not touched.

**TOOL** stands for this file: `${CLAUDE_PLUGIN_ROOT}/tool/wiki.py`. Write its full path, in quotes, in place of the word. If you read a dollar sign in
that path, your agent did not fill it in: the file then lies two folders above the folder of this SKILL.md, in `tool/`. For `/x/skills/update/SKILL.md` that is
`/x/tool/wiki.py`.

1. `git status --short`. If the tool or the how-to of the wiki lies changed and uncommitted, say so and ask before you go on.
2. From the top of the project (on Windows `py -3` or `python` in place of `python3`):
   `python3 "TOOL" --root . update`
3. Say in a few lines what it printed: the new version, and what it wrote. What it replaced is done: nobody had changed it by hand, so ask nothing about it.
   Only for a file that it says it left, because it was changed by hand:
   - The tool: show the difference to TOOL and ask whether the new one may take its place. Only after a yes take the
     project's copy away and run step 2 again.
   - The how-to, above its marker: compare it with the `HOWTO.md` beside TOOL (there names in braces stand for those of the project), show the
     person what is new, and ask what of it goes in. The project's own rules stand below the marker, where no update touches them; offer to move the
     changes there.
4. `python3 "TOOL" --root . check`. Say what it finds that is new.
5. Show `git diff --stat`. Commit only when the person says so.

If the tool says that the project is newer than the plugin, the plugin is what is old. In a shell, then a new session:

- Claude Code: `claude plugin marketplace update project-wiki && claude plugin update project-wiki@project-wiki`
- Codex: `codex plugin marketplace upgrade project-wiki`, which brings the installed plugin along
- Hermes: `hermes plugins update project-wiki`
