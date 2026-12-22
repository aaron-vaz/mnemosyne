import { expect, test } from 'claude-code/testing'

import { parseQueue } from '../data'
import type { Decision, Mark, Queue, QueueItem } from '../data'
import type { ProposalsOptions, QueueFilter, Ui } from '../ui'
import { copyCommand, proposalsTab, stateBadge } from './proposals'

const PANE = { plugin: 'mnemosyne-health', surface: 'terminal', component: 'Pane', requestId: 'proposals-test', props: { title: 'Mnemosyne', isFocused: true, bodyColumns: 100, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} } } as const

const HASH = 'a'.repeat(64)
const STAMP = '2026-01-02T03:04:05Z'

type Node = { text: string; props: Record<string, unknown> }
type Found = { findAll: (q: object) => Promise<Node[]>; unmount: () => Promise<void> }
type Taps = { marks: [string, Decision | null][]; copies: string[]; filters: QueueFilter[]; selects: string[] }

const item = (extra: object = {}) => ({
  id: 'b724e008-1',
  source: 'session',
  kind: 'new',
  store: 'private',
  hash: HASH,
  targets: [{ slug: 'prefer-stat-first', private: true }],
  title: 'Prefer stat-first polling',
  reason: 'new-rule',
  reason_text: 'From a session: a new standing rule.',
  numbers: { quotes: 2 },
  verdict: 'keep',
  flags: [],
  note: '',
  change: { fields: [], diff: ['--- a.md', '+++ b.md', '@@ -1,2 +1,2 @@', '+added line', '-removed line', ' same line', 'rename a.md -> archive/a.md'], diff_truncated: false },
  evidence: [{ turn: 3, quote: 'stat first, every 60 s' }],
  ...extra,
})

const queueOf = (items: object[], extra: object = {}): Queue => {
  const parsed = parseQueue(JSON.stringify({ version: 1, filtered: 2, truncated: false, coverage_days: 12, upkeep_ready_on: '2027-01-18', marks_watcher: false, items, ...extra }))
  if (!parsed) throw new Error('fixture')

  return parsed
}

const MIXED = [
  item(),
  item({ id: 'b724e008-2', title: 'Public rule', store: 'public' }),
  item({ id: 'b724e008-3', title: 'Leaky rule', flags: ['leak'] }),
  item({ id: 'm3f9a01b-1', source: 'monitor', kind: 'prune', title: 'long-entry', verdict: null, numbers: { never_surfaced_90d: 1 } }),
]

function options(queue: Queue | null, extra: Partial<ProposalsOptions> = {}): { opts: ProposalsOptions; taps: Taps } {
  const taps: Taps = { marks: [], copies: [], filters: [], selects: [] }
  const opts: ProposalsOptions = {
    queue,
    marks: [],
    selected: null,
    filter: 'all',
    error: '',
    onSelect: id => taps.selects.push(id),
    onFilter: next => taps.filters.push(next),
    onMark: (found: QueueItem, decision) => taps.marks.push([found.id, decision]),
    onCopy: (found, decision) => taps.copies.push(copyCommand(found.id, decision)),
    ...extra,
  }

  return { opts, taps }
}

// A press raised by the element's own handler: found by walking the drawn tree.
function handlers(node: unknown, found: Record<string, () => void> = {}): Record<string, () => void> {
  if (!node || typeof node !== 'object') return found
  const one = node as { props?: { key?: string }; onPress?: unknown; children?: unknown[] }
  if (typeof one.onPress === 'function' && typeof one.props?.key === 'string') found[one.props.key] = one.onPress as () => void
  for (const child of one.children ?? []) handlers(child, found)

  return found
}

// One engine stand-in per test: call the returned function once per drawing.
function board($: never, on: never) {
  let tree: unknown = null
  let current: ProposalsOptions | undefined
  ;(on as (event: string, fn: never) => void)('ui.render', (($: { ui: { resolve: (e: never) => unknown } }, e: unknown) => (tree = proposalsTab($.ui.resolve(e as never) as Ui, current))) as never)

  return async (opts: ProposalsOptions | undefined) => {
    current = opts
    const mounted = (await ($ as { ui: { mount: (e: unknown) => Promise<Found> } }).ui.mount({ ...PANE })) as Found
    const nodes = await mounted.findAll({ type: 'Text' })

    return { mounted, nodes, text: nodes.map(one => one.text).join('\n'), tree }
  }
}

