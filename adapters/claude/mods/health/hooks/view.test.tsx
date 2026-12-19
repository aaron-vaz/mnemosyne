import { expect, test } from 'claude-code/testing'

import { parseInsights, parseSnapshot } from './data'
import type { Insights, Snapshot } from './data'
import { TABS, aboveRow, age, cut, pane, sparkline } from './view'
import type { Tab, Ui } from './view'

const NOW = Date.parse('2026-01-02T04:04:05Z')

const card = (id: string, title: string, level: string, reasons: string[] = [], figures: object = {}) => ({ id, title, level, reasons, figures })

const raw = (level: string, extra: object = {}) => ({
  version: 1,
  generated: '2026-01-02T03:04:05Z',
  level,
  cards: [
    card('hooks', 'Hooks', 'warn', ['push-late']),
    card('recording', 'Recording', 'bad', ['log-stale']),
    card('kb-store', 'KB store', 'ok', [], { long_descriptions: 2, duplicate_slugs: 0 }),
  ],
  reason_text: { 'push-late': 'more than 20% of session pushes were late', 'log-stale': 'the newest event is older than 7 days' },
  ...extra,
})

const fullExtra = {
  usage30: {
    days: 30,
    pushes_per_day: [0, 1, 2, 3, 4, 5, 6, 7, ...Array(22).fill(1)],
    searches_per_day: Array(30).fill(2),
    push_latency_ms: { median: 40, p95: 120, n: 9, budget: 500 },
    push_usefulness: { pushed: 10, opened_30min: 4, ratio: 0.4 },
    search_compliance: { sessions_pushed: 5, searched_30min: 3, ratio: 0.6 },
    searches_per_session: 1.5,
  },
  kb: { available: true, total: 10, active: 8, by_type: { feedback: 5, project: 3 }, added_per_week: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11], added_unknown_date: 1, never_surfaced_30d: 2, never_surfaced_90d: 1 },
  reviewer_runs: [{ started: '2026-01-01T00:00:00Z', duration_s: 12, sessions: 3, proposals: 1, failed: 0, status: 'ok' }],
  reviewer_repeat_failures: 2,
}

const snap = (level: string, extra: object = {}): Snapshot => {
  const parsed = parseSnapshot(JSON.stringify(raw(level, extra)))
  if (!parsed) throw new Error('fixture')

  return parsed
}

const insights = (): Insights => {
  const parsed = parseInsights(
    JSON.stringify({
      version: 1,
      top_queries: [{ query: 'hook deadline', n: 7 }],
      top_reads: [{ slug: 'secret-note', private: true, n: 3 }],
      never_surfaced_90d: [{ slug: 'old-entry', private: false }, { slug: 'hidden-entry', private: true }],
    }),
  )
  if (!parsed) throw new Error('fixture')

  return parsed
}

const BASE = { plugin: 'mnemosyne-health', surface: 'terminal' } as const
// Another requestId keeps register.tsx's own Pane hook out of these drawing tests.
const PANE = { ...BASE, component: 'Pane', requestId: 'view-test', props: { title: 'Mnemosyne', isFocused: true, bodyColumns: 100, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} } } as const
const ROW = { ...BASE, component: 'AbovePrompt', props: { hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 4, bodyColumns: 100, scroll: { offset: 0, bodyRows: 4 }, view: {} } } as const

type Draw = ($: { ui: { resolve: (e: never) => unknown } }, e: unknown) => unknown

// A stand-in for the engine: the hook draws what the view returns.
function drawer(fn: (ui: Ui) => unknown): Draw {
  return ($, e) => fn($.ui.resolve(e as never) as Ui)
}

// The engine stand-in can be registered once per test: it draws what `current` says.
function stage($: unknown, on: (event: string, fn: never) => void) {
  const holder: { current: (ui: Ui) => unknown } = { current: () => null }
  on('ui.render', drawer(ui => holder.current(ui)) as never)

  return holder
}

// A press raised by the element's own handler: found by walking the drawn tree.
function handlers(node: unknown, found: Record<string, () => void> = {}): Record<string, () => void> {
  if (!node || typeof node !== 'object') return found
  const item = node as { props?: { key?: string }; onPress?: unknown; children?: unknown[] }
  if (typeof item.onPress === 'function' && typeof item.props?.key === 'string') found[item.props.key] = item.onPress as () => void
  for (const child of item.children ?? []) handlers(child, found)

  return found
}

