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
const UNSAFE = /[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff]/g

type Obj = Record<string, unknown>

function isObj(value: unknown): value is Obj {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function clean(value: string, cap: number): string {
  const text = value.replace(UNSAFE, '')

  return text.length > cap ? text.slice(0, cap) : text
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
