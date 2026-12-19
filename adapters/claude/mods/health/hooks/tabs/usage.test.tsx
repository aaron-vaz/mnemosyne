import { expect, test } from 'claude-code/testing'

import { parseInsights, parseSnapshot } from '../data'
import type { Snapshot } from '../data'
import { clampPercent } from '../ui'
import type { Ui } from '../ui'
import { usageTab } from './usage'

const PANE = {
  plugin: 'mnemosyne-health',
  surface: 'terminal',
  component: 'Pane',
  requestId: 'usage-test',
  props: { title: 'Mnemosyne', isFocused: true, bodyColumns: 100, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
} as const

type Finder = {
  findAll: (q: object) => Promise<{ text: string; props: Record<string, unknown> }[]>
  unmount: () => Promise<void>
}

const USAGE30 = {
  days: 30,
  pushes_per_day: Array(30).fill(3),
  searches_per_day: Array(30).fill(1),
  push_latency_ms: { median: 40, p95: 400, n: 9, budget: 500 },
  push_usefulness: { pushed: 10, opened_30min: 4, ratio: 0.4 },
  search_compliance: { sessions_pushed: 5, searched_30min: 3, ratio: 0.6 },
  searches_per_session: 2.5,
}

const snap = (extra: object = {}): Snapshot => {
  const parsed = parseSnapshot(JSON.stringify({ version: 1, generated: '2026-01-02T03:04:05Z', level: 'ok', cards: [], reason_text: {}, usage30: USAGE30, ...extra }))
  if (!parsed) throw new Error('fixture')

  return parsed
}

const insights = () => {
  const parsed = parseInsights(
    JSON.stringify({
      version: 1,
      top_queries: [{ query: 'hook deadline', n: 8 }, { query: 'leak check', n: 4 }],
      top_reads: [{ slug: 'secret-note', private: true, n: 3 }, { slug: 'open-note', private: false, n: 6 }],
      never_surfaced_90d: [],
    }),
  )
  if (!parsed) throw new Error('fixture')

  return parsed
}

const terminalUi = (ui: Ui): Ui => ({ Box: ui.Box, Text: ui.Text, Button: ui.Button })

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
const widths = async (mounted: Finder) =>
  (await mounted.findAll({ type: 'Box' })).map(item => item.props.width).filter((width): width is string => typeof width === 'string' && width.endsWith('%'))

test('four number tiles show latency, opened, compliance and searches per session', async ($, on) => {
  // Given
  const mounted = await draw($, on, ui => usageTab(ui, snap(), insights()))

  // When
  const lines = (await texts(mounted)).join('\n')

  // Then
  expect(lines).toContain('40 / 400 ms')
  expect(lines).toContain('budget 500 ms, 9 session pushes')
  expect(lines).toContain('40%')
  expect(lines).toContain('4 of 10')
  expect(lines).toContain('60%')
  expect(lines).toContain('3 of 5')
  expect(lines).toContain('2.5')
  expect(lines).toContain('agent searches per session')
  await mounted.unmount()
})

test('gauge widths follow the values: latency against its budget, ratios as percent', async ($, on) => {
  // Given
  const mounted = await draw($, on, ui => usageTab(ui, snap(), insights()))

  // When
  const found = await widths(mounted)

  // Then
  expect(found).toContain('80%')
  expect(found).toContain('40%')
  expect(found).toContain('60%')
  expect(found).toContain('50%')
  await mounted.unmount()
})

test('hostile numbers clamp every gauge to 0..100 percent', async ($, on) => {
  // Given
  const hostile = snap()
  hostile.usage30 = {
    ...USAGE30,
    push_latency_ms: { median: 1, p95: 1e12, n: 1, budget: 1 },
    push_usefulness: { pushed: 1, opened_30min: 1, ratio: 1e9 },
    search_compliance: { sessions_pushed: 1, searched_30min: 1, ratio: -50 },
    searches_per_session: Number.POSITIVE_INFINITY,
  }
  const mounted = await draw($, on, ui => usageTab(ui, hostile, insights()))

  // When
  const found = await widths(mounted)

  // Then
  expect(found.length).toBeGreaterThan(4)
  for (const width of found) {
    const value = Number(width.slice(0, -1))
    expect(value >= 0 && value <= 100).toBe(true)
  }
  expect(clampPercent(Number.NaN)).toBe(0)
  expect(clampPercent(1e9)).toBe(100)
  expect(clampPercent(-3)).toBe(0)
  expect(clampPercent('90' as never)).toBe(0)
  await mounted.unmount()
})

test('the terminal fallback draws block bars of a fixed width, even for hostile values', async ($, on) => {
  // Given
  const hostile = snap()
  hostile.usage30 = { ...USAGE30, push_usefulness: { pushed: 1, opened_30min: 1, ratio: 1e9 }, search_compliance: { sessions_pushed: 1, searched_30min: 0, ratio: -1 } }
  const mounted = await draw($, on, ui => usageTab(terminalUi(ui), hostile, insights()))

  // When
  const lines = await texts(mounted)

  // Then
  expect(lines).toContain('█'.repeat(20))
  expect(lines).toContain('░'.repeat(20))
  expect(lines.every(item => !/[█░]/.test(item) || item.length <= 30)).toBe(true)
  await mounted.unmount()
})

test('a top read from the private store carries a private tag and a public one does not', async ($, on) => {
  // Given
  const mounted = await draw($, on, ui => usageTab(ui, snap(), insights()))

  // When
  const lines = await texts(mounted)

  // Then
  expect(lines.filter(item => item === '[private]').length).toBe(1)
  expect(lines).toContain('secret-note')
  expect(lines).toContain('open-note')
  expect(lines).toContain('hook deadline')
  await mounted.unmount()
})

test('missing measures and insights say not available yet', async ($, on) => {
  // Given
  const bare = snap()
  bare.usage30 = undefined
  const mounted = await draw($, on, ui => usageTab(ui, bare, null))

  // When
  const lines = (await texts(mounted)).join('\n')

  // Then
  expect(lines).toContain('Usage measures: not available yet')
  expect(lines).toContain('Top queries: not available yet')
  expect(lines).toContain('Top reads: not available yet')
  await mounted.unmount()
})

test('day charts carry date labels and the activity bar carries a legend', async ($, on) => {
  // Given
  const withActivity = snap({ usage: { searches: 9, opens: 5 }, pushes: { session: 2, rule: 7 } })
  const mounted = await draw($, on, ui => usageTab(ui, withActivity, insights()))

  // When
  const lines = await texts(mounted)

  // Then
  expect(lines).toContain('Jan 2')
  expect(lines).toContain('Dec 4')
  expect(lines).toContain('● rule 7')
  expect(lines).toContain('● search 9')
  await mounted.unmount()
})
