// Pure parsing of the two monitor files. Both are untrusted input: every field
// is type-checked, control characters are stripped and lengths are capped.

export const HEALTH_MAX_BYTES = 65536
export const INSIGHTS_MAX_BYTES = 262144

export type Level = 'neutral' | 'ok' | 'warn' | 'bad'
export type Figure = number | string | boolean

export type Card = {
  id: string
  title: string
  level: Level
  reasons: string[]
  figures: Record<string, Figure>
}

export type Usage = {
  days?: number
  searches?: number
  search_hits?: number
  search_empty?: number
  opens?: number
}

export type Pushes = {
  days?: number
  session?: number
  rule?: number
  action?: number
  guard?: number
  repush?: number
}

export type Usage30 = {
  days: number
  pushes_per_day: number[]
  searches_per_day: number[]
  push_latency_ms?: { median: number | null; p95: number | null; n: number; budget: number }
  push_usefulness?: { pushed: number; opened_30min: number; ratio: number | null }
  search_compliance?: { sessions_pushed: number; searched_30min: number; ratio: number | null }
  searches_per_session?: number | null
}

export type KbStats = {
  available: boolean
  total?: number
  active?: number
  by_type?: Record<string, number>
  added_per_week?: number[]
  added_unknown_date?: number
  never_surfaced_30d?: number
  never_surfaced_90d?: number
  log_coverage_days?: number
  public?: number
  private?: number
}

export type ReviewerRun = {
  started: string
  duration_s: number | null
  sessions: number
  proposals: number
  failed: number
  status: string
}

export type Snapshot = {
  version: 1
  generated?: string
  level: Level
  cards: Card[]
  reason_text: Record<string, string>
  usage?: Usage
  pushes?: Pushes
  usage30?: Usage30
  kb?: KbStats
  reviewer_runs?: ReviewerRun[]
  reviewer_repeat_failures?: number
}

export type TopQuery = { query: string; n: number }
export type TopRead = { slug: string; private: boolean; n: number }
export type Surfaceless = { slug: string; private: boolean }

export type Insights = {
  version: 1
  generated?: string
  top_queries: TopQuery[]
  top_reads: TopRead[]
  never_surfaced_90d: Surfaceless[]
}

export const CAPS = {
  title: 40,
  sentence: 160,
  query: 80,
  slug: 80,
  code: 40,
  word: 40,
} as const

const MAX_CARDS = 16
const MAX_REASONS = 8
const MAX_FIGURES = 32
const MAX_REASON_TEXT = 64
const MAX_TYPES = 32
const MAX_RUNS = 20
const MAX_TOP = 20
const MAX_NEVER = 500

const LEVELS: readonly string[] = ['neutral', 'ok', 'warn', 'bad']
const UNSAFE = /[\u0000-\u001f\u007f-\u009f\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u2064\u2066-\u2069\ufeff\u{e0000}-\u{e007f}]/gu

type Obj = Record<string, unknown>

