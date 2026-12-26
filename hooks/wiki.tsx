// The command /project-wiki and the pane beside the chat. Both only read, and nothing runs before the person calls it.
import { atom, read, update } from 'claude-code'
import type { Elements, EngineInterface, Register } from 'claude-code'

import type { Listing, PaneState, Screen } from '../types'
import { fit, oneLine, runsOf, shorten, width } from './text'
import type { Look } from './text'
import { argumentsOf, ask, find, list, NO_WIKI, skillMeant } from './tool'

const PANE = 'project-wiki'
const TITLE = 'Project wiki'
const DEPTH = 20
const DOCKS_FROM = 110 // columns; a narrower terminal seats a pane above the prompt
const EMPTY: PaneState = { stack: [{ kind: 'home' }], listing: null, trouble: '' }
const pane = atom({ plugin: 'project-wiki', key: 'pane' } as const, EMPTY, { shape: 'pane-2' })

const HELP = `/project-wiki                      the pane: what waits for the owner, what is worked on, documents, decisions, log
/project-wiki 12                   page 12 (12/3: its part 3)
/project-wiki lock door            every page that holds both words; also /project-wiki find lock --kind research
/project-wiki tree [5|research]    the whole wiki, todos 500 to 599, or one kind of document
/project-wiki open                 the open todos
/project-wiki owner [all]          what waits for the owner
/project-wiki changed [--since D]  what is new since a day; without a day: today
/project-wiki decisions            the newest decisions; also --todo 12, --last 20
/project-wiki docs [NAME]          the documents, or the headings of one
/project-wiki show NAME            a document or a day by a part of its name
/project-wiki parked               what lies on branches and is not finished`

const isOpen = (status: string) => status !== 'done' && status !== 'dropped'
const top = (state: PaneState): Screen => state.stack[state.stack.length - 1] ?? { kind: 'home' }

// A project without a wiki is no fault: it gets the way to one, in place of a line about the tool.
const friendly = (text: string): string => (/^\S+: .*\bno wiki\b/i.test(text) ? NO_WIKI : text)

async function listingOf($: EngineInterface): Promise<Pick<PaneState, 'listing' | 'trouble'>> {
  const said = await list($)
  if (typeof said === 'string') return { listing: null, trouble: friendly(said) }
  return { listing: { ...said, todos: said.todos.filter(todo => isOpen(todo.status)) }, trouble: '' }
}

/** Runs what a screen was made with. */
async function screenOf($: EngineInterface, args: string[]): Promise<Screen> {
  if (args[0] === 'find' && !args.includes('--json')) {
    const said = await find($, args)
    return typeof said === 'string' ? { kind: 'text', args, text: friendly(said) } : { kind: 'found', args, ...said }
  }
  return { kind: 'text', args, text: friendly((await ask($, args)).text) }
}

const toStart = ($: EngineInterface) => $.ui.scroll({ in: PANE, to: 'start' }).catch(() => undefined)

/** Puts a screen on top; `from` is the line that was pressed for it, to which the way back leads. */
async function go($: EngineInterface, screen: Screen, from = '') {
  await update($, pane, state => ({ ...state, stack: [...state.stack, { ...screen, from }].slice(-DEPTH) }))
  await toStart($)
}

async function back($: EngineInterface) {
  const { from = '' } = top(await read($, pane))
  await update($, pane, state => ({ ...state, stack: state.stack.length > 1 ? state.stack.slice(0, -1) : state.stack }))
  await toStart($)
  if (from === '') return
  await $.ui.scroll({ in: PANE, to: { key: from }, block: 'center' }).catch(() => undefined)
  await $.ui.focus({ requestId: PANE, key: from }).catch(() => undefined)
}

async function home($: EngineInterface) {
  await update($, pane, state => ({ ...state, stack: EMPTY.stack }))
  await toStart($)
}

async function openWith($: EngineInterface, args: string[], from = '') {
  return go($, await screenOf($, args), from)
}

/** The screen of what was typed, on top of those that are open; nothing typed is the first page. */
async function typedInto($: EngineInterface, typed: string) {
  const skill = skillMeant(typed)
  if (skill !== undefined) return go($, { kind: 'text', args: ['help'], text: skill })
  const args = argumentsOf(typed)
  if (args === 'help') return go($, { kind: 'text', args: ['help'], text: HELP })
  return args.length === 0 ? home($) : openWith($, args)
}