const texts = async (ui: { findAll: (q: { type: string }) => Promise<{ text: string }[]> }) => (await ui.findAll({ type: 'Text' })).map(item => item.text).join('\n')

test('the row is null for ok, neutral and a missing snapshot', async ($, on) => {
  // Given
  const seen: unknown[] = []
  on('ui.render', drawer(ui => (seen.push(aboveRow(ui, snap('ok'), 80, () => {})), seen.push(aboveRow(ui, snap('neutral'), 80, () => {})), seen.push(aboveRow(ui, null, 80, () => {})), ui.Text({ children: 'x' }))) as never)

  // When
  const mounted = await $.ui.mount({ ...ROW })
  await mounted.unmount()

  // Then
  expect(seen).toEqual([null, null, null])
})

test('the row lists bad cards before warn cards and offers Details', async ($, on) => {
  // Given
  const draw = stage($, on)
  let pressed = 0
  let tree: unknown = null
  draw.current = ui => (tree = aboveRow(ui, snap('bad'), 200, () => { pressed += 1 }))

  // When
  const mounted = await $.ui.mount({ ...ROW })
  const text = await texts(mounted as never)
  const found = handlers(tree)
  found.details?.()

  // Then
  expect(text).toContain('BAD')
  expect(text).toContain('Mnemosyne')
  const body = text.split('\n').find(item => item.includes('Recording')) ?? ''
  expect(body).toContain('Recording: the newest event is older than 7 days · Hooks: more than 20% of session pushes were late')
  expect(await mounted.find({ type: 'Button', text: /Details/ })).toBeDefined()
  expect(Object.keys(found)).toEqual(['details'])
  expect(pressed).toBe(1)
  await mounted.unmount()
})

test('the row cuts to the width with an ellipsis', async ($, on) => {
  // Given
  on('ui.render', drawer(ui => aboveRow(ui, snap('bad'), 50, () => {})) as never)

  // When
  const mounted = await $.ui.mount({ ...ROW })
  const text = await texts(mounted as never)

  // Then
  expect(text).toContain('…')
  expect(text).not.toContain('Hooks')
  await mounted.unmount()
  expect(cut('abcdef', 4)).toBe('abc…')
  expect(cut('abc', 4)).toBe('abc')
})

test('a code without a sentence shows the code', async ($, on) => {
  // Given
  on('ui.render', drawer(ui => aboveRow(ui, snap('bad', { reason_text: {} }), 200, () => {})) as never)

  // When
  const mounted = await $.ui.mount({ ...ROW })

  // Then
  expect(await texts(mounted as never)).toContain('Recording: log-stale')
  await mounted.unmount()
})

test('tab labels carry no digits, the hotkeys are 1 to 4 and the selected tab is underlined', async ($, on) => {
  // Given
  const draw = stage($, on)
  const picked: Tab[] = []
  let tree: unknown = null
  draw.current = ui => (tree = pane(ui, snap('warn', fullExtra), insights(), 'usage', tab => picked.push(tab), NOW, { showNever: false, onToggleNever: () => {} }))

  // When
  const mounted = await $.ui.mount({ ...PANE })
  const buttons = await (mounted as never as { findAll: (q: { type: string }) => Promise<{ key?: string; props: { label?: string; hotkey?: string; variant?: string } }[]> }).findAll({ type: 'Button' })
  const tabs = buttons.filter(button => button.key?.startsWith('tab-'))
  const underlined = await (mounted as never as { findAll: (q: { type: string; text: string }) => Promise<{ props: { underline?: boolean } }[]> }).findAll({ type: 'Text', text: 'Usage' })
  handlers(tree)['tab-reviewer']?.()

  // Then
  expect(tabs.map(button => button.props.label)).toEqual(['Health', 'Usage', 'Knowledge base', 'Reviewer'])
  expect(tabs.map(button => button.props.hotkey)).toEqual(['1', '2', '3', '4'])
  expect(tabs.every(button => !/[0-9]/.test(button.props.label ?? ''))).toBe(true)
  expect(tabs.map(button => button.props.variant)).toEqual(['secondary', 'primary', 'secondary', 'secondary'])
  expect(underlined.some(item => item.props.underline === true)).toBe(true)
  expect(picked).toEqual(['reviewer'])
  await mounted.unmount()
  expect(TABS.map(item => item.label).join('')).not.toMatch(/[0-9]/)
})