const actionKeys = (tree: unknown) => Object.keys(handlers(tree)).filter(key => !key.startsWith('row-') && !key.startsWith('filter-'))

test('the items sit in two groups with counts and the filter shows one group', async ($, on) => {
  // Given
  const all = options(queueOf(MIXED))
  const upkeep = options(queueOf(MIXED), { filter: 'monitor' })

  // When
  const show = board($ as never, on as never)
  const first = await show(all.opts)
  await first.mounted.unmount()
  const second = await show(upkeep.opts)

  // Then
  expect(first.nodes.filter(one => one.text === 'From sessions' && one.props.weight === 'bold')).toHaveLength(1)
  expect(first.nodes.filter(one => one.text === 'Upkeep' && one.props.weight === 'bold')).toHaveLength(1)
  expect(first.text).toContain('4 waiting · 3 from sessions · 1 upkeep · 2 dropped by the judge')
  expect(second.nodes.filter(one => one.text === 'From sessions' && one.props.weight === 'bold')).toHaveLength(0)
  expect(second.text).toContain('long-entry')
  expect(second.text).not.toContain('Public rule')
  await second.mounted.unmount()
})

test('the segmented filter shows a count on each button and calls back', async ($, on) => {
  // Given
  const { opts, taps } = options(queueOf(MIXED))

  // When
  const { mounted, nodes, tree } = await board($ as never, on as never)(opts)
  handlers(tree)['filter-monitor']?.()
  handlers(tree)['filter-session']?.()

  // Then
  expect(nodes.filter(one => /^ \d$/.test(one.text)).map(one => one.text)).toEqual([' 4', ' 3', ' 1'])
  expect(taps.filters).toEqual(['monitor', 'session'])
  await mounted.unmount()
})

test('the selected item opens in place and the others stay one row', async ($, on) => {
  // Given
  const { opts, taps } = options(queueOf(MIXED), { selected: 'm3f9a01b-1' })

  // When
  const { mounted, text, tree } = await board($ as never, on as never)(opts)
  handlers(tree)['row-b724e008-2']?.()

  // Then
  expect(text).toContain('From a session: a new standing rule.')
  expect(text.match(/From a session: a new standing rule\./g)).toHaveLength(1)
  expect(text).toContain('m3f9a01b-1 · ')
  expect(handlers(tree)['row-m3f9a01b-1']).toBeDefined()
  expect(taps.selects).toEqual(['b724e008-2'])
  await mounted.unmount()
})

test('a row button has the fixed label Open and the file title stays a Text outside it', async ($, on) => {
  // Given
  const { opts } = options(queueOf(MIXED))

  // When
  const { mounted, nodes } = await board($ as never, on as never)(opts)
  const buttons = (await mounted.findAll({ type: 'Button' })).filter(one => String(one.props.key).startsWith('row-'))

  // Then
  expect(buttons.map(one => one.props.label)).toEqual(['Open', 'Open', 'Open', 'Open'])
  expect(buttons.map(one => one.text)).toEqual(['Open', 'Open', 'Open', 'Open'])
  expect(nodes.find(one => one.text === 'Prefer stat-first polling')?.props.weight).toBe('bold')
  await mounted.unmount()
})

test('a removed --- line and an added +++ line inside a hunk keep their sign and are not headers', async ($, on) => {
  // Given
  const diff = ['--- a.md', '+++ b.md', '@@ body @@', '----', '+++ evil', ' same']
  const { opts } = options(queueOf([item({ change: { fields: [], diff, diff_truncated: false } })]))

  // When
  const { mounted, nodes } = await board($ as never, on as never)(opts)
  const found = (needle: string) => nodes.filter(one => one.text === needle)

  // Then
  expect(found('--- a.md')[0]?.props.weight).toBe('bold')
  expect(found('+++ b.md')[0]?.props.weight).toBe('bold')
  expect(found('@@ body @@')[0]?.props.weight).toBe('bold')
  expect(found('---')[0]?.props.color).toBe('error')
  expect(found('-').map(one => one.props.color)).toEqual(['error'])
  expect(found('++ evil')[0]?.props.color).toBe('success')
  expect(found('+').map(one => one.props.color)).toEqual(['success'])
  await mounted.unmount()
})

