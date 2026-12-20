import { expect, test } from 'claude-code/testing'

import {
  CAPS,
  HEALTH_MAX_BYTES,
  INSIGHTS_MAX_BYTES,
  MARKS_MAX_BYTES,
  QUEUE_LIMITS,
  QUEUE_MAX_BYTES,
  buildMarks,
  canMark,
  changed,
  clean,
  marksPath,
  monitorDir,
  parseInsights,
  parseMarks,
  parseMarksFile,
  reportControl,
  reportPath,
  parseQueue,
  parseSnapshot,
  withMark,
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

test('bidi marks, invisible operators and the tag block are stripped', async () => {
  // Given
  const dirty = 'a\u061cb\u2060c\u2064d\u180ee\u{e0041}f\u{e007f}g\u2065h'

  // When
  const cleaned = clean(dirty, 100)

  // Then
  expect(cleaned).toBe('abcdefg\u2065h')
})

test('a cut at the cap never leaves half a surrogate pair', async () => {
  // Given
  const text = 'ab\u{1f600}cd'

  // When
  const cuts = [clean(text, 2), clean(text, 3), clean(text, 4), clean(text, 5), clean('\u{1f600}', 1)]

  // Then
  expect(cuts).toEqual(['ab', 'ab', 'ab\u{1f600}', 'ab\u{1f600}c', ''])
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

test('kb log coverage keeps only non-negative finite numbers', async () => {
  // Given
  const kbWith = (value: unknown) => parseSnapshot(JSON.stringify(base({ kb: { available: true, log_coverage_days: value } })))

  // When
  const valid = kbWith(12)
  const negative = kbWith(-3)
  const notNumber = kbWith(null)
  const text = kbWith('12')

  // Then
  expect(valid?.kb?.log_coverage_days).toBe(12)
  expect(negative?.kb?.log_coverage_days).toBeUndefined()
  expect(notNumber?.kb?.log_coverage_days).toBeUndefined()
  expect(text?.kb?.log_coverage_days).toBeUndefined()
})

test('kb store counts keep only finite numbers', async () => {
  // Given
  const kbWith = (extra: object) => parseSnapshot(JSON.stringify(base({ kb: { available: true, ...extra } })))

  // When
  const valid = kbWith({ public: 40, private: 12 })
  const wrong = kbWith({ public: '40', private: null })

  // Then
  expect([valid?.kb?.public, valid?.kb?.private]).toEqual([40, 12])
  expect([wrong?.kb?.public, wrong?.kb?.private]).toEqual([undefined, undefined])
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

const HASH = 'a'.repeat(64)

const item = (extra: object = {}) => ({
  id: 'b724e008-1',
  source: 'session',
  kind: 'new',
  store: 'private',
  hash: HASH,
  targets: [{ slug: 'prefer-stat-first', private: true }],
  title: 'Prefer stat-first polling',
  reason: 'new-rule',
  reason_text: 'A new standing rule.',
  numbers: { quotes: 2 },
  verdict: 'keep',
  flags: [],
  note: '',
  change: { fields: [{ name: 'why', before: '', after: 'line one\nline two' }], diff: ['+ added', '- removed'], diff_truncated: false },
  evidence: [{ turn: 3, quote: 'stat first' }],
  ...extra,
})

const queue = (items: object[] = [item()], extra: object = {}) =>
  JSON.stringify({ version: 1, generated: '2026-01-02T03:04:05Z', waiting: items.length, filtered: 2, invalid: 0, truncated: false, coverage_days: 12, upkeep_ready_on: '2027-01-18', marks_watcher: true, items, ...extra })

test('a valid queue parses with its top-level fields', async () => {
  // Given
  const text = queue([item(), item({ id: 'm3f9a01b-2', source: 'monitor', kind: 'prune', verdict: null, flags: ['needs_terminal'] })])

  // When
  const parsed = parseQueue(text)

  // Then
  expect(parsed?.items.map(one => one.id)).toEqual(['b724e008-1', 'm3f9a01b-2'])
  expect(parsed?.items[0]?.change.fields[0]?.after).toBe('line one\nline two')
  expect(parsed?.items[1]?.verdict).toBeNull()
  expect(parsed?.items[1]?.flags).toEqual(['needs_terminal'])
  expect([parsed?.filtered, parsed?.coverage_days, parsed?.upkeep_ready_on, parsed?.marks_watcher]).toEqual([2, 12, '2027-01-18', true])
})

test('an oversize queue, bad JSON and a wrong version are rejected', async () => {
  // Given
  const big = queue([item({ note: 'x'.repeat(QUEUE_MAX_BYTES) })])

  // When
  const results = [parseQueue(big), parseQueue('{nope'), parseQueue(queue([], { version: 2 })), parseQueue('[]')]

  // Then
  expect(results).toEqual([null, null, null, null])
})

test('an item with a bad enum, id, hash or flag is dropped and the rest stay', async () => {
  // Given
  const bad = [
    item({ id: 'x1', title: 'bad id' }),
    item({ id: 'm3f9a01b-0' }),
    item({ id: '../etc-1' }),
    item({ hash: 'A'.repeat(64) }),
    item({ hash: 'a'.repeat(63) }),
    item({ hash: ['a'.repeat(64)] }),
    item({ source: 'other' }),
    item({ kind: 'delete' }),
    item({ store: 'shared' }),
    item({ verdict: 'maybe' }),
    item({ flags: ['leak', 'surprise'] }),
    item({ title: 5 }),
    'text',
    null,
  ]

  // When
  const parsed = parseQueue(queue([...bad, item({ id: 'ok-7' })]))

  // Then
  expect(parsed?.items.map(one => one.id)).toEqual(['ok-7'])
})

test('control characters are cleaned and caps hold', async () => {
  // Given
  const loud = item({
    title: `ti\u0007tle\u202e${'t'.repeat(500)}`,
    note: 'no\u0000te',
    change: { fields: [], diff: Array.from({ length: 300 }, (_, index) => `+ line ${index}\u001b`), diff_truncated: false },
    evidence: Array.from({ length: 9 }, (_, index) => ({ turn: index, quote: 'q'.repeat(400) })),
    numbers: { ok: 1, bad: 'x', worse: Number.POSITIVE_INFINITY },
  })

  // When
  const parsed = parseQueue(queue([loud]))
  const first = parsed?.items[0]

  // Then
  expect(first?.title.startsWith('title')).toBe(true)
  expect(first?.title.length).toBe(QUEUE_LIMITS.title)
  expect(first?.note).toBe('note')
  expect(first?.change.diff.length).toBe(QUEUE_LIMITS.diffLines)
  expect(first?.change.diff[0]).toBe('+ line 0')
  expect(first?.evidence.length).toBe(QUEUE_LIMITS.quotes)
  expect(first?.evidence[0]?.quote.length).toBe(QUEUE_LIMITS.quote)
  expect(first?.numbers).toEqual({ ok: 1 })
})

test('the item list is capped at 100', async () => {
  // Given
  const many = Array.from({ length: 130 }, (_, index) => item({ id: `m-${index + 1}` }))

  // When
  const parsed = parseQueue(queue(many))

  // Then
  expect(parsed?.items.length).toBe(100)
})

test('a bad coverage date or non-boolean watcher reads as unknown', async () => {
  // Given
  const text = queue([], { upkeep_ready_on: '2027-1-1', coverage_days: 'x', marks_watcher: 'yes' })

  // When
  const parsed = parseQueue(text)

  // Then
  expect([parsed?.upkeep_ready_on, parsed?.coverage_days, parsed?.marks_watcher]).toEqual([null, null, false])
})

test('canMark is true only for a private item without a leak or needs_terminal flag', async () => {
  // Given
  const flagged = (store: string, flags: string[]) => parseQueue(queue([item({ store, flags })]))?.items[0]

  // When
  const results = [
    canMark(flagged('private', [])!),
    canMark(flagged('private', ['needs_terminal'])!),
    canMark(flagged('public', [])!),
    canMark(flagged('private', ['leak'])!),
    canMark(flagged('private', ['judge_leak'])!),
  ]

  // Then
  expect(results).toEqual([true, false, false, false, false])
})

test('marks build and parse as a round trip without entry text', async () => {
  // Given
  const marks = [
    { id: 'b724e008-1', decision: 'accept' as const, hash: HASH, marked_at: '2026-01-02T03:04:05Z' },
    { id: 'm3f9a01b-2', decision: 'reject' as const, hash: 'b'.repeat(64), marked_at: '2026-01-02T03:05:05Z' },
  ]

  // When
  const text = buildMarks(marks)

  // Then
  expect(JSON.parse(text)).toEqual({ version: 1, marks })
  expect(parseMarks(text)).toEqual(marks)
  expect(Object.keys(JSON.parse(text).marks[0])).toEqual(['id', 'decision', 'hash', 'marked_at'])
})

test('marks parsing is strict', async () => {
  // Given
  const good = { id: 'b724e008-1', decision: 'accept', hash: HASH, marked_at: '2026-01-02T03:04:05Z' }
  const wrap = (marks: unknown[]) => JSON.stringify({ version: 1, marks })

  // When
  const results = [
    parseMarks(wrap([{ ...good, decision: 'maybe' }])),
    parseMarks(wrap([{ ...good, hash: 'z' }])),
    parseMarks(wrap([{ ...good, id: 'nope' }])),
    parseMarks(wrap([{ ...good, marked_at: 'yesterday' }])),
    parseMarks(wrap([good, good])),
    parseMarks(wrap(Array.from({ length: 101 }, (_, index) => ({ ...good, id: `m-${index + 1}` })))),
    parseMarks(JSON.stringify({ version: 2, marks: [] })),
    parseMarks('x'.repeat(MARKS_MAX_BYTES + 1)),
  ]

  // Then
  expect(results).toEqual(Array(8).fill(null))
  expect(parseMarks(wrap([good]))).toEqual([good])
})

test('marks parsing rejects extra keys and a version other than 1, and an empty file has no marks', async () => {
  // Given
  const good = { id: 'b724e008-1', decision: 'accept', hash: HASH, marked_at: '2026-01-02T03:04:05Z' }

  // When
  const rejected = [
    parseMarksFile(JSON.stringify({ version: 1, marks: [], extra: 1 })),
    parseMarksFile(JSON.stringify({ version: 1, marks: [{ ...good, extra: 1 }] })),
    parseMarksFile(JSON.stringify({ version: 2, marks: [] })),
    parseMarksFile(JSON.stringify({ version: '1', marks: [] })),
    parseMarksFile(JSON.stringify({ marks: [] })),
  ]

  // Then
  expect(rejected).toEqual(Array(5).fill(null))
  expect(parseMarksFile('')).toEqual({ marks: [], doneAt: null })
  expect(parseMarksFile(' \n\t ')).toEqual({ marks: [], doneAt: null })
  expect(parseMarks('')).toEqual([])
})

test('withMark replaces an earlier mark and null removes it', async () => {
  // Given
  const first = { id: 'a-1', decision: 'accept' as const, hash: HASH, marked_at: '2026-01-02T03:04:05Z' }
  const second = { ...first, decision: 'reject' as const }

  // When
  const replaced = withMark([first], 'a-1', second)
  const removed = withMark(replaced, 'a-1', null)

  // Then
  expect(replaced).toEqual([second])
  expect(removed).toEqual([])
})

test('the marks path is the review-marks.json file in the monitor dir', async () => {
  // Given
  const dirs = ['/s/mnemosyne/monitor', '/s/mnemosyne/monitor/']

  // When
  const paths = dirs.map(marksPath)

  // Then
  expect(paths).toEqual(['/s/mnemosyne/monitor/review-marks.json', '/s/mnemosyne/monitor/review-marks.json'])
})

test('done_at is parsed, built after marks and left out when absent', async () => {
  // Given
  const good = { id: 'b724e008-1', decision: 'accept' as const, hash: HASH, marked_at: '2026-01-02T03:04:05Z' }
  const done = '2026-01-02T03:10:00Z'

  // When
  const withDone = buildMarks([good], done)
  const without = buildMarks([good])

  // Then
  expect(Object.keys(JSON.parse(withDone))).toEqual(['version', 'marks', 'done_at'])
  expect(Object.keys(JSON.parse(without))).toEqual(['version', 'marks'])
  expect(parseMarksFile(withDone)).toEqual({ marks: [good], doneAt: done })
  expect(parseMarksFile(without)).toEqual({ marks: [good], doneAt: null })
  expect(parseMarks(withDone)).toEqual([good])
})

test('a malformed done_at makes the marks file unreadable', async () => {
  // Given
  const wrap = (doneAt: unknown) => JSON.stringify({ version: 1, marks: [], done_at: doneAt })

  // When
  const results = [wrap('today'), wrap(5), wrap(null)].map(text => parseMarksFile(text))

  // Then
  expect(results).toEqual([null, null, null])
})

test('a mark change keeps an existing done_at when it is passed on', async () => {
  // Given
  const first = { id: 'a-1', decision: 'accept' as const, hash: HASH, marked_at: '2026-01-02T03:04:05Z' }
  const second = { id: 'a-2', decision: 'reject' as const, hash: HASH, marked_at: '2026-01-02T03:05:05Z' }
  const current = parseMarksFile(buildMarks([first], '2026-01-02T03:10:00Z'))!

  // When
  const text = buildMarks(withMark(current.marks, 'a-2', second), current.doneAt)

  // Then
  expect(parseMarksFile(text)).toEqual({ marks: [first, second], doneAt: '2026-01-02T03:10:00Z' })
})

test('the report path sits next to health.json and the control follows the stat', async () => {
  // Given
  const path = reportPath('/home/me/.local/state/mnemosyne/monitor/')

  // When
  const found = reportControl(path)
  const missing = reportControl('')

  // Then
  expect(path).toBe('/home/me/.local/state/mnemosyne/monitor/report.html')
  expect(found).toEqual({ kind: 'copy', label: 'Copy report path', path })
  expect(missing).toEqual({ kind: 'missing', text: 'report.html missing: kb/mnemosyne report writes it' })
})