function isObj(value: unknown): value is Obj {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function clean(value: string, cap: number): string {
  const text = value.replace(UNSAFE, '')

  if (text.length <= cap) return text
  const end = /[\ud800-\udbff]/.test(text.charAt(cap - 1)) ? cap - 1 : cap

  return text.slice(0, Math.max(0, end))
}

function str(value: unknown, cap: number): string | undefined {
  return typeof value === 'string' ? clean(value, cap) : undefined
}

function int(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? Math.trunc(value) : undefined
}

function num(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined
}

function intOrNull(value: unknown): number | null | undefined {
  return value === null ? null : int(value)
}

function numOrNull(value: unknown): number | null | undefined {
  return value === null ? null : num(value)
}

function ints(value: unknown, length: number): number[] | undefined {
  if (!Array.isArray(value)) return undefined
  const out = value.slice(-length).map(item => int(item))
  if (out.some(item => item === undefined)) return undefined

  return out as number[]
}

function level(value: unknown): Level | undefined {
  return typeof value === 'string' && LEVELS.includes(value) ? (value as Level) : undefined
}

function intMap(value: unknown, max: number): Record<string, number> | undefined {
  if (!isObj(value)) return undefined
  const out: Record<string, number> = {}
  for (const key of Object.keys(value).slice(0, max)) {
    const count = int(value[key])
    if (count === undefined || key === '__proto__') continue
    out[clean(key, CAPS.word)] = count
  }

  return out
}

function parseCard(value: unknown): Card | null {
  if (!isObj(value)) return null
  const id = str(value.id, CAPS.word)
  const cardLevel = level(value.level)
  if (id === undefined || cardLevel === undefined) return null
  const reasons = Array.isArray(value.reasons)
    ? value.reasons
        .slice(0, MAX_REASONS)
        .map(item => str(item, CAPS.code))
        .filter((item): item is string => item !== undefined)
    : []
  const figures: Record<string, Figure> = {}
  if (isObj(value.figures)) {
    for (const key of Object.keys(value.figures).slice(0, MAX_FIGURES)) {
      const figure = value.figures[key]
      if (key === '__proto__') continue
      if (typeof figure === 'number' && Number.isFinite(figure)) figures[clean(key, CAPS.word)] = figure
      else if (typeof figure === 'boolean') figures[clean(key, CAPS.word)] = figure
      else if (typeof figure === 'string') figures[clean(key, CAPS.word)] = clean(figure, CAPS.sentence)
    }
  }

  return { id, title: str(value.title, CAPS.title) ?? id, level: cardLevel, reasons, figures }
}

function parseUsage30(value: unknown): Usage30 | undefined {
  if (!isObj(value)) return undefined
  const pushes = ints(value.pushes_per_day, 30)
  const searches = ints(value.searches_per_day, 30)
  if (pushes === undefined || searches === undefined) return undefined
  const out: Usage30 = { days: int(value.days) ?? 30, pushes_per_day: pushes, searches_per_day: searches }
  const latency = value.push_latency_ms
  if (isObj(latency)) {
    const n = int(latency.n)
    const budget = int(latency.budget)
    const median = intOrNull(latency.median)
    const p95 = intOrNull(latency.p95)
    if (n !== undefined && budget !== undefined && median !== undefined && p95 !== undefined) {
      out.push_latency_ms = { median, p95, n, budget }
    }
  }
  const useful = value.push_usefulness
  if (isObj(useful)) {
    const pushed = int(useful.pushed)
    const opened = int(useful.opened_30min)
    const ratio = numOrNull(useful.ratio)
    if (pushed !== undefined && opened !== undefined && ratio !== undefined) {
      out.push_usefulness = { pushed, opened_30min: opened, ratio }
    }
  }
  const compliance = value.search_compliance
  if (isObj(compliance)) {
    const sessions = int(compliance.sessions_pushed)
    const searched = int(compliance.searched_30min)
    const ratio = numOrNull(compliance.ratio)
    if (sessions !== undefined && searched !== undefined && ratio !== undefined) {
      out.search_compliance = { sessions_pushed: sessions, searched_30min: searched, ratio }
    }
  }
  const perSession = numOrNull(value.searches_per_session)
  if (perSession !== undefined) out.searches_per_session = perSession

  return out
}

function parseKb(value: unknown): KbStats | undefined {
  if (!isObj(value) || typeof value.available !== 'boolean') return undefined
  if (!value.available) return { available: false }
  const out: KbStats = { available: true }
  out.total = int(value.total)
  out.active = int(value.active)
  out.by_type = intMap(value.by_type, MAX_TYPES)
  out.added_per_week = ints(value.added_per_week, 12)
  out.added_unknown_date = int(value.added_unknown_date)
  out.never_surfaced_30d = int(value.never_surfaced_30d)
  out.never_surfaced_90d = int(value.never_surfaced_90d)
  const coverage = int(value.log_coverage_days)
  if (coverage !== undefined && coverage >= 0) out.log_coverage_days = coverage
  const open = int(value.public)
  if (open !== undefined) out.public = open
  const hidden = int(value.private)
  if (hidden !== undefined) out.private = hidden

  return out
}

function parseRuns(value: unknown): ReviewerRun[] | undefined {
  if (!Array.isArray(value)) return undefined
  const runs: ReviewerRun[] = []
  for (const item of value.slice(0, MAX_RUNS)) {
    if (!isObj(item)) continue
    const started = str(item.started, CAPS.word)
    const status = str(item.status, CAPS.word)
    if (started === undefined || status === undefined) continue
    runs.push({
      started,
      duration_s: intOrNull(item.duration_s) ?? null,
      sessions: int(item.sessions) ?? 0,
      proposals: int(item.proposals) ?? 0,
      failed: int(item.failed) ?? 0,
      status,
    })
  }

  return runs
}

function parseUsage(value: unknown): Usage | undefined {
  if (!isObj(value)) return undefined

  return {
    days: int(value.days),
    searches: int(value.searches),
    search_hits: int(value.search_hits),
    search_empty: int(value.search_empty),
    opens: int(value.opens),
  }
}

function parsePushes(value: unknown): Pushes | undefined {
  if (!isObj(value)) return undefined

  return {
    days: int(value.days),
    session: int(value.session),
    rule: int(value.rule),
    action: int(value.action),
    guard: int(value.guard),
    repush: int(value.repush),
  }
}

function parseJson(text: string, cap: number): Obj | null {
  if (typeof text !== 'string' || text.length > cap) return null
  let data: unknown
  try {
    data = JSON.parse(text)
  } catch {
    return null
  }
  if (!isObj(data) || data.version !== 1) return null

  return data
}

export function parseSnapshot(text: string): Snapshot | null {
  const data = parseJson(text, HEALTH_MAX_BYTES)
  if (data === null) return null
  const top = level(data.level)
  if (top === undefined || !Array.isArray(data.cards)) return null
  const cards = data.cards
    .slice(0, MAX_CARDS)
    .map(parseCard)
    .filter((card): card is Card => card !== null)
  const reasonText: Record<string, string> = {}
  if (isObj(data.reason_text)) {
    for (const code of Object.keys(data.reason_text).slice(0, MAX_REASON_TEXT)) {
      const sentence = str(data.reason_text[code], CAPS.sentence)
      if (sentence !== undefined && code !== '__proto__') reasonText[clean(code, CAPS.code)] = sentence
    }
  }

  return {
    version: 1,
    generated: str(data.generated, CAPS.word),
    level: top,
    cards,
    reason_text: reasonText,
    usage: parseUsage(data.usage),
    pushes: parsePushes(data.pushes),
    usage30: parseUsage30(data.usage30),
    kb: parseKb(data.kb),
    reviewer_runs: parseRuns(data.reviewer_runs),
    reviewer_repeat_failures: int(data.reviewer_repeat_failures),
  }
}

export function parseInsights(text: string): Insights | null {
  const data = parseJson(text, INSIGHTS_MAX_BYTES)
  if (data === null) return null
  const queries: TopQuery[] = []
  if (Array.isArray(data.top_queries)) {
    for (const item of data.top_queries.slice(0, MAX_TOP)) {
      if (!isObj(item)) continue
      const query = str(item.query, CAPS.query)
      const n = int(item.n)
      if (query !== undefined && n !== undefined) queries.push({ query, n })
    }
  }
  const reads: TopRead[] = []
  if (Array.isArray(data.top_reads)) {
    for (const item of data.top_reads.slice(0, MAX_TOP)) {
      if (!isObj(item)) continue
      const slug = str(item.slug, CAPS.slug)
      const n = int(item.n)
      if (slug !== undefined && n !== undefined) reads.push({ slug, private: item.private === true, n })
    }
  }
  const never: Surfaceless[] = []
  if (Array.isArray(data.never_surfaced_90d)) {
    for (const item of data.never_surfaced_90d.slice(0, MAX_NEVER)) {
      if (!isObj(item)) continue
      const slug = str(item.slug, CAPS.slug)
      if (slug !== undefined) never.push({ slug, private: item.private === true })
    }
  }

  return {
    version: 1,
    generated: str(data.generated, CAPS.word),
    top_queries: queries,
    top_reads: reads,
    never_surfaced_90d: never,
  }
}

export type MonitorEnv = { HOME?: string; XDG_STATE_HOME?: string; KB_EVENTS_LOG?: string }

export function monitorDir(env: MonitorEnv): string | null {
  const log = env.KB_EVENTS_LOG
  if (log) {
    const cut = log.lastIndexOf('/')
    if (cut < 0) return '.'

    return cut === 0 ? '/' : log.slice(0, cut)
  }
  const state = env.XDG_STATE_HOME || (env.HOME ? `${env.HOME.replace(/\/+$/, '')}/.local/state` : '')
  if (!state) return null

  return `${state.replace(/\/+$/, '')}/mnemosyne/monitor`
}

export type FileStamp = { size: number; mtimeMs: number }

export function changed(prev: FileStamp | null | undefined, stat: FileStamp | null | undefined): boolean {
  if (!prev || !stat) return Boolean(prev) !== Boolean(stat)

  return prev.size !== stat.size || prev.mtimeMs !== stat.mtimeMs
}

// The review queue and the marks file. review-queue.json holds entry text and
// transcript quotes written by kb-learn, so it is untrusted like the others.

export const QUEUE_MAX_BYTES = 512 * 1024
export const MARKS_MAX_BYTES = 64 * 1024
export const MAX_MARKS = 100
export const MARKS_NAME = 'review-marks.json'

export const SOURCES = ['session', 'monitor'] as const
export const KINDS = ['new', 'update', 'shorten', 'retag', 'rewrite', 'merge', 'prune', 'gap'] as const
export const VERDICTS = ['keep', 'revise', 'unjudged'] as const
export const FLAGS = ['leak', 'judge_leak', 'dup_suspect', 'needs_terminal', 'entry_changed', 'new_tag', 'mark_stale'] as const
export const STORES = ['public', 'private'] as const
export const DECISIONS = ['accept', 'reject'] as const

export type Source = (typeof SOURCES)[number]
export type Kind = (typeof KINDS)[number]
export type Verdict = (typeof VERDICTS)[number]
export type Flag = (typeof FLAGS)[number]
export type Store = (typeof STORES)[number]
export type Decision = (typeof DECISIONS)[number]

export const QUEUE_LIMITS = {
  items: 100,
  diffLines: 200,
  quotes: 5,
  fields: 20,
  targets: 4,
  numbers: 16,
  title: 120,
  reason: 40,
  reasonText: 300,
  note: 200,
  diffLine: 200,
  fieldName: 40,
  fieldText: 2000,
  quote: 200,
  slug: 80,
  key: 40,
} as const

const ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,7}-[1-9][0-9]{0,5}$/
const HASH_RE = /^[0-9a-f]{64}$/
const DATE_RE = /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/
const STAMP_RE = /^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$/

