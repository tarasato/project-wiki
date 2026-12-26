# Project Wiki

A plugin for Claude Code that keeps the wiki of a project inside the project's own git repository: todos and their progress, research, designs, decisions,
the log and the plan are plain Markdown pages. The lists are made from the pages by a script, and a check stops a push whose pages do not say what the work
says. It was made for projects in which several Claude Code agents work at once, and serves one person with one agent as well.

## Install

At the prompt of Claude Code in a terminal:

```
/plugin install project-wiki --marketplace tarasato/project-wiki
```

From a shell:

```
claude plugin install project-wiki --marketplace tarasato/project-wiki
```

Or in two steps: `/plugin marketplace add tarasato/project-wiki`, then `/plugin install project-wiki@project-wiki`.

## The first five minutes

1. Open Claude Code in your repository and type `/project-wiki:init`. It looks at what is there, says what it would make, and asks what it cannot know. An
   existing `docs/` folder is used as it is; if it has an index file of its own, you are asked what becomes of it. The open items of an old `TODO.md` can
   come in as pages. It writes over nothing and commits only when you say so.
2. Type `/project-wiki`. The pane beside the chat shows what waits for you, what is being worked on, the other open todos, the documents, decisions and log.
3. Say "make a todo for a second lock on the garden door". Claude writes the page, and the open pane shows it.
4. Type `/project-wiki lock` to find it again.

## What a page looks like

```
---
status: in-progress
lane: a
id: 12
note: "part 1 is in; part 2 is next"
title: "A second lock for the garden door"
---

## Task

**Owner, 2030-03-04 10:20**
> The garden door needs a second lock.

## Parts

- [x] part 1: the lock itself
- [ ] part 2: the settings file
```

## What it holds

| Kind | Where |
|---|---|
| a todo, a page each | `wiki/00xx/0012-a-second-lock.md` |
| research, designs, guides, reports | `docs/` when the project has one, else `wiki/docs/` |
| decisions and log, a file a day | `wiki/decisions/`, `wiki/log/` |
| the order of work, what waits for the owner, who does what | `wiki/plan.md`, `owner.md`, `lanes.md` |
| lists made from the pages, never edited | `TODO.md`, `docs/INDEX.md`, the `README.md` files in `wiki/` |
| how a page is written, for people and agents | `wiki/HOWTO.md`; your own rules go below its marker |

## The commands

`/project-wiki` opens the pane at its first page, with words behind it at what they ask for. It works while Claude is working, too: the pane comes at once, the
model is not asked and does not see it. It only reads. Where there is no pane (`claude -p`) the answer is text.

| Type | For |
|---|---|
| `/project-wiki 12` | page 12 |
| `/project-wiki garden lock` | every page that holds both words |
| `/project-wiki tree`, `open`, `owner`, `changed`, `decisions`, `docs`, `show NAME`, `parked` | the command of the tool with that name |
| `/project-wiki help` | all of these with examples |

The two skills have a colon in their names, `/project-wiki:init` and `/project-wiki:update`. With a blank in its place the command only says so; with
`claude -p` Claude Code takes it for the skill all the same.

In a terminal of 110 columns or more the pane stands beside the chat; in a narrower one it takes the whole window until you press Esc.

| Key in the pane | What it does |
|---|---|
| Tab, Shift+Tab, Enter | walk over the field and the lines, and open one |
| the arrows, Page Up and Down, Home, End | scroll |
| `b`, `h`, `r` | back to the line you came from; the first page; read again |
| Esc, then Ctrl+X Tab | to the prompt, and to the pane again |
| Ctrl+X X | close it |

Its field takes what `/project-wiki` takes. While tools run, an open pane reads the wiki again by itself, every 15 seconds at most, and when Claude has
finished.

**A workspace** that has no wiki itself, but holds one repository that has one, a submodule or a clone in its first level: `/project-wiki` and Claude take that
one, and its pages are committed there. If more than one has a wiki, the tool names them and stops: start Claude Code in the one you mean.

`/project-wiki:init` and `/project-wiki:update` are started by you alone. Agents, scripts and people without the plugin use the project's own copy of the
tool: `python3 wiki/wiki.py --help` (on Windows `py -3` or `python`). Claude finds the wiki by a skill whose description is all that the plugin adds to a
session's context until it is needed.

## Several agents at once

A *lane* is one agent with a work tree of its own; the *lead* hands out the work; the *owner* decides. Each page has one writer at a time, named in its head,
and goes into git with the commit of the work, so two agents rarely touch the same file. What a lane starts, parks or waits for is pushed at once as a commit
of the page alone, so the others see it with `git fetch`. The lists are made anew and never merged by hand.

## The check before a push

`python3 wiki/wiki.py check` reads the commits you are about to push: whether every page can be read, a commit that names a todo changes its page, a number is
used once, links and documents exist, research names its sources. For example:

```
E19 wiki/00xx/0012-a-second-lock.md: no commit of this push changes the page of todo 12: 1a2b3c4d Todo 12: the bolt (write into that page, or name ...)
W12 wiki/00xx/0014-a-bell.md:5: waits for 8, which is done
check: 1 error, 1 warning; brings 2 commits, 1 page, 2 files of code
```

Lines with `E` are to be mended, `W` is worth a look; what was wrong before the wiki began does not count. `/project-wiki:init` offers a `pre-push` hook that
runs it for the branch in the settings. The hook is part of a clone and not of the repository, so each clone needs its own. `git push --no-verify` goes
around it.

The hook and the project's agents run the project's own copy of the tool, `wiki/wiki.py`. That is a program like any other in the repository: in one that you
cloned from somebody else, look at it before you run it. `/project-wiki` and the plugin's skills run the plugin's own tool.

## Settings

`wiki/settings.json`. Each key but `project_wiki` has a default, so the file can stay short: `branch` and `remote` (what counts as finished), `docs` (the
folder of the documents), `open_list` (`TODO.md`), `utc_offset` (`+02:00`; without it the machine's own). The rest stands at the top of `wiki/wiki.py`,
under `DEFAULTS`.

## Update and uninstall

`claude plugin update project-wiki@project-wiki` updates the plugin; `/project-wiki:update` then brings the project's copy of the tool and the how-to along.
What you changed by hand, the tool or the how-to above its marker, is left and named.

`claude plugin uninstall project-wiki@project-wiki` removes the plugin. The pages stay, and so does the project's copy of the tool, which works without it. To
remove the wiki too, delete its folder, the open list, the lines in `CLAUDE.md` and the `pre-push` hook.

## What it does not do

- It is no issue tracker with accounts, assignments or notifications, and it does not talk to GitHub or any other service.
- It does not write pages by itself: Claude or you write them. The check finds what is missing or contradicts, not what is untrue.
- It commits and pushes nothing by itself, and has no web page; `/project-wiki` and the pane do not edit.

**Who can read the pages:** whoever can read the repository. In a public one that is everybody, so keep secrets and private words out of them.

## What it needs

- Claude Code. `/project-wiki` and the pane were made and tried with 2.1.352; older versions may not have them. The skills and the tool do not depend on them.
- Python 3.9 or newer, nothing beside its standard library, and git. Linux, macOS or Windows.

MIT license. Changes: [CHANGELOG.md](CHANGELOG.md).