/** Reads the lists anew, and the page that is open; whoever went elsewhere meanwhile stays there. */
async function refresh($: EngineInterface) {
  const before = top(await read($, pane))
  const args = 'args' in before && before.args[0] !== 'help' ? before.args : undefined
  const [lists, screen] = await Promise.all([listingOf($), args === undefined ? undefined : screenOf($, args)])
  await update($, pane, state => {
    const now = top(state)
    const isSame = screen !== undefined && 'args' in now && JSON.stringify(now.args) === JSON.stringify(args)
    return { ...state, ...lists, stack: isSame ? [...state.stack.slice(0, -1), { ...screen, from: now.from }] : state.stack }
  })
}

/** Behind a step that may lead to the first page: `init` typed for the skill opens the pane without its lists. */
async function withLists($: EngineInterface, step: Promise<void>) {
  await step
  const state = await read($, pane)
  if (state.listing === null && top(state).kind === 'home') await refresh($)
}

const isOpened = async ($: EngineInterface) => (await $.ui.panes()).some(one => one.id === PANE && one.isPlaced)

// A turn may last for hours, and agents work beside it: while tools run, an open pane is read anew at most this often.
const PAUSE_MS = 15_000
let readAt = 0

async function refreshNow($: EngineInterface, isEnd: boolean) {
  const now = await $.clock.now()
  if ((!isEnd && now - readAt < PAUSE_MS) || !(await isOpened($))) return
  readAt = now
  await refresh($)
}

type Row = { key: string; text: string; aside: string; args: string[] | null }

const day = (at: string) => at.slice(0, 10)

/** The lines of one list, each with what a press on it opens. */
const rowsOf = (listing: Listing, of: string): Row[] => {
  const todos = (isWorked: boolean) =>
    listing.todos
      .filter(todo => (todo.status === 'in-progress') === isWorked)
      .map(todo => ({
        key: `todo-${todo.number}`,
        text: `${todo.number}. ${todo.title}`,
        aside: [
          todo.status === 'todo' || isWorked ? '' : todo.status,
          todo.parts === null ? '' : `${todo.parts[0]}/${todo.parts[1]}`,
          todo.lane === '' ? '' : `lane ${todo.lane}`,
          todo.waits_for.length === 0 ? '' : `waits for ${todo.waits_for.join(', ')}`,
        ].filter(word => word !== '').join(' · '),
        args: ['show', String(todo.number)],
      }))
  if (of === 'working') return todos(true)
  if (of === 'todos') return todos(false)
  if (of === 'owner' || of === 'owner all')
    return listing.owner
      .filter(item => of === 'owner all' || item.kind === 'his-alone' || item.kind === 'waits')
      .map((item, at) => ({
        key: `owner-${at}`,
        text: `${item.number ? `${item.number}. ` : ''}${item.text || item.title}`,
        aside: [item.kind === 'his-alone' || item.kind === 'waits' ? '' : item.kind, item.since && `since ${day(item.since)}`].filter(Boolean).join(' '),
        args: item.number ? ['show', String(item.number)] : null,
      }))
  if (of === 'decisions')
    return listing.decisions.map((one, at) => ({ key: `decision-${at}`, text: `${day(one.at)} ${one.title}`, aside: '', args: ['show', one.path] }))
  if (of === 'log')
    return listing.log.map((one, at) => ({ key: `log-${at}`, text: `${day(one.at)} ${one.kind}: ${one.title}`, aside: '', args: ['show', one.path] }))
  return listing.documents
    .filter(doc => `docs ${doc.kind}` === of)
    .map(doc => ({
      key: `doc-${doc.path}`,
      text: doc.title || doc.path,
      aside: [doc.status === 'current' ? '' : doc.status, day(doc.date)].filter(Boolean).join(' '),
      args: ['show', doc.path],
    }))
}

const HEADS: Record<string, string> = {
  owner: 'Waits for the owner',
  'owner all': 'With the owner, all of it',
  working: 'Being worked on',
  todos: 'Other open todos',
  decisions: 'Decisions',
  log: 'Log',
}
// How many of a list the first screen shows; the rest is one press away.
const SECTIONS = [['owner', 12], ['working', 10], ['todos', 15]] as const
const HISTORY = [['decisions', 5], ['log', 3]] as const

const kindsOf = (listing: Listing): [string, number][] => {
  const counts = new Map<string, number>()
  for (const { kind } of listing.documents) counts.set(kind, (counts.get(kind) ?? 0) + 1)
  // research and design first, other last, the rest by name
  const rank = (kind: string) => (kind === 'research' ? 0 : kind === 'design' ? 1 : kind === 'other' ? 3 : 2)
  return [...counts].sort(([a], [b]) => rank(a) - rank(b) || (a < b ? -1 : 1))
}