export type QueueTarget = { slug: string; private: boolean }
export type QueueField = { name: string; before: string; after: string }
export type QueueItem = {
  id: string
  source: Source
  kind: Kind
  store: Store
  hash: string
  targets: QueueTarget[]
  title: string
  reason: string
  reason_text: string
  numbers: Record<string, number>
  verdict: Verdict | null
  flags: Flag[]
  note: string
  change: { fields: QueueField[]; diff: string[]; diff_truncated: boolean }
  evidence: { turn: number; quote: string }[]
}

export type Queue = {
  version: 1
  generated?: string
  filtered: number
  truncated: boolean
  coverage_days: number | null
  upkeep_ready_on: string | null
  marks_watcher: boolean
  waiting: number
  invalid: number
  items: QueueItem[]
}

export type Mark = { id: string; decision: Decision; hash: string; marked_at: string }

export function isId(value: unknown): value is string {
  return typeof value === 'string' && ID_RE.test(value)
}

function oneOf<T extends string>(list: readonly T[], value: unknown): T | undefined {
  return typeof value === 'string' && (list as readonly string[]).includes(value) ? (value as T) : undefined
}

// Newlines carry meaning in entry text, so each line is cleaned on its own.
function lines(value: unknown, cap: number): string | undefined {
  if (typeof value !== 'string') return undefined
  const out = value
    .split(/\r?\n/)
    .map(part => clean(part, cap))
    .join('\n')

  return out.length > cap ? out.slice(0, cap) : out
}