test('a joined prune diff marks every file header and no content line', async ($, on) => {
  // Given
  const diff = [
    '--- a/kb/x.md', '+++ b/kb/x.md', '@@ -1,2 +1,3 @@', ' keep', '----', '+added', '+++ evil',
    '--- a/kb/y.md', '+++ b/kb/y.md', '@@ -4 +4,2 @@', '-old', '+new', '+++ also',
    'rename kb/z.md -> kb/archive/z.md',
  ]
  const { opts } = options(queueOf([item({ change: { fields: [], diff, diff_truncated: false } })]))

  // When
  const { mounted, nodes } = await board($ as never, on as never)(opts)
  const found = (needle: string) => nodes.filter(one => one.text === needle)

  // Then
  for (const bar of ['--- a/kb/x.md', '+++ b/kb/x.md', '@@ -1,2 +1,3 @@', '--- a/kb/y.md', '+++ b/kb/y.md', '@@ -4 +4,2 @@', 'rename kb/z.md -> kb/archive/z.md']) {
    expect(found(bar).map(one => one.props.weight)).toEqual(['bold'])
  }
  expect(found('---').map(one => one.props.color)).toEqual(['error'])
  expect(found('++ evil').map(one => one.props.color)).toEqual(['success'])
  expect(found('++ also').map(one => one.props.color)).toEqual(['success'])
  expect(found('old').map(one => one.props.color)).toEqual(['error'])
  await mounted.unmount()
})

test('a prune with no salvage is only a rename line and it is a header', async ($, on) => {
  // Given
  const { opts } = options(queueOf([item({ change: { fields: [], diff: ['rename kb/z.md -> kb/archive/z.md'], diff_truncated: false } })]))

  // When
  const { mounted, nodes } = await board($ as never, on as never)(opts)

  // Then
  expect(nodes.find(one => one.text === 'rename kb/z.md -> kb/archive/z.md')?.props.weight).toBe('bold')
  await mounted.unmount()
})

test('field text that starts with dashes or plusses keeps its sign', async ($, on) => {
  // Given
  const change = { fields: [{ name: 'body', before: '---\ntitle', after: '+++ x' }], diff: [], diff_truncated: false }
  const { opts } = options(queueOf([item({ change })]))

  // When
  const { mounted, nodes } = await board($ as never, on as never)(opts)

  // Then
  expect(nodes.filter(one => one.text === '---').map(one => one.props.color)).toEqual(['error'])
  expect(nodes.filter(one => one.text === '+++ x').map(one => one.props.color)).toEqual(['success'])
  await mounted.unmount()
})

test('the heading shows the waiting and unreadable counts from the file when items were dropped', async ($, on) => {
  // Given
  const { opts } = options(queueOf(MIXED, { waiting: 9, invalid: 2 }))

  // When
  const { mounted, text } = await board($ as never, on as never)(opts)

  // Then
  expect(text).toContain('9 waiting · 3 from sessions · 1 upkeep · 2 dropped by the judge · 2 unreadable')
  await mounted.unmount()
})

test('the expanded diff has a sign gutter, bold section bars, chips, quotes and the archive line', async ($, on) => {
  // Given
  const { opts } = options(queueOf(MIXED))

  // When
  const { mounted, nodes, text } = await board($ as never, on as never)(opts)
  const found = (needle: string) => nodes.find(one => one.text === needle)

  // Then
  expect(found('+')?.props.color).toBe('success')
  expect(found('-')?.props.color).toBe('error')
  expect(found('added line')?.props.color).toBe('success')
  expect(found('removed line')?.props.color).toBe('error')
  expect(found('same line')?.props.color).toBeUndefined()
  expect(found('same line')?.props.dimColor).toBe(true)
  for (const bar of ['--- a.md', '+++ b.md', '@@ -1,2 +1,2 @@', 'rename a.md -> archive/a.md']) expect(found(bar)?.props.weight).toBe('bold')
  expect(text).toContain('[quotes 2]')
  expect(text).toContain('turn 3: "stat first, every 60 s"')
  await mounted.unmount()
})

