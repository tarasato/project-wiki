import { describe, expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'
import type { MockClock } from 'claude-code/testing'

import { clean, fit, runsOf, shorten, width } from './text'
import { argumentsOf, NO_WIKI, skillMeant } from './tool'

const SURFACES = ['terminal', 'desktop', 'vscode', 'mobile'] as const

const LISTING = {
  format: 1, version: '1.0.0', tool: '1.0.0', folder: 'wiki', open_list: 'TODO.md',
  counts: { todo: 1, 'in-progress': 1, partly: 1, done: 40 },
  todos: [
    {
      number: 12, path: 'wiki/00xx/0012-a-lock.md', title: 'A lock', status: 'partly', lane: '', note: 'part 1 is in', waits_for: ['owner', '8'],
      parts: [3, 10],
    },
    { number: 13, path: 'wiki/00xx/0013-a-clock.md', title: 'A clock', status: 'in-progress', lane: 'a', note: '', waits_for: [], parts: null },
    { number: 14, path: 'wiki/00xx/0014-a-hedge.md', title: 'A hedge \u001b[31mred\u001b[0m', status: 'todo', lane: '', note: '', waits_for: [], parts: null },
  ],
  documents: [
    { path: 'wiki/docs/doors-design.md', kind: 'design', title: 'Doors', date: '', status: 'current', todos: [] },
    { path: 'wiki/docs/locks-research.md', kind: 'research', title: 'Which lock works', date: '2030-03-04', status: 'outdated', todos: [12] },
  ],
  decisions: [{ at: '2030-03-04 10:20', title: 'The lock is in', todos: [12], path: 'wiki/decisions/2030-03-04.md', line: 3 }],
  log: [{ at: '2030-03-04 11:00', kind: 'round', title: 'closed', path: 'wiki/log/2030-03-04.md', line: 3 }],
  owner: [
    { kind: 'his-alone', number: 12, title: 'A lock', text: 'Which colour?', since: '2030-03-04', path: 'wiki/00xx/0012-a-lock.md', line: 40 },
    { kind: 'his-alone', number: null, title: '', text: 'The key of the shed', since: '', path: 'wiki/owner.md', line: 3 },
    { kind: 'open', number: 13, title: 'A clock', text: 'Roman figures?', since: '', path: 'wiki/00xx/0013-a-clock.md', line: 20 },
  ],
}
const HITS = {
  format: 1, more: 2,
  hits: [
    { kind: 'todo', label: 'todo 12', title: 'A lock', path: 'wiki/00xx/0012-a-lock.md', line: 14, text: 'the lock itself' },
    { kind: 'research', label: 'research', title: 'Which lock works', path: 'wiki/docs/locks-research.md', line: 3, text: 'three locks' },
  ],
}

type Said = { exitCode?: number; stdout?: string; stderr?: string }
type World = { calls: string[][]; opened: unknown[]; panes: string[]; focused: string[]; isHeadless: boolean; clock: MockClock }

/** The engine and the tool beneath the plugin: `answer` says what the tool prints for a list of arguments. */
const world = (on: On, answer: (args: string[]) => Said, pythons: string[] = ['python3']): World => {
  const seen: World = { calls: [], opened: [], panes: [], focused: [], isHeadless: false, clock: mock.clock(on, { now: Date.UTC(2030, 2, 4) }) }
  on('command.register', () => ({ value: { command: 'project-wiki' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.root', () => ({ value: '/home/sam/garden/shed' }))
  on('vcs.detect', () => ({
    vcs: 'git', root: '/home/sam/garden', mainRoot: '/home/sam/other', revision: null, branch: 'main', defaultBranch: 'main', remote: null,
  }))
  on('turn.complete', (_, e) => ({ text: e.answer }))
  on('tool.call', () => ({ result: 'done' }))
  on('ui.scroll', () => ({}))
  on('ui.close', (_, e) => {
    seen.panes = seen.panes.filter(id => id !== e.id)
    return { value: undefined }
  })
  on('ui.focus', { plugin: '*' }, (_, e) => {
    if (e.element !== undefined) seen.focused.push(e.element)
    return {}
  })
  on('ui.panes', () => ({ value: seen.panes.map(id => ({ id, title: id, isShown: true, isPlaced: true, isFocused: false })) }))
  on('ui.open', (_, e) => {
    seen.opened.push(e)
    if (seen.isHeadless) return { value: { isPlaced: false, reason: 'no-surface' } }
    seen.panes.push(e.id)
    return { value: { isPlaced: true } }
  })
  on('process.run', (_, e) => {
    const isAsked = e.argv.includes('-c')
    if (!pythons.includes(e.argv[0] ?? '')) return { deny: 'no such program' }
    if (!isAsked) seen.calls.push([...e.argv])
    const said = isAsked ? { stdout: 'True\n' } : answer(e.argv.slice(e.argv.indexOf('--root') + 2))
    return { value: { exitCode: 0, stdout: '', stderr: '', isStdoutTruncated: false, isStderrTruncated: false, ...said } }
  })
  return seen
}
const tool = (args: string[]): Said => {
  if (args[0] === 'list') return { stdout: JSON.stringify(LISTING) }
  return { stdout: args[0] === 'find' && args.includes('--json') ? JSON.stringify(HITS) : `said ${args.join(' ')}\n` }
}

const typed = (args: string) =>
  ({ command: 'project-wiki', args, origin: { kind: 'composer' }, presentation: { isFullscreen: true, columns: 120 } }) as const
const paneAt = (bodyColumns: number, placement: 'dock' | 'widget' = 'dock') =>
  ({
    plugin: 'project-wiki', component: 'Pane', requestId: 'project-wiki',
    props: { title: 'Project wiki', isFocused: false, bodyColumns, placement, scroll: { offset: 0, bodyRows: 20 }, view: {} },
  }) as const
const turn = { answer: '', durationMs: 1, isAborted: false, turnId: 't1', reason: 'answer' } as const

describe('what is typed', () => {
  test('becomes a list of arguments, and only a command that reads is passed on', async () => {
    expect(argumentsOf('')).toEqual([])
    expect(argumentsOf('12')).toEqual(['show', '12'])
    expect(argumentsOf('#12/3')).toEqual(['show', '12/3'])
    expect(argumentsOf('12 --head')).toEqual(['show', '12', '--head'])
    expect(argumentsOf('find lock')).toEqual(['find', 'lock'])
    expect(argumentsOf('garden "door lock"')).toEqual(['find', 'garden', 'door lock'])
    expect(argumentsOf('open')).toEqual(['open'])
    expect(argumentsOf('open the door')).toEqual(['find', 'open', 'the', 'door'])
    expect(argumentsOf('changed --since 2030-03-03')).toEqual(['changed', '--since', '2030-03-03'])
    for (const writes of ['set', 'new', 'pin', 'update', 'decide', 'log', 'doc']) expect(argumentsOf(`${writes} 12`)).toEqual(['find', writes, '12'])
    expect(argumentsOf('--root / open')).toBe('help')
    expect(argumentsOf('$(rm x); ls')).toEqual(['find', '$(rm', 'x);', 'ls'])
  })
})

describe('text of a project', () => {
  test('is drawn as text, cut to the room there is', async () => {
    expect(clean('a\u001b[31mred\u001b[0m\u202eb\u0007\r\nc\td')).toBe('aredb\nc  d')
    expect(clean('\u001b]0;title\u0007x')).toBe('x')
    expect(fit('A second lock', 8)).toBe('A secon\u2026')
    expect(width('\u9320 a\u0301b')).toBe(5)
    expect(fit('\u9320\u9320\u9320', 5)).toBe('\u9320\u9320\u2026')
  })
  test('a page is cut into headings, ticked boxes and the rest', async () => {
    const runs = runsOf('---\nid: 1\n---\n\n## Parts\n\n- [x] one\n- [ ] two\n```\n## no heading\n```')
    expect(runs.map(run => run.look)).toEqual(['dim', 'plain', 'head', 'plain', 'done', 'plain', 'dim', 'plain', 'dim'])
  })
  test('a long answer says where the rest is', async () => {
    const long = shorten(Array.from({ length: 200 }, (_, at) => `line ${at}`).join('\n'), 'show 12')
    expect(long.split('\n')).toHaveLength(82)
    expect(long).toEndWith('... 120 more lines. All of it: /project-wiki, then "show 12" in the field of the pane.')
    expect(shorten('short\n', '12')).toBe('short')
  })
})

describe('/project-wiki', () => {
  test('without a screen answers for the person alone, from the plugin\'s own tool and without a shell', async ($, on) => {
    const seen = world(on, args => ({ ...tool(args), stderr: 'the wiki of app/\n' }))
    seen.isHeadless = true
    const said = await $.command.run(typed('12'))
    expect(said).toMatchObject({ text: 'said show 12', isTextDisplayOnly: true })
    expect(said.context).toBeUndefined()
    const [argv] = seen.calls
    expect(argv?.slice(0, 2)).toEqual(['python3', '-B'])
    expect(argv?.[2]).toEndWith('/tool/wiki.py')
    expect(argv?.slice(3)).toEqual(['--root', '/home/sam/garden', 'show', '12'])
    expect((await $.command.run(typed(''))).text).toMatch(/^1 todo · 1 in-progress · 1 partly · 40 done\n\n\/project-wiki /)
    expect((await $.command.run(typed('help'))).text).toMatch(/^\/project-wiki /)
    expect(seen.panes).toEqual([])
  })
  test('with a screen it opens the pane at that page and says nothing that the model could read', async ($, on) => {
    world(on, tool)
    for (const [words, shown] of [['12', 'said show 12'], ['tree research', 'said tree research'], ['lock door', 'lock door: 4 found']] as const) {
      const said = await $.command.run(typed(words))
      expect(said.text).toBeUndefined()
      expect(said.context).toBeUndefined()
      const ui = await $.ui.mount({ ...paneAt(80), surface: 'terminal' })
      expect(await ui.find({ type: 'Text', text: shown })).toBeDefined()
      expect(await ui.find({ key: 'back' })).toBeDefined()
      await ui.unmount()
    }
    const ui = await $.ui.mount({ ...paneAt(80), surface: 'terminal' })
    await ui.press({ key: 'home' })
    expect(await ui.find({ key: 'todo-12' })).toBeDefined()
    await ui.unmount()
  })
  test('runs while Claude works', async ($, on) => {
    let isImmediate: boolean | undefined
    on('command.register', (_, e) => {
      isImmediate = e.immediate
      return { value: { command: e.name } }
    })
    on('session.start', (_, e) => ({ cwd: e.cwd }))
    await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
    expect(isImmediate).toBe(true)
  })
  test('takes the Python that is there', async ($, on) => {
    const seen = world(on, tool, ['py'])
    await $.command.run(typed('tree'))
    expect(seen.calls[0]?.slice(0, 3)).toEqual(['py', '-3', '-B'])
  })
  test('says one line when there is no Python, no wiki or no good settings', async ($, on) => {
    const broken = 'wiki.py: wiki/settings.json: no JSON: line 3\n'
    const seen = world(on, args => ({ exitCode: 1, stderr: args[0] === 'open' ? broken : 'wiki.py: no wiki in /home/sam/garden: make one with: ...\n' }))
    await $.command.run(typed(''))
    const ui = await $.ui.mount({ ...paneAt(80), surface: 'terminal' })
    expect(await ui.find({ type: 'Text', text: NO_WIKI })).toBeDefined()
    await ui.unmount()
    seen.isHeadless = true
    expect((await $.command.run(typed('open'))).text).toBe(broken.trim())
    expect((await $.command.run(typed('tree'))).text).toBe(NO_WIKI)
    expect((await $.command.run(typed(''))).text).toBe(NO_WIKI)
  })
  test('is the one name it takes, also where another plugin has it', async ($, on) => {
    const asked: unknown[] = []
    on('command.register', (_, e) => {
      asked.push([e.name, e.aliases ?? []])
      return { deny: 'it is taken' }
    })
    on('session.start', (_, e) => ({ cwd: e.cwd }))
    on('ui.log', () => ({ value: undefined }))
    await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
    expect(asked).toEqual([['project-wiki', []]])
  })
  test('names the skill when a blank was typed for its colon, and runs nothing', async ($, on) => {
    const seen = world(on, tool)
    const skills = [['init', '/project-wiki:init'], [' init a shop for clocks', '/project-wiki:init'], ['update ', '/project-wiki:update']] as const
    for (const [words, skill] of skills) {
      seen.isHeadless = false
      expect(await $.command.run(typed(words))).toEqual({})
      const ui = await $.ui.mount({ ...paneAt(80), surface: 'terminal' })
      expect(await ui.find({ type: 'Text', text: `With a colon it is a skill, and only you start it: ${skill}` })).toBeDefined()
      await ui.unmount()
      seen.isHeadless = true
      const said = await $.command.run(typed(words))
      expect(said.isTextDisplayOnly).toBe(true)
      expect(said.text).toEndWith(`: ${skill}`)
      expect(said.text?.split('\n')).toHaveLength(1)
      expect(seen.calls).toEqual([])
    }
    for (const words of ['initials', 'update the gate', 'find init', '']) expect(skillMeant(words)).toBeUndefined()
    seen.isHeadless = false
    await $.command.run(typed('init'))
    const ui = await $.ui.mount({ ...paneAt(80), surface: 'terminal' })
    await ui.press({ key: 'back' }) // the lists are read when they are asked for
    expect(await ui.find({ key: 'todo-12' })).toBeDefined()
    await ui.unmount()
  })
  test('without a Python it says so', async ($, on) => {
    world(on, tool, []).isHeadless = true
    expect((await $.command.run(typed('open'))).text).toMatch(/needs Python 3\.9/)
  })
  test('nothing runs before it is called', async ($, on) => {
    const seen = world(on, tool)
    await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
    await $.turn.complete(turn)
    expect(seen.calls).toHaveLength(0)
    expect(seen.opened).toHaveLength(0)
  })
})

describe('the pane', () => {
  test('shows the lists, opens a page and goes back, on every surface', async ($, on) => {
    const seen = world(on, tool)
    for (const surface of SURFACES) {
      await $.command.run(typed(''))
      const ui = await $.ui.mount({ ...paneAt(80), surface })
      const heads = (await ui.findAll({ type: 'Text' })).filter(one => one.props['weight'] === 'bold').map(one => one.text)
      expect(heads).toEqual(['Waits for the owner (2)', 'Being worked on (1)', 'Other open todos (2)', 'Documents (2)', 'Decisions (1)', 'Log (1)'])
      expect((await ui.find({ key: 'todo-12' }))?.text).toMatch(/^12\. A lock {2}partly · 3\/10 · waits for/)
      expect((await ui.find({ key: 'todo-14' }))?.text).toBe('14. A hedge red')
      expect(await ui.find({ type: 'Text', text: 'The key of the shed' })).toBeDefined()
      await ui.press({ key: 'todo-12' })
      expect(await ui.find({ type: 'Text', text: 'said show 12' })).toBeDefined()
      await ui.press({ key: 'back' })
      expect(seen.focused.pop()).toBe('todo-12')
      await ui.press({ key: 'kind-research' })
      expect((await ui.find({ key: 'doc-wiki/docs/locks-research.md' }))?.text).toMatch(/Which lock works {2}outdated 2030-03-04/)
      await ui.press({ key: 'doc-wiki/docs/locks-research.md' })
      expect(await ui.find({ type: 'Text', text: 'said show wiki/docs/locks-research.md' })).toBeDefined()
      await ui.press({ key: 'home' })
      expect(await ui.find({ key: 'back' })).toBeUndefined()
      await ui.unmount()
    }
  })
  test('its field takes words, a number or a command', async ($, on) => {
    world(on, tool)
    for (const surface of ['terminal', 'desktop'] as const) {
      await $.command.run(typed(''))
      const ui = await $.ui.mount({ ...paneAt(60), surface })
      await ui.input({ key: 'words', text: 'lock' })
      expect(await ui.find({ type: 'Text', text: 'lock: 4 found' })).toBeDefined()
      await ui.press({ key: 'hit-0' })
      expect(await ui.find({ type: 'Text', text: 'said show 12' })).toBeDefined()
      await ui.input({ key: 'words', text: 'tree research' })
      expect(await ui.find({ type: 'Text', text: 'said tree research' })).toBeDefined()
      await ui.unmount()
    }
  })
  test('no line is wider than a narrow terminal', async ($, on) => {
    world(on, tool)
    await $.command.run(typed(''))
    for (const columns of [24, 30, 50, 80]) {
      const ui = await $.ui.mount({ ...paneAt(columns), surface: 'terminal' })
      for (const button of await ui.findAll({ type: 'Button' })) expect(width(button.text)).toBeLessThanOrEqual(columns)
      await ui.unmount()
    }
  })
  test('is read anew when a turn of the main conversation ends', async ($, on) => {
    let title = 'A lock'
    const listing = () => ({ stdout: JSON.stringify({ ...LISTING, todos: [{ ...LISTING.todos[0], title }] }) })
    const seen = world(on, args => (args[0] === 'list' ? listing() : tool(args)))
    await $.command.run(typed(''))
    const ui = await $.ui.mount({ ...paneAt(80), surface: 'terminal' })
    title = 'A better lock'
    await $.turn.complete({ ...turn, agentId: 'a1' })
    expect(seen.calls).toHaveLength(1)
    await $.turn.complete(turn)
    expect((await ui.find({ key: 'todo-12' }))?.text).toMatch(/A better lock/)
    await ui.unmount()
  })
  test('is read anew while tools run, but not after each', async ($, on) => {
    const seen = world(on, tool)
    const call = { tool: 'Bash', tool_use_id: 'b1', command: 'ls' } as const
    await $.tool.call(call)
    expect(seen.calls).toHaveLength(0)
    await $.command.run(typed(''))
    await seen.clock.advance(60_000)
    await $.tool.call(call)
    await seen.clock.advance(1000)
    await $.tool.call(call)
    await seen.clock.advance(0)
    expect(seen.calls).toHaveLength(2)
    await seen.clock.advance(60_000)
    await $.tool.call(call)
    await seen.clock.advance(0)
    expect(seen.calls).toHaveLength(3)
  })
  test('as a widget it is a glance, and a project whose wiki went says so', async ($, on) => {
    let isThere = true
    world(on, args => (isThere ? tool(args) : { exitCode: 1, stderr: 'wiki.py: no wiki here: make one with init' }))
    await $.command.run(typed(''))
    const small = await $.ui.mount({ ...paneAt(30, 'widget'), surface: 'desktop' })
    expect(await small.find({ type: 'Text', text: '2 waiting for the owner' })).toBeDefined()
    expect(await small.findAll({ type: 'Button' })).toHaveLength(0)
    await small.unmount()
    isThere = false
    const ui = await $.ui.mount({ ...paneAt(80), surface: 'terminal' })
    await ui.press({ key: 'again' })
    expect(await ui.find({ type: 'Text', text: NO_WIKI })).toBeDefined()
    await ui.unmount()
  })
})