function parseNumbers(value: unknown): Record<string, number> | undefined {
  if (value === undefined) return {}
  if (!isObj(value)) return undefined
  const out: Record<string, number> = {}
  for (const key of Object.keys(value).slice(0, QUEUE_LIMITS.numbers)) {
    const figure = num(value[key])
    if (figure === undefined || key === '__proto__') continue
    out[clean(key, QUEUE_LIMITS.key)] = figure
  }

  return out
}

function parseItem(value: unknown): QueueItem | null {
  if (!isObj(value)) return null
  const source = oneOf(SOURCES, value.source)
  const kind = oneOf(KINDS, value.kind)
  const store = oneOf(STORES, value.store)
  if (!isId(value.id) || typeof value.hash !== 'string' || !HASH_RE.test(value.hash) || !source || !kind || !store) return null
  const verdict = value.verdict === null || value.verdict === undefined ? null : oneOf(VERDICTS, value.verdict)
  if (verdict === undefined) return null
  const title = str(value.title, QUEUE_LIMITS.title)
  const numbers = parseNumbers(value.numbers)
  if (title === undefined || numbers === undefined) return null

  const flags: Flag[] = []
  for (const raw of Array.isArray(value.flags) ? value.flags : []) {
    const flag = oneOf(FLAGS, raw)
    if (flag === undefined) return null
    if (!flags.includes(flag)) flags.push(flag)
  }

  const targets: QueueTarget[] = []
  for (const raw of Array.isArray(value.targets) ? value.targets.slice(0, QUEUE_LIMITS.targets) : []) {
    if (!isObj(raw)) continue
    const slug = str(raw.slug, QUEUE_LIMITS.slug)
    if (slug !== undefined) targets.push({ slug, private: raw.private === true })
  }

  const change = isObj(value.change) ? value.change : {}
  const fields: QueueField[] = []
  for (const raw of Array.isArray(change.fields) ? change.fields.slice(0, QUEUE_LIMITS.fields) : []) {
    if (!isObj(raw)) continue
    const name = str(raw.name, QUEUE_LIMITS.fieldName)
    const before = lines(raw.before, QUEUE_LIMITS.fieldText)
    const after = lines(raw.after, QUEUE_LIMITS.fieldText)
    if (name !== undefined && before !== undefined && after !== undefined) fields.push({ name, before, after })
  }
  const diff: string[] = []
  for (const raw of Array.isArray(change.diff) ? change.diff.slice(0, QUEUE_LIMITS.diffLines) : []) {
    const text = str(raw, QUEUE_LIMITS.diffLine)
    if (text !== undefined) diff.push(text)
  }
  const evidence: { turn: number; quote: string }[] = []
  for (const raw of Array.isArray(value.evidence) ? value.evidence.slice(0, QUEUE_LIMITS.quotes) : []) {
    if (!isObj(raw)) continue
    const turn = int(raw.turn)
    const quote = str(raw.quote, QUEUE_LIMITS.quote)
    if (turn !== undefined && quote !== undefined) evidence.push({ turn, quote })
  }

  return {
    id: value.id,
    source,
    kind,
    store,
    hash: value.hash,
    targets,
    title,
    reason: str(value.reason, QUEUE_LIMITS.reason) ?? '',
    reason_text: str(value.reason_text, QUEUE_LIMITS.reasonText) ?? '',
    numbers,
    verdict,
    flags,
    note: str(value.note, QUEUE_LIMITS.note) ?? '',
    change: { fields, diff, diff_truncated: change.diff_truncated === true },
    evidence,
  }
}