test('a diff-less item shows its fields with the same gutter', async ($, on) => {
  // Given
  const change = { fields: [{ name: 'description', before: 'long text', after: 'short text' }], diff: [], diff_truncated: true }
  const { opts } = options(queueOf([item({ change })]))

  // When
  const { mounted, nodes, text } = await board($ as never, on as never)(opts)

  // Then
  expect(nodes.find(one => one.text === 'long text')?.props.color).toBe('error')
  expect(nodes.find(one => one.text === 'short text')?.props.color).toBe('success')
  expect(text).toContain('description')
  expect(text).toContain('The diff is cut. Review the whole change in a terminal.')
  await mounted.unmount()
})

test('a private item offers both Copy buttons, Reject and Approve and each calls back', async ($, on) => {
  // Given
  const { opts, taps } = options(queueOf(MIXED))

  // When
  const { mounted, tree } = await board($ as never, on as never)(opts)
  handlers(tree).approve?.()
  handlers(tree).reject?.()
  handlers(tree)['copy-accept']?.()
  handlers(tree)['copy-reject']?.()

  // Then
  expect(actionKeys(tree)).toEqual(['copy-accept', 'copy-reject', 'reject', 'approve'])
  expect(taps.marks).toEqual([['b724e008-1', 'accept'], ['b724e008-1', 'reject']])
  expect(taps.copies).toEqual([
    '~/.config/mnemosyne/home/kb/kb-learn review accept -- b724e008-1',
    '~/.config/mnemosyne/home/kb/kb-learn review reject -- b724e008-1',
  ])
  await mounted.unmount()
})

test('a public and a leak item offer Copy only, say why and carry their badge', async ($, on) => {
  // Given
  const cases = [
    { id: 'b724e008-2', warning: 'Public store: accept it in a terminal.', badge: '● terminal' },
    { id: 'b724e008-3', warning: 'Possible leak: review it in a terminal.', badge: '● leak?' },
  ]
  const show = board($ as never, on as never)

  for (const one of cases) {
    // When
    const { opts } = options(queueOf(MIXED), { selected: one.id })
    const { mounted, text, tree } = await show(opts)

    // Then
    expect(actionKeys(tree)).toEqual(['copy-accept', 'copy-reject'])
    expect(text).toContain(one.warning)
    expect(text).toContain(one.badge)
    expect(text).not.toContain('Approve applies')
    await mounted.unmount()
  }
})

test('the state badge follows the mark and the watcher', async ($, on) => {
  // Given
  const mark = (decision: Decision, hash = HASH): Mark[] => [{ id: 'b724e008-1', decision, hash, marked_at: STAMP }]
  const idle = queueOf(MIXED, { marks_watcher: false })
  const watching = queueOf(MIXED, { marks_watcher: true })
  const first = idle.items[0]!

  // When
  const badges = [
    stateBadge(first, idle, mark('accept')),
    stateBadge(first, watching, mark('accept')),
    stateBadge(first, watching, mark('reject')),
    stateBadge(first, idle, mark('accept', 'b'.repeat(64))),
    stateBadge(first, idle, []),
    stateBadge(idle.items[1]!, idle, []),
    stateBadge(idle.items[2]!, idle, []),
  ]

  // Then
  expect(badges).toEqual([
    { text: 'approved · next run', color: 'success' },
    { text: 'approved · applying', color: 'success' },
    { text: 'rejected · applying', color: undefined },
    { text: 'stale', color: 'warning' },
    null,
    { text: 'terminal', color: 'warning' },
    { text: 'leak?', color: 'error' },
  ])
})

test('a marked row shows its badge, the state line and Undo mark instead of Approve', async ($, on) => {
  // Given
  const marks: Mark[] = [{ id: 'b724e008-1', decision: 'accept', hash: HASH, marked_at: STAMP }]
  const waiting = options(queueOf(MIXED, { marks_watcher: false }), { marks, doneAt: STAMP })
  const watching = options(queueOf(MIXED, { marks_watcher: true }), { marks: [{ ...marks[0]!, decision: 'reject' }], doneAt: STAMP })
  const show = board($ as never, on as never)

  // When
  const first = await show(waiting.opts)
  handlers(first.tree).undo?.()
  await first.mounted.unmount()
  const second = await show(watching.opts)

  // Then
  expect(first.text).toContain('● approved · next run')
  expect(first.text).toContain('approved, applies at the next run')
  expect(actionKeys(first.tree)).toEqual(['copy-accept', 'copy-reject', 'undo'])
  expect(waiting.taps.marks).toEqual([['b724e008-1', null]])
  expect(second.text).toContain('● rejected · applying')
  expect(second.text).toContain('rejected: applying…')
  await second.mounted.unmount()
})

