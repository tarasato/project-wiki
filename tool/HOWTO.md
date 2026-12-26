# How a page is written

Everything the project knows and still has to do stands in pages under `{folder}/` and `{docs}/`. `{open_list}`, `{docs}/INDEX.md` and every `README.md` and
`waiting.md` in `{folder}/` are made from the pages by `{tool} pin`: never edit them. The **owner** is the person who decides.

## Alone, or with one agent

1. `new "A second lock" --asked "2030-03-04 10:20" < words.txt` makes the page; without words of the owner `new "..." --from "where it was found"`.
2. `set N status in-progress lane a`, do the work, tick its part (`part N K --done`), write what is not finished under Limits
   ("None known." is an answer).
3. `pin`, `git add` the work together with its page and the lists, commit as `Todo N part K: ...`, `check`, push.
4. At the end `set N status done` and `pin` once more, in the last commit of the work.

That is all you need. What follows is the form of the pages, and the rules for several agents at once: there a **lane** is one agent (or person) with a work
tree of its own, and the **lead** is the one that hands out the work and keeps the plan. Alone you are both.

## A todo

```
---
status: in-progress
lane: a
id: 12
note: "part 1 is in; part 2 is next"
title: "A second lock for the garden door"
asked: "2030-03-04 10:20"
binds: ["{docs}/doors-design.md 7"]
---

## Task

**Owner, 2030-03-04 10:20**
> the words as they were written
Translation: "the same in English, when they are not"

## Parts

- [x] part 1: the lock itself
  - built: the door asks for both keys; tests: `door_two_keys`, 12 of 12 runs
- [ ] part 2: the settings file
- [ ] part 3: a picture of it · waits: 8

## Limits

- Not tried on Windows (2030-03-05, lane a).

## Options

- [ ] Keep the old key for a week (open since 2030-03-05). Recommended: yes.
```

- **Status**: `todo`, `designed` (its design is in), `in-progress` (`lane` builds it), `partly` (parts are in, no lane), `done`, `dropped` (the note says why).
- **Heads, in this order**, each only when it holds something: Task, Conditions, Parts, Record, Limits, Options, Readings, See also.
- A box under Options: `(open since DAY)`: work goes on; `(sent since DAY)`: the owner saw it; `(his-alone since DAY)`: only the owner's word moves it. Then
  what you recommend.
- A page over 8,000 bytes is cut by part: `part N K --page`. A sentence that is no longer true stays; a dated correction goes behind it.

## A document: research, design, guide, report

`doc "Which lock works" --kind research --todos 12 --source URL < text` makes `{docs}/<name>-<kind>.md` with its head: `kind`, `title`, `date`, `todos`,
`sources`, `status` (`current`, `outdated`, or `replaced` with `replaced_by: "<path>"`).
- **Research** has `## Question`, `## Answer`, `## What it rests on`, `## Not certain`, and a source at least. `find` first: it may be answered already.
- **A design** says what is there and is used again, the rules with their numbers, the parts in their order and the tests of each. A page names it in plain
  text: {docs}/doors-design.md 7.5.

A picture lies beside the page or the document that shows it: `![the door](door.png)`.

**Decisions**, a file a day: what was decided, by whom and why. **Log**, a file a day: what happened (a round, a check, a fault). Both only grow.

## Who writes what, when: several agents