test('every tab draws for full data, empty data and missing insights', async ($, on) => {
  // Given
  const states = [
    { name: 'full', data: snap('warn', fullExtra), more: insights() },
    { name: 'empty', data: snap('ok', { cards: [], kb: { available: false } }), more: null },
    { name: 'no-insights', data: snap('warn', fullExtra), more: null },
  ]
  const draw = stage($, on)
  for (const state of states) {
    for (const item of TABS) {
      draw.current = ui => pane(ui, state.data, state.more, item.id, () => {}, NOW, { showNever: true, onToggleNever: () => {} })

      // When
      const mounted = await $.ui.mount({ ...PANE })
      const text = await texts(mounted as never)

      // Then
      expect(text).toContain('Mnemosyne')
      expect(text).toContain('kb/mnemosyne status')
      if (state.name === 'no-insights' && item.id === 'usage') expect(text).toContain('Top queries: not available yet')
      if (state.name === 'no-insights' && item.id === 'kb') expect(text).toContain('Never-surfaced list: not available yet')
      if (state.name === 'full' && item.id === 'usage') {
        expect(text).toContain('hook deadline')
        expect(text).toContain('secret-note (private)')
        expect(text).toContain('Push usefulness: 40%')
        expect(text).toContain('median 40 ms, p95 120 ms, budget 500 ms')
      }
      if (state.name === 'full' && item.id === 'kb') {
        expect(text).toContain('hidden-entry (private)')
        expect(text).toContain('Long descriptions: 2')
      }
      if (state.name === 'full' && item.id === 'reviewer') {
        expect(text).toContain('Sessions that failed repeatedly: 2')
        expect(text).toContain('2026-01-01T00:00:00Z')
      }
      if (state.name === 'full' && item.id === 'health') {
        expect(text).toContain('more than 20% of session pushes were late.')
        expect(text).toContain('1 h ago')
      }
      await mounted.unmount()
    }
  }
})

test('an old snapshot without the new keys says not available yet', async ($, on) => {
  // Given
  const old = parseSnapshot(JSON.stringify(raw('warn')))
  const draw = stage($, on)
  for (const id of ['usage', 'kb', 'reviewer'] as const) {
    draw.current = ui => pane(ui, old, null, id, () => {}, NOW, { showNever: false, onToggleNever: () => {} })

    // When
    const mounted = await $.ui.mount({ ...PANE })

    // Then
    expect(await texts(mounted as never)).toContain('not available yet')
    await mounted.unmount()
  }
})

test('a missing snapshot tells the person what to run', async ($, on) => {
  // Given
  on('ui.render', drawer(ui => pane(ui, null, null, 'health', () => {}, NOW, { showNever: false, onToggleNever: () => {} })) as never)

  // When
  const mounted = await $.ui.mount({ ...PANE })
  const text = await texts(mounted as never)

  // Then
  expect(text).toContain('missing')
  expect(text).toContain('kb/mnemosyne status')
  expect(await mounted.find({ type: 'Button' })).toBeUndefined()
  await mounted.unmount()
})

test('the Show toggle calls back and the list stays hidden until shown', async ($, on) => {
  // Given
  const draw = stage($, on)
  let flips = 0
  let tree: unknown = null
  draw.current = ui => (tree = pane(ui, snap('ok', fullExtra), insights(), 'kb', () => {}, NOW, { showNever: false, onToggleNever: () => { flips += 1 } }))

  // When
  const mounted = await $.ui.mount({ ...PANE })
  const text = await texts(mounted as never)
  handlers(tree)['toggle-never']?.()

  // Then
  expect(await mounted.find({ type: 'Button', text: /Show/ })).toBeDefined()
  expect(text).not.toContain('old-entry')
  expect(flips).toBe(1)
  await mounted.unmount()
})

test('sparkline scales to the maximum and age words read well', async () => {
  // Given
  // pure functions, no setup

  // When
  const lines = [sparkline([0, 1, 7]), sparkline([0, 0]), sparkline([])]
  const ages = [age(30), age(600), age(7200), age(86400 * 3)]

  // Then
  expect(lines).toEqual(['▁▂█', '▁▁', ''])
  expect(ages).toEqual(['just now', '10 min ago', '2 h ago', '3 d ago'])
})
