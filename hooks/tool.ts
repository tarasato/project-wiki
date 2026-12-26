// Runs the plugin's own tool/wiki.py, with a list of arguments and without a shell, for the project the session is in.
import type { EngineInterface } from 'claude-code'

import type { Hit, Listing } from '../types'
import { clean } from './text'

/** `text` is all that the tool said, `out` only its standard output. */
export type Answer = { isDone: boolean; text: string; out: string }

const PYTHONS = [['python3'], ['python'], ['py', '-3']]
const IS_NEW_ENOUGH = 'import sys; print(sys.version_info >= (3, 9))'
let python: readonly string[] | undefined

export const NO_PYTHON = 'project-wiki needs Python 3.9 or newer: neither python3, python nor py -3 answers with one.'
export const NO_WIKI = 'This project has no wiki yet. /project-wiki:init makes one.'

// It starts in the plugin's folder, not in the project's: Windows looks for a program in the current folder first, and
// a file that lies in the project is never to be run.
function run($: EngineInterface, argv: readonly string[]) {
  return $.process.run(argv, { cwd: $.plugin.root, env: { PYTHONUTF8: '1' }, timeoutMs: 60_000 })
}

async function findPython($: EngineInterface): Promise<readonly string[] | undefined> {
  for (const words of PYTHONS) {
    const found = await run($, [...words, '-c', IS_NEW_ENOUGH]).catch(() => undefined)
    if (found?.exitCode === 0 && found.stdout.trim() === 'True') return words
  }
  return undefined
}

/** The top of the work tree the session is in. `$.session.repo()` would name the main one when it is in another. */
async function projectOf($: EngineInterface): Promise<string> {
  const here = await $.session.root()
  const copy = await $.vcs.detect({ path: here }).catch(() => null)
  return copy?.root ?? here
}

export async function ask($: EngineInterface, args: readonly string[]): Promise<Answer> {
  python ??= await findPython($)
  if (python === undefined) return { isDone: false, text: NO_PYTHON, out: '' }
  try {
    const said = await run($, [...python, '-B', `${$.plugin.root}/tool/wiki.py`, '--root', await projectOf($), ...args])
    // Which repository of a workspace is meant is said to agents, who then work in it; no page needs it.
    const text = [said.stdout, said.stderr.replace(/^the wiki of .*\/\r?\n/, '')].map(part => clean(part).trimEnd()).filter(part => part !== '')
    return { isDone: said.exitCode === 0, text: text.join('\n'), out: said.stdout }
  } catch (error) {
    python = undefined // it may have been taken away since; the next call looks again
    return { isDone: false, text: `project-wiki: the tool did not answer: ${clean(error instanceof Error ? error.message : String(error))}`, out: '' }
  }
}

async function read<T>($: EngineInterface, args: readonly string[]): Promise<T | string> {
  const { isDone, text, out } = await ask($, args)
  try {
    const value = JSON.parse(out) as T & { format?: number }
    return value.format === 1 ? value : 'project-wiki: the tool answered in a form that this version does not know.'
  } catch {
    return isDone ? 'project-wiki: the tool gave no list that can be read.' : text
  }
}

export function list($: EngineInterface) {
  return read<Listing>($, ['list', '--json'])
}
export function find($: EngineInterface, args: readonly string[]) {
  return read<{ hits: Hit[]; more: number }>($, [...args, '--json'])
}

/** The one line for who typed a blank in place of the colon: the two skills have the command's name in front of theirs. Nothing is run for it. */
export const skillMeant = (typed: string): string | undefined => {
  const word = /^\s*(?:(init)(?:\s.*)?|(update)\s*)$/s.exec(typed)
  return word === null ? undefined : `With a colon it is a skill, and only you start it: /project-wiki:${word[1] ?? word[2]}`
}

// Only these are passed on, and none of them writes. Behind the first three no word can follow, so "open the door" is looked for.
const NO_WORDS = ['open', 'changed', 'parked']
const READING = [...NO_WORDS, 'find', 'tree', 'owner', 'decisions', 'docs', 'show']

/** What was typed behind /project-wiki, or into the field, as arguments of the tool; none for the pane itself, 'help' for the list of words. */
export const argumentsOf = (typed: string): string[] | 'help' => {
  const words = Array.from(typed.matchAll(/"([^"]*)"|(\S+)/g), m => m[1] ?? m[2] ?? '').filter(word => word !== '')
  const [first, second] = words
  if (first === undefined) return []
  const isAlone = second === undefined || second.startsWith('-')
  if ((isAlone && (first === 'help' || first === 'find')) || first.startsWith('-')) return 'help'
  const page = /^#?(\d+(?:\/\w+)?)$/.exec(first)
  if (page !== null && isAlone) return ['show', page[1]!, ...words.slice(1)]
  if (!READING.includes(first)) return ['find', ...words]
  return NO_WORDS.includes(first) && !isAlone ? ['find', ...words] : words
}