"In" means on `{remote}/{branch}`.
- The owner asks: the lead makes the page (`new --asked`; on standard input the owner's words, which become the `> ` lines). You find a fault:
  `new --from`, just before the push that brings it.
- You start: read the page and what it `binds`; then, pushed at once, `set N status in-progress lane X`. What only the old `note` says goes into the page
  before you set a new one. Another lane stands in it: take one part, `part N K --page --lane X`; that line is all you write there, the rest goes into the
  new page.
- A part is pushed: `part N K --done`, and under it what was built, its tests by name, its numbers, in the commit of the part. The subject is
  `Todo N part K: ...` and names only todos whose page the push changes. Git keeps the hashes.
- Work that is not ready goes to git too, on a branch `parked/<name>`: after each piece, and before you stop.
- You park or wait, pushed at once: `parked` (`lane X: branch parked/x-3 1a2b3c4d, what of it ran`; what another lane parked stays, yours behind it) or
  `waits_for`. When one part waits and others do not, the wait stands in its line, as in part 3 above.
- "Pushed at once" is a commit of the page alone: commit what you have, `git fetch`, `git checkout --detach {remote}/{branch}`, change the page, `git commit`
  (`Todo N: page: ...`), `check`, `git push {remote} HEAD:{branch}` (refused: `git pull --rebase {remote} {branch}`, `check`, push again), then back to your
  branch and `git rebase {remote}/{branch}`.
- You read somebody's work: `reading`, below. What binds goes under Conditions.
- You find a limit: an item under Limits of your page. In a page nobody holds, also for what your work settles there: one dated item at the end of its Limits
  (of its Task while it is `todo`). About a page another lane holds: a line in your own page that says "todo N".
- It is finished: Limits written ("None known." is an answer), with what is left of `parked`; then `set N status done`, in the last commit of the work.
- You stop, parts stay open: in your last push `set N status partly lane "" note "<what comes next>"` (no part in yet: `designed` or `todo`), and `parked`.
- One writer a page: the lane in `lane`, the lead when there is none. From others come only a start, a reading, that dated item and the line of a part
  they take. Decisions, log, `lanes.md`, `plan.md`, `owner.md` and the owner's answers are the lead's. Nobody changes a reading page.

## The commands

`python3 {tool} COMMAND`, on Windows `py -3 {tool} COMMAND`. Every path is one from the top of the project.
```
open | owner | tree | parked --lane a     open todos; what waits for the owner; the whole wiki; what lies on branches
find lock door --kind research            every page that holds all the words
changed --since 2030-03-04                what is new and what moved; without --since: today
show 12 --head | --refs                   the state and the commits; where else it is named; without either the whole page
decisions --todo 12 | docs doors-design   also --grep WORD, --last 20; the headings of a document
new "A leak in the pipe" --from "found beside todo 12" < text.md
set 12 status in-progress lane a          also waits_for owner,8; "" takes a key out
part 12 4 --add "the settings file" --waits 8     then --done, or --page for a page of its own
reading 12 "part 2" --side security --who "lane b" --read "commit 1a2b3c4d" --verdict "two conditions" < text.md
check && git push {remote} HEAD:{branch}  every push is one line: what the check stops stays here
```
The lead alone: `new "title" --asked "D T" < the owner's words`, `decide "title" --at "D T" --todos 12,8 < text`, `log round "closed" < text`, `pin`
(a made file changed by hand: it saves a copy; carry the lines into the page, run the command it prints, `pin` again, and delete the copy).

## Before a push, after a rebase

Commit, then `check`: it reads HEAD, not what lies uncommitted. Mend every line that begins with E; a W is worth a look; "old" is not yours. Run it again
after every rebase. Two pages of one number (E2): yours takes the next one, by the steps that the line names.

A hash in backticks is a commit of this project; one of another project, or the sum of a file, stands without them. What is right although a line begins
with E gets a line in `{folder}/check-allow.txt`: the number of the check, the file or the hash, and why: `5 3f2a9bc1 a commit of the lock's maker`.

When a rebase stops in a page, never `git checkout --ours` it (a made file: do, and what your commit said goes into the page). Between the marks keep the upper
lines (theirs) and, of the lower ones (yours), only what you added: text under a part below that part's line, an item of a list behind theirs, the link to a
part's own page in place of its line. The marks go. `lane` and `status` taken by two stay theirs, and you tell the lead. Then
`git diff ORIG_HEAD HEAD -- <page>` shows with a `-` every line that went: of yours only `status`, `lane` and `note` may go; put anything else back.