export function parseQueue(text: string): Queue | null {
  const data = parseJson(text, QUEUE_MAX_BYTES)
  if (data === null || !Array.isArray(data.items)) return null
  const items: QueueItem[] = []
  for (const raw of data.items.slice(0, QUEUE_LIMITS.items)) {
    const item = parseItem(raw)
    if (item !== null) items.push(item)
  }
  const ready = typeof data.upkeep_ready_on === 'string' && DATE_RE.test(data.upkeep_ready_on) ? data.upkeep_ready_on : null

  return {
    version: 1,
    generated: str(data.generated, CAPS.word),
    filtered: Math.max(0, int(data.filtered) ?? 0),
    truncated: data.truncated === true,
    coverage_days: intOrNull(data.coverage_days) ?? null,
    upkeep_ready_on: ready,
    marks_watcher: data.marks_watcher === true,
    waiting: Math.max(items.length, int(data.waiting) ?? 0),
    invalid: Math.max(0, int(data.invalid) ?? 0),
    items,
  }
}

export function canMark(item: Pick<QueueItem, 'store' | 'flags'>): boolean {
  return item.store === 'private' && !item.flags.includes('leak') && !item.flags.includes('judge_leak') && !item.flags.includes('needs_terminal')
}

export function marksPath(dir: string): string {
  return `${dir.replace(/\/+$/, '') || ''}/${MARKS_NAME}`
}

