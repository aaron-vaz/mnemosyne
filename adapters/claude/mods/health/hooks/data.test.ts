import { expect, test } from 'claude-code/testing'

import {
  CAPS,
  HEALTH_MAX_BYTES,
  INSIGHTS_MAX_BYTES,
  changed,
  monitorDir,
  parseInsights,
  parseSnapshot,
} from './data'

const card = (id: string, level: string, reasons: string[] = [], figures: object = {}) => ({
  id,
  title: id.toUpperCase(),
  level,
  reasons,
  figures,
})

const base = (extra: object = {}) => ({
  version: 1,
  generated: '2026-01-02T03:04:05Z',
  level: 'warn',
  cards: [card('hooks', 'ok'), card('kb-store', 'warn', ['audit-warnings'], { long_descriptions: 2 })],
  ...extra,
})

const full = () =>
  base({
    reason_text: { 'audit-warnings': 'the KB audit reports warnings' },
    usage30: {
      days: 30,
      pushes_per_day: Array(30).fill(1),
      searches_per_day: Array(30).fill(2),
      push_latency_ms: { median: 40, p95: 120, n: 9, budget: 500 },
      push_usefulness: { pushed: 10, opened_30min: 4, ratio: 0.4 },
      search_compliance: { sessions_pushed: 5, searched_30min: 3, ratio: 0.6 },
      searches_per_session: 1.5,
    },
    kb: { available: true, total: 10, active: 8, by_type: { feedback: 3 }, added_per_week: Array(12).fill(1), added_unknown_date: 0, never_surfaced_30d: 2, never_surfaced_90d: 1 },
    reviewer_runs: [{ started: '2026-01-01T00:00:00Z', duration_s: 12, sessions: 3, proposals: 1, failed: 0, status: 'ok' }],
    reviewer_repeat_failures: 1,
  })

test('invalid JSON, wrong version and non-objects are rejected', async () => {
  // Given
  const texts = ['{nope', '[]', 'null', JSON.stringify(base({ version: 2 })), JSON.stringify(base({ version: '1' }))]

  // When
  const snapshots = texts.map(parseSnapshot)
  const badInsights = [parseInsights('{nope'), parseInsights(JSON.stringify({ version: 2 }))]

  // Then
  expect(snapshots).toEqual([null, null, null, null, null])
  expect(badInsights).toEqual([null, null])
})

test('an unknown level or missing cards reject the snapshot', async () => {
  // Given
  const dropCase = JSON.stringify(base({ cards: [card('a', 'purple'), card('b', 'ok')] }))

  // When
  const badLevel = parseSnapshot(JSON.stringify(base({ level: 'purple' })))
  const badCards = parseSnapshot(JSON.stringify(base({ cards: 'x' })))
  const dropped = parseSnapshot(dropCase)

  // Then
  expect(badLevel).toBeNull()
  expect(badCards).toBeNull()
  expect(dropped?.cards.map(item => item.id)).toEqual(['b'])
})

test('text over the cap is rejected', async () => {
  // Given
  const pad = 'x'.repeat(HEALTH_MAX_BYTES)
  const big = JSON.stringify({ version: 1, pad: 'x'.repeat(INSIGHTS_MAX_BYTES) })

  // When
  const snapshot = parseSnapshot(JSON.stringify(base({ pad })))
  const insights = parseInsights(big)

  // Then
  expect(snapshot).toBeNull()
  expect(insights).toBeNull()
})

test('control, escape and C1 characters are stripped', async () => {
  // Given
  const dirty = 'a\u001b[31mb\u0007\u009bc\nd\u202ee'

  // When
  const snap = parseSnapshot(JSON.stringify(base({ cards: [card('hooks', 'bad', ['x'], { note: dirty })], reason_text: { x: dirty } })))
  const insights = parseInsights(JSON.stringify({ version: 1, top_queries: [{ query: dirty, n: 1 }], top_reads: [], never_surfaced_90d: [] }))

  // Then
  expect(snap?.reason_text.x).toBe('a[31mbcde')
  expect(snap?.cards[0]?.figures.note).toBe('a[31mbcde')
  expect(insights?.top_queries[0]?.query).toBe('a[31mbcde')
})

