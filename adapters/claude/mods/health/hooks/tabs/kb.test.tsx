import { expect, test } from 'claude-code/testing'

import { parseInsights, parseSnapshot } from '../data'
import type { Snapshot } from '../data'
import type { PaneOptions, Ui } from '../ui'
import { kbTab } from './kb'

const PANE = {
  plugin: 'mnemosyne-health',
  surface: 'terminal',
  component: 'Pane',
  requestId: 'kb-test',
  props: { title: 'Mnemosyne', isFocused: true, bodyColumns: 100, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
} as const

type Finder = {
  findAll: (q: object) => Promise<{ text: string; props: Record<string, unknown> }[]>
  unmount: () => Promise<void>
}

const KB = {
  available: true,
  total: 20,
  active: 15,
  by_type: { feedback: 10, project: 6, reference: 4 },
  added_per_week: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
  added_unknown_date: 3,
  never_surfaced_30d: 5,
  never_surfaced_90d: 2,
}

const snap = (kb: object = KB): Snapshot => {
  const parsed = parseSnapshot(
    JSON.stringify({
      version: 1,
      generated: '2026-01-02T03:04:05Z',
      level: 'ok',
      cards: [{ id: 'kb-store', title: 'KB store', level: 'ok', reasons: [], figures: { missing_metadata: 0, long_descriptions: 2 } }],
      reason_text: {},
      kb,
    }),
  )
  if (!parsed) throw new Error('fixture')

  return parsed
}

const withCoverage = (data: Snapshot, days: number): Snapshot => ({ ...data, kb: { ...(data.kb as object), log_coverage_days: days } as never })

const insights = () => {
  const parsed = parseInsights(
    JSON.stringify({ version: 1, top_queries: [], top_reads: [], never_surfaced_90d: [{ slug: 'old-entry', private: false }, { slug: 'hidden-entry', private: true }] }),
  )
  if (!parsed) throw new Error('fixture')

  return parsed
}

const OPTS: PaneOptions = { showNever: true, onToggleNever: () => {} }

// One ui.render handler for each test; every draw swaps what it builds.
const current = new WeakMap<object, { build: (ui: Ui) => unknown }>()

async function draw($: { ui: { mount: (m: object) => Promise<unknown> } }, on: (e: string, fn: never) => void, build: (ui: Ui) => unknown) {
  const held = current.get(on)
  if (held) held.build = build
  else {
    const slot = { build }
    current.set(on, slot)
    on('ui.render', (($2: { ui: { resolve: (e: never) => unknown } }, e: unknown) => slot.build($2.ui.resolve(e as never) as Ui)) as never)
  }

  return (await $.ui.mount({ ...PANE })) as Finder
}

const texts = async (mounted: Finder) => (await mounted.findAll({ type: 'Text' })).map(item => item.text)

test('the public and private store tiles draw when the snapshot carries them and stay out when it does not', async ($, on) => {
  // Given
  const mounted = await draw($, on, ui => kbTab(ui, snap({ ...KB, public: 14, private: 6 }), null, OPTS))

  // When
  const withStores = await texts(mounted)
  await mounted.unmount()
  const bare = await draw($, on, ui => kbTab(ui, snap(), null, OPTS))
  const without = await texts(bare)

  // Then
  expect(withStores).toContain('public in this repo')
  expect(withStores).toContain('14')
  expect(withStores).toContain('private kb/private')
  expect(withStores).toContain('6')
  expect(without).not.toContain('public in this repo')
  expect(without).not.toContain('private kb/private')
  await bare.unmount()
})

test('store tiles show the entry total, the active share and the undated count', async ($, on) => {
  // Given
  const mounted = await draw($, on, ui => kbTab(ui, snap(), null, OPTS))

  // When
  const lines = await texts(mounted)
  const widths = (await mounted.findAll({ type: 'Box' })).map(item => item.props.width)

  // Then
  expect(lines).toContain('20')
  expect(lines).toContain('entries')
  expect(lines).toContain('15')
  expect(lines).toContain('3 without a date')
  expect(widths).toContain('75%')
  await mounted.unmount()
})

test('types draw a stacked bar legend and a row for each type', async ($, on) => {
  // Given
  const mounted = await draw($, on, ui => kbTab(ui, snap(), null, OPTS))

  // When
  const lines = await texts(mounted)

  // Then
  expect(lines).toContain('● feedback 10')
  expect(lines).toContain('● reference 4')
  expect(lines.filter(item => item === 'project').length).toBe(1)
  await mounted.unmount()
})

test('reach shows n/a and the unknown-coverage sentence without a coverage figure', async ($, on) => {
  // Given
  const mounted = await draw($, on, ui => kbTab(ui, snap(), insights(), OPTS))

  // When
  const lines = await texts(mounted)

  // Then
  expect(lines).toContain('n/a  never surfaced, 30 d')
  expect(lines).toContain('n/a  never surfaced, 90 d')
  expect(lines).toContain('The events log coverage is unknown, so reach shows n/a.')
  expect(lines).not.toContain('old-entry')
  await mounted.unmount()
})

test('reach counts the 30 d window at 30 days of coverage and the 90 d window at 90', async ($, on) => {
  // Given
  const partial = await draw($, on, ui => kbTab(ui, withCoverage(snap(), 45), insights(), OPTS))

  // When
  const early = await texts(partial)
  await partial.unmount()
  const full = await draw($, on, ui => kbTab(ui, withCoverage(snap(), 120), insights(), OPTS))
  const late = await texts(full)

  // Then
  expect(early).toContain('5  never surfaced, 30 d')
  expect(early).toContain('n/a  never surfaced, 90 d')
  expect(early.some(item => item.startsWith('The log covers 45 days'))).toBe(true)
  expect(late).toContain('2  never surfaced, 90 d')
  expect(late).toContain('old-entry')
  expect(late.filter(item => item === '[private]').length).toBe(1)
  await full.unmount()
})

test('quality is a checklist: a zero gets a tick, a finding gets a dot', async ($, on) => {
  // Given
  const mounted = await draw($, on, ui => kbTab(ui, snap(), null, OPTS))

  // When
  const lines = await texts(mounted)

  // Then
  expect(lines).toContain('Missing metadata')
  expect(lines).toContain('✓')
  expect(lines).toContain('Long descriptions')
  expect(lines).toContain('●')
  await mounted.unmount()
})

test('hostile counts keep every gauge within 0..100 percent and the terminal fallback draws block bars', async ($, on) => {
  // Given
  const hostile = snap()
  hostile.kb = { ...KB, total: 1, active: 1e12, by_type: { feedback: Number.POSITIVE_INFINITY, project: -4 } }
  const graphical = await draw($, on, ui => kbTab(ui, hostile, null, OPTS))

  // When
  const found = (await graphical.findAll({ type: 'Box' })).map(item => item.props.width).filter((width): width is string => typeof width === 'string' && width.endsWith('%'))
  await graphical.unmount()
  const terminal = await draw($, on, ui => kbTab({ Box: ui.Box, Text: ui.Text, Button: ui.Button }, hostile, null, OPTS))
  const lines = await texts(terminal)

  // Then
  for (const width of found) {
    const value = Number(width.slice(0, -1))
    expect(value >= 0 && value <= 100).toBe(true)
  }
  expect(lines).toContain('█'.repeat(20))
  await terminal.unmount()
})

test('a missing KB section says not available yet and still lists quality', async ($, on) => {
  // Given
  const mounted = await draw($, on, ui => kbTab(ui, snap({ available: false }), null, OPTS))

  // When
  const lines = await texts(mounted)

  // Then
  expect(lines).toContain('KB measures: not available yet')
  expect(lines).toContain('Long descriptions')
  await mounted.unmount()
})