const MARK_KEYS = ['id', 'decision', 'hash', 'marked_at']

function sameKeys(value: Obj, keys: string[]): boolean {
  const own = Object.keys(value)

  return own.length === keys.length && keys.every(key => own.includes(key))
}

function parseMark(value: unknown): Mark | null {
  if (!isObj(value) || !sameKeys(value, MARK_KEYS)) return null
  const decision = oneOf(DECISIONS, value.decision)
  const stampText = value.marked_at
  if (!isId(value.id) || !decision || typeof value.hash !== 'string' || !HASH_RE.test(value.hash)) return null
  if (typeof stampText !== 'string' || !STAMP_RE.test(stampText)) return null

  return { id: value.id, decision, hash: value.hash, marked_at: stampText }
}

export type MarksFile = { marks: Mark[]; doneAt: string | null }

// Strict: any bad mark, a duplicate id, too many marks or a bad done_at makes the file unreadable.
export function parseMarksFile(text: string): MarksFile | null {
  if (typeof text === 'string' && text.length <= MARKS_MAX_BYTES && text.trim() === '') return { marks: [], doneAt: null }
  const data = parseJson(text, MARKS_MAX_BYTES)
  if (data === null || !Array.isArray(data.marks) || data.marks.length > MAX_MARKS) return null
  const topKeys = data.done_at === undefined ? ['version', 'marks'] : ['version', 'marks', 'done_at']
  if (!sameKeys(data, topKeys)) return null
  let doneAt: string | null = null
  if (data.done_at !== undefined) {
    if (typeof data.done_at !== 'string' || !STAMP_RE.test(data.done_at)) return null
    doneAt = data.done_at
  }
  const marks: Mark[] = []
  for (const raw of data.marks) {
    const mark = parseMark(raw)
    if (mark === null || marks.some(other => other.id === mark.id)) return null
    marks.push(mark)
  }

  return { marks, doneAt }
}

export function parseMarks(text: string): Mark[] | null {
  return parseMarksFile(text)?.marks ?? null
}

// Key order is version, marks, done_at; done_at is left out when absent.
export function buildMarks(marks: readonly Mark[], doneAt: string | null = null): string {
  const valid = marks.map(parseMark).filter((mark): mark is Mark => mark !== null)
  const body: { version: number; marks: Mark[]; done_at?: string } = {
    version: 1,
    marks: valid.slice(-MAX_MARKS).map(mark => ({ id: mark.id, decision: mark.decision, hash: mark.hash, marked_at: mark.marked_at })),
  }
  if (doneAt !== null && STAMP_RE.test(doneAt)) body.done_at = doneAt

  return JSON.stringify(body)
}

export const REPORT_NAME = 'report.html'
export const REPORT_MISSING = 'report.html missing: kb/mnemosyne report writes it'
export const REPORT_COPY_LABEL = 'Copy report path'

// report.html sits next to health.json in the monitor directory.
export function reportPath(dir: string): string {
  return `${dir.replace(/\/+$/, '') || ''}/${REPORT_NAME}`
}

// The control for the report path: a copy button when the file exists, else plain text.
export function reportControl(path: string): { kind: 'copy'; label: string; path: string } | { kind: 'missing'; text: string } {
  if (path === '') return { kind: 'missing', text: REPORT_MISSING }

  return { kind: 'copy', label: REPORT_COPY_LABEL, path }
}

// A mark replaces any earlier mark of the same item; null removes it.
export function withMark(marks: readonly Mark[], id: string, mark: Mark | null): Mark[] {
  const rest = marks.filter(other => other.id !== id)

  return mark === null ? rest : [...rest, mark]
}

export function markFor(marks: readonly Mark[], item: Pick<QueueItem, 'id' | 'hash'>): { mark: Mark | null; isStale: boolean } {
  const found = marks.find(mark => mark.id === item.id)
  if (!found) return { mark: null, isStale: false }

  return found.hash === item.hash ? { mark: found, isStale: false } : { mark: null, isStale: true }
}

export function stampOf(nowMs: number): string {
  return new Date(nowMs).toISOString().replace(/\.[0-9]{3}Z$/, 'Z')
}
