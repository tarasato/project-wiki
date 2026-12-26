// What `wiki.py list --json` and `find --json` print, and what the pane keeps between two drawings.

export type Todo = {
  number: number
  path: string
  title: string
  status: string
  lane: string
  note: string
  waits_for: string[]
  parts: [number, number] | null
}
export type Doc = { path: string; kind: string; title: string; date: string; status: string; todos: number[] }
export type Decision = { at: string; title: string; todos: number[]; path: string; line: number }
export type LogEntry = { at: string; kind: string; title: string; path: string; line: number }
export type OwnerItem = { kind: string; number: number | null; title: string; text: string; since: string; path: string; line: number }
export type Listing = {
  format: number
  version: string
  tool: string
  folder: string
  open_list: string
  counts: Record<string, number>
  todos: Todo[]
  documents: Doc[]
  decisions: Decision[]
  log: LogEntry[]
  owner: OwnerItem[]
  /** Pages that could not be read, so that nobody takes the rest for whole. */
  faults?: { path: string; line: number; text: string }[]
}
export type Hit = { kind: string; label: string; title: string; path: string; line: number; text: string }

export type Screen = { /** The key of the line that was pressed for it. */ from?: string } & (
  | { kind: 'home' }
  // `of`: owner, working, todos, decisions, log, or "docs <kind>"
  | { kind: 'list'; of: string }
  | { kind: 'found'; args: string[]; hits: Hit[]; more: number }
  | { kind: 'text'; args: string[]; text: string }
)

export type PaneState = {
  /** The screens on the way here; the last one is drawn. */
  stack: Screen[]
  listing: Listing | null
  /** What the tool said when it gave no listing. */
  trouble: string
}

declare module 'claude-code' {
  interface PluginState {
    'project-wiki': { pane: Shaped<PaneState> }
  }
}