const countsOf = (listing: Listing): string =>
  Object.entries(listing.counts).filter(([, count]) => count > 0).map(([status, count]) => `${count} ${status}`).join(' · ')

type Ui = Pick<Elements['terminal'], 'Box' | 'Text' | 'Button' | 'Input'>

const LOOKS: Record<Look, { weight?: 'bold'; dimColor?: boolean }> = { head: { weight: 'bold' }, plain: {}, done: { dimColor: true }, dim: { dimColor: true } }

function drawer($: EngineInterface, { Box, Text, Button }: Ui, columns: number) {
  const head = (text: string) => <Text weight="bold">{fit(text, columns)}</Text>
  const row = ({ key, text, aside, args }: Row) => {
    // The state stands behind the title where there is room for both.
    const room = Math.max(Math.floor(columns * 0.4), columns - width(oneLine(text)) - 2)
    const side = aside !== '' && columns >= 44 ? `  ${fit(aside, room)}` : ''
    // What has no page of its own has nowhere else to be read: it is written out.
    if (args === null) return <Text>{oneLine(text) + side}</Text>
    return (
      <Button key={key} plain onPress={() => openWith($, args, key)}>
        {fit(text, columns - width(side))}
        <Text dimColor>{side}</Text>
      </Button>
    )
  }
  const more = (of: string, label: string) => (
    <Button key={`more-${of}`} plain dimColor onPress={() => go($, { kind: 'list', of }, `more-${of}`)}>
      {fit(label, columns)}
    </Button>
  )
  const section = (listing: Listing, of: string, most: number) => {
    const rows = rowsOf(listing, of)
    const hidden = of === 'owner' ? listing.owner.length - rows.length : 0
    if (rows.length === 0 && hidden === 0) return []
    return [
      <Box flexDirection="column">
        {head(`${HEADS[of] ?? of} (${rows.length})`)}
        {rows.slice(0, most).map(row)}
        {rows.length > most && more(of, `... ${rows.length - most} more`)}
        {hidden > 0 && more('owner all', `${hidden} more that ${hidden === 1 ? 'holds' : 'hold'} up no work`)}
      </Box>,
    ]
  }
  const first = (listing: Listing) => {
    const kinds = kindsOf(listing)
    const faults = listing.faults ?? []
    const isNew = countsOf(listing) === '' && listing.documents.length + listing.decisions.length + listing.log.length === 0
    return (
      <Box flexDirection="column" gap={1}>
        <Text dimColor>{countsOf(listing) || 'no todos yet'}</Text>
        {isNew && <Text>The wiki is empty. Ask Claude for the first page: "make a todo for ..."</Text>}
        {faults.length > 0 && <Text>{faults.map(one => oneLine(`Not read: ${one.path}:${one.line}: ${one.text}`)).join('\n')}</Text>}
        {SECTIONS.flatMap(([of, most]) => section(listing, of, most))}
        {kinds.length > 0 && (
          <Box flexDirection="column">
            {head(`Documents (${listing.documents.length})`)}
            {kinds.map(([kind, count]) => (
              <Button key={`kind-${kind}`} plain onPress={() => go($, { kind: 'list', of: `docs ${kind}` }, `kind-${kind}`)}>
                {fit(`${kind} (${count})`, columns)}
              </Button>
            ))}
          </Box>
        )}
        {HISTORY.flatMap(([of, most]) => section(listing, of, most))}
      </Box>
    )
  }
  const body = (state: PaneState) => {
    const screen = top(state)
    if (screen.kind === 'text')
      return <Box flexDirection="column">{runsOf(screen.text || 'Nothing.').map(({ look, text }) => <Text {...LOOKS[look]}>{text}</Text>)}</Box>
    if (screen.kind === 'found')
      return (
        <Box flexDirection="column">
          {head(`${screen.args.slice(1).join(' ')}: ${screen.hits.length + screen.more} found`)}
          {screen.hits.map((hit, at) => {
            const page = /^todo (\d+(?:\/\w+)?)/.exec(hit.label)
            const label = oneLine(hit.title) === oneLine(hit.label) ? hit.label : `${hit.label}: ${hit.title}`
            return (
              <Box flexDirection="column">
                {row({ key: `hit-${at}`, text: label, aside: '', args: ['show', page?.[1] ?? hit.path] })}
                {hit.text.replace(/^#+ /, '') !== hit.title && <Text dimColor>{'  ' + fit(hit.text, columns - 2)}</Text>}
              </Box>
            )
          })}
          {screen.more > 0 && <Text dimColor>... {String(screen.more)} more: one word more finds less</Text>}
        </Box>
      )
    if (state.listing === null) return <Text>{state.trouble || 'Reading ...'}</Text>
    if (screen.kind === 'home') return first(state.listing)
    const rows = rowsOf(state.listing, screen.of)
    return (
      <Box flexDirection="column">
        {head(`${HEADS[screen.of] ?? screen.of.replace(/^docs /, 'Documents: ')} (${rows.length})`)}
        {rows.length === 0 ? <Text dimColor>None.</Text> : rows.map(row)}
      </Box>
    )
  }
  return body
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const about = {
      description: "The project's wiki: its todos, research, designs, decisions and log",
      argumentHint: '[12 | words | tree | open | owner | changed ...]',
      immediate: true, // people have Claude working for hours: what is typed then answers then
    } as const
    await $.command
      .register({ name: 'project-wiki', ...about })
      .catch(error => $.ui.log(`no command /project-wiki: ${error instanceof Error ? error.message : String(error)}`, { to: 'debug' }))
    return next(e)
  })

  on('command.run', { command: 'project-wiki' }, async ($, e) => {
    if (!(await isOpened($))) await update($, pane, () => EMPTY)
    // Beside the chat it has all the height; above the prompt a third of it, too few lines to read a page.
    const { isFullscreen, columns } = e.presentation
    const seat = isFullscreen ? (columns < DOCKS_FROM ? ({ placement: 'full' } as const) : {}) : { rows: 24 }
    if ((await $.ui.open({ id: PANE, title: TITLE, focus: true, ...seat })).isPlaced) {
      // No text: one that is given while Claude works would go to the model with its next request.
      const lists = skillMeant(e.args) === undefined ? listingOf($).then(said => update($, pane, state => ({ ...state, ...said }))) : undefined
      await Promise.all([typedInto($, e.args), lists])
      return {}
    }
    // No screen for a pane (claude -p): the text is the answer.
    await $.ui.close({ id: PANE }).catch(() => undefined)
    const skill = skillMeant(e.args)
    if (skill !== undefined) return { text: skill, isTextDisplayOnly: true }
    const args = argumentsOf(e.args)
    if (args === 'help') return { text: HELP, isTextDisplayOnly: true }
    if (args.length > 0) return { text: shorten(friendly((await ask($, args)).text) || 'Nothing.', e.args.trim()), isTextDisplayOnly: true }
    const { listing, trouble } = await listingOf($)
    return { text: listing === null ? trouble : `${countsOf(listing) || 'The wiki is empty.'}\n\n${HELP}`, isTextDisplayOnly: true }
  })

  on('turn.complete', async ($, e, next) => {
    const done = await next(e)
    if (e.agentId === undefined) await refreshNow($, true)
    return done
  })
  on('tool.call', async ($, e, next) => {
    const done = await next(e)
    void refreshNow($, false).catch(() => undefined) // the tool's answer does not wait for it
    return done
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button, Input } = $.ui.resolve(e)
    const state = await read($, pane)
    const columns = Math.max(12, e.props.bodyColumns)
    if (e.props.placement === 'widget') {
      const waiting = state.listing === null ? 0 : rowsOf(state.listing, 'owner').length
      return (
        <Box flexDirection="column">
          <Text>{fit(state.listing === null ? state.trouble || TITLE : countsOf(state.listing), columns)}</Text>
          {waiting > 0 && <Text weight="bold">{fit(`${waiting} waiting for the owner`, columns)}</Text>}
        </Box>
      )
    }
    const body = drawer($, { Box, Text, Button, Input } as Ui, columns)
    return (
      <Box flexDirection="column">
        <Input
          key="words"
          label="look for"
          placeholder={fit('words, 12, tree, changed ...', columns - 20)}
          submitLabel="look"
          value=""
          onSubmit={typed => withLists($, typedInto($, typed))}
        />
        <Box flexDirection="row" flexWrap="wrap" gap={2}>
          {state.stack.length > 1 && <Button key="back" plain hotkey="b" onPress={() => withLists($, back($))}>back</Button>}
          {state.stack.length > 1 && <Button key="home" plain hotkey="h" onPress={() => withLists($, home($))}>first page</Button>}
          <Button key="again" plain hotkey="r" onPress={() => refresh($)}>read again</Button>
        </Box>
        {e.props.scroll.bodyRows > 24 && <Text> </Text>}
        <Box flexDirection="column" overflowY="scroll">{body(state)}</Box>
      </Box>
    )
  })
}