test('string lengths and arrays are capped', async () => {
  // Given
  const long = 'y'.repeat(500)
  const manyCards = Array.from({ length: 40 }, (_, i) => card(`c${i}`, 'ok'))
  const runs = Array.from({ length: 50 }, () => ({ started: 's', duration_s: 1, sessions: 1, proposals: 1, failed: 0, status: 'ok' }))
  const tooMany = { ...(full() as object), usage30: { pushes_per_day: Array(90).fill(1), searches_per_day: Array(30).fill(0) } }

  // When
  const snap = parseSnapshot(JSON.stringify(base({ cards: [{ ...card('hooks', 'bad', ['r']), title: long }], reason_text: { r: long } })))
  const cards = parseSnapshot(JSON.stringify(base({ cards: manyCards })))
  const reviewer = parseSnapshot(JSON.stringify(base({ reviewer_runs: runs })))
  const usage = parseSnapshot(JSON.stringify(tooMany))
  const insights = parseInsights(
    JSON.stringify({
      version: 1,
      top_queries: Array.from({ length: 50 }, (_, i) => ({ query: 'q'.repeat(300) + i, n: 1 })),
      top_reads: Array.from({ length: 50 }, (_, i) => ({ slug: 's'.repeat(300) + i, private: true, n: 1 })),
      never_surfaced_90d: Array.from({ length: 900 }, (_, i) => ({ slug: `s${i}`, private: false })),
    }),
  )

  // Then
  expect(snap?.cards[0]?.title.length).toBe(CAPS.title)
  expect(snap?.reason_text.r?.length).toBe(CAPS.sentence)
  expect(cards?.cards.length).toBe(16)
  expect(reviewer?.reviewer_runs?.length).toBe(20)
  expect(usage?.usage30?.pushes_per_day.length).toBe(30)
  expect(insights?.top_queries.length).toBe(20)
  expect(insights?.top_queries[0]?.query.length).toBe(CAPS.query)
  expect(insights?.top_reads.length).toBe(20)
  expect(insights?.top_reads[0]?.slug.length).toBe(CAPS.slug)
  expect(insights?.never_surfaced_90d.length).toBe(500)
})

test('an old snapshot without the new keys leaves them undefined', async () => {
  // Given
  const text = JSON.stringify(base())

  // When
  const snap = parseSnapshot(text)

  // Then
  expect(snap?.usage30).toBeUndefined()
  expect(snap?.kb).toBeUndefined()
  expect(snap?.reviewer_runs).toBeUndefined()
  expect(snap?.reviewer_repeat_failures).toBeUndefined()
  expect(snap?.reason_text).toEqual({})
})

test('a full snapshot keeps every measure', async () => {
  // Given
  const text = JSON.stringify(full())

  // When
  const snap = parseSnapshot(text)

  // Then
  expect(snap?.usage30?.push_latency_ms).toEqual({ median: 40, p95: 120, n: 9, budget: 500 })
  expect(snap?.usage30?.push_usefulness?.ratio).toBe(0.4)
  expect(snap?.usage30?.searches_per_session).toBe(1.5)
  expect(snap?.kb?.by_type).toEqual({ feedback: 3 })
  expect(snap?.reviewer_runs?.[0]?.status).toBe('ok')
  expect(snap?.reviewer_repeat_failures).toBe(1)
})

test('wrongly typed fields become undefined, not a throw', async () => {
  // Given
  const typed = JSON.stringify(base({ usage30: { pushes_per_day: 'x' }, kb: { available: 'yes' }, reviewer_runs: 5, reviewer_repeat_failures: 'many' }))

  // When
  const snap = parseSnapshot(typed)
  const unavailable = parseSnapshot(JSON.stringify(base({ kb: { available: false } })))

  // Then
  expect(snap?.usage30).toBeUndefined()
  expect(snap?.kb).toBeUndefined()
  expect(snap?.reviewer_runs).toBeUndefined()
  expect(snap?.reviewer_repeat_failures).toBeUndefined()
  expect(unavailable?.kb).toEqual({ available: false })
})

test('insights parse and tolerate missing lists', async () => {
  // Given
  const text = JSON.stringify({ version: 1, top_queries: [{ query: 'hooks', n: 3 }, { query: 4, n: 1 }], top_reads: [{ slug: 'a', private: true, n: 2 }], never_surfaced_90d: [{ slug: 'b' }] })

  // When
  const insights = parseInsights(text)
  const bare = parseInsights(JSON.stringify({ version: 1 }))

  // Then
  expect(insights?.top_queries).toEqual([{ query: 'hooks', n: 3 }])
  expect(insights?.top_reads).toEqual([{ slug: 'a', private: true, n: 2 }])
  expect(insights?.never_surfaced_90d).toEqual([{ slug: 'b', private: false }])
  expect(bare?.top_queries).toEqual([])
})

test('monitorDir mirrors the Python path rules', async () => {
  // Given
  // environment maps are passed inline

  // When
  const fromLog = monitorDir({ KB_EVENTS_LOG: '/tmp/x/monitor/events.log', HOME: '/h' })
  const fromXdg = monitorDir({ XDG_STATE_HOME: '/state', HOME: '/h' })
  const fromHome = monitorDir({ HOME: '/h' })
  const fromNothing = monitorDir({})

  // Then
  expect(fromLog).toBe('/tmp/x/monitor')
  expect(fromXdg).toBe('/state/mnemosyne/monitor')
  expect(fromHome).toBe('/h/.local/state/mnemosyne/monitor')
  expect(fromNothing).toBeNull()
})

test('changed compares size and mtime', async () => {
  // Given
  const stamp = { size: 1, mtimeMs: 2 }

  // When
  const results = [
    changed(null, stamp),
    changed(stamp, { size: 1, mtimeMs: 2 }),
    changed(stamp, { size: 1, mtimeMs: 3 }),
    changed(stamp, { size: 2, mtimeMs: 2 }),
    changed(null, null),
    changed(stamp, null),
  ]

  // Then
  expect(results).toEqual([true, false, true, true, false, true])
})
