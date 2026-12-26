// Text of a project is data: it is drawn as text and can neither color, move nor hide anything on the screen.

// Escape sequences go whole, then the control characters that are left and those that turn the direction of writing round.
const ESCAPES = /\u001b(?:\[[0-?]*[ -/]*[@-~]|\][^\u0007\u001b]*(?:\u0007|\u001b\\)?|[@-Z\\-_])/g
const CONTROLS = /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/g
const HALVES = /[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/g

export const clean = (text: string): string =>
  text.replace(/\r\n?/g, '\n').replace(ESCAPES, '').replace(CONTROLS, '').replace(/\t/g, '  ').replace(HALVES, '\ufffd')

export const oneLine = (text: string): string => clean(text).replace(/\s+/g, ' ').trim()

const NO_WIDTH = /\p{Mn}|\p{Me}|\p{Cf}/u
const WIDE = /[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe6f\uff00-\uff60\uffe0-\uffe6]|\p{Emoji_Presentation}|[\u{20000}-\u{3fffd}]/u

const widthOf = (character: string): number => (NO_WIDTH.test(character) ? 0 : WIDE.test(character) ? 2 : 1)

/** The cells a line takes in a terminal. */
export const width = (text: string): number => Array.from(text).reduce((sum, one) => sum + widthOf(one), 0)

/** One line of at most `columns` cells. */
export const fit = (text: string, columns: number): string => {
  const line = oneLine(text)
  if (width(line) <= columns) return line
  let out = ''
  let room = columns - 1
  for (const one of Array.from(line)) {
    room -= widthOf(one)
    if (room < 0) break
    out += one
  }
  return columns > 0 ? out.trimEnd() + '\u2026' : ''
}

const MAX_LINES = 80
const MAX_LETTERS = 8000

/** The answer of a command in the chat; a long one ends with where the rest is. */
export const shorten = (text: string, typed: string): string => {
  const lines = text.trimEnd().split('\n')
  let letters = 0
  let shown = 0
  while (shown < lines.length && shown < MAX_LINES && (letters += lines[shown]!.length + 1) <= MAX_LETTERS) shown++
  if (shown === lines.length) return lines.join('\n')
  const head = shown === 0 ? [lines[0]!.slice(0, MAX_LETTERS)] : lines.slice(0, shown)
  return [...head, '', `... ${lines.length - shown} more lines. All of it: /project-wiki, then "${typed}" in the field of the pane.`].join('\n')
}

export type Look = 'head' | 'plain' | 'done' | 'dim'
export type Run = { look: Look; text: string }

// The pane draws at most so much of one page; Claude Code draws 100,000 characters of a tree.
const MAX_DRAWN = 80000

/** A page cut into runs of lines that look the same: headings, ticked boxes, the head of the page, the rest. */
export const runsOf = (text: string): Run[] => {
  const all = clean(text).trimEnd()
  const lines = all.slice(0, MAX_DRAWN).split('\n')
  if (all.length > MAX_DRAWN) lines.push('', '... the rest is in the file.')
  const runs: Run[] = []
  let isHead = lines[0] === '---'
  let isFence = false
  lines.forEach((line, at) => {
    const isMark = /^\s*(```|~~~)/.test(line)
    const look: Look =
      isHead && /^title: /.test(line) ? 'head' : isHead || isMark ? 'dim' : isFence ? 'plain' : /^#{1,6} /.test(line) ? 'head' : /^\s*[-*] \[x\] /i.test(line) ? 'done' : 'plain'
    if (isMark && !isHead) isFence = !isFence
    if (isHead && at > 0 && line === '---') isHead = false
    const last = runs[runs.length - 1]
    if (last?.look === look) last.text += '\n' + line
    else runs.push({ look, text: line })
  })
  return runs
}