test('the Approve hint says when the mark applies', async ($, on) => {
  // Given
  const idle = options(queueOf(MIXED, { marks_watcher: false }))
  const watching = options(queueOf(MIXED, { marks_watcher: true }))
  const show = board($ as never, on as never)

  // When
  const first = await show(idle.opts)
  await first.mounted.unmount()
  const second = await show(watching.opts)

  // Then
  expect(first.text).toContain('Approve applies it at the next run.')
  expect(second.text).toContain('Approve applies it within seconds.')
  await second.mounted.unmount()
})

test('a stale mark shows the stale badge and text and offers the buttons again', async ($, on) => {
  // Given
  const marks: Mark[] = [{ id: 'b724e008-1', decision: 'accept', hash: 'b'.repeat(64), marked_at: STAMP }]
  const flagged = options(queueOf([item({ flags: ['mark_stale'] })]), { error: 'Could not save the mark.' })
  const hashed = options(queueOf(MIXED), { marks })
  const show = board($ as never, on as never)

  // When
  const first = await show(hashed.opts)
  await first.mounted.unmount()
  const second = await show(flagged.opts)

  // Then
  for (const shown of [first, second]) {
    expect(shown.text).toContain('● stale')
    expect(shown.text).toContain('The proposal changed after the mark: mark it again.')
    expect(actionKeys(shown.tree)).toEqual(['copy-accept', 'copy-reject', 'reject', 'approve'])
  }
  expect(second.text).toContain('Could not save the mark.')
  await second.mounted.unmount()
})

test('a missing queue says not available yet and the coverage line shows under the groups', async ($, on) => {
  // Given
  const none = options(null)
  const some = options(queueOf(MIXED))
  const show = board($ as never, on as never)

  // When
  const first = await show(none.opts)
  await first.mounted.unmount()
  const second = await show(some.opts)

  // Then
  expect(first.text).toContain('Proposals: not available yet')
  expect(second.text).toContain('Usage upkeep (retag, rewrite, merge, gap) starts when the events log covers 30 days (about 2027-01-18). It covers 12 now.')
  await second.mounted.unmount()
})

test('a mark with no done_at waits for Done in the badge and the state line', async ($, on) => {
  // Given
  const marks: Mark[] = [{ id: 'b724e008-1', decision: 'accept', hash: HASH, marked_at: STAMP }]
  const approved = options(queueOf(MIXED, { marks_watcher: true }), { marks })
  const rejected = options(queueOf(MIXED, { marks_watcher: false }), { marks: [{ ...marks[0]!, decision: 'reject' }] })
  const show = board($ as never, on as never)

  // When
  const first = await show(approved.opts)
  await first.mounted.unmount()
  const second = await show(rejected.opts)

  // Then
  expect(first.text).toContain('● approved · waiting for Done')
  expect(first.text).toContain('approved: waiting for Done')
  expect(second.text).toContain('● rejected · waiting for Done')
  expect(second.text).toContain('rejected: waiting for Done')
  await second.mounted.unmount()
})

test('Done reviewing shows only with a mark and presses onDone', async ($, on) => {
  // Given
  const marks: Mark[] = [{ id: 'b724e008-1', decision: 'accept', hash: HASH, marked_at: STAMP }]
  let presses = 0
  const none = options(queueOf(MIXED), { onDone: () => void presses++ })
  const some = options(queueOf(MIXED), { marks, onDone: () => void presses++ })
  const show = board($ as never, on as never)

  // When
  const first = await show(none.opts)
  const withoutMarks = Object.keys(handlers(first.tree))
  await first.mounted.unmount()
  const second = await show(some.opts)
  handlers(second.tree)['done']?.()

  // Then
  expect(withoutMarks).not.toContain('done')
  expect(Object.keys(handlers(first.tree))).not.toContain('done')
  expect(Object.keys(handlers(second.tree))).toContain('done')
  expect(presses).toBe(1)
  await second.mounted.unmount()
})
