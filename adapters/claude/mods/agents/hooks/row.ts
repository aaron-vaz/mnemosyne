const RESET = '\x1b[0m'
const DIM = '\x1b[2m'
const BOLD = '\x1b[1m'
const GREEN = '\x1b[32m'
const YELLOW = '\x1b[33m'
const ORANGE = '\x1b[38;5;208m'
const RED = '\x1b[31m'
const GRAY = '\x1b[90m'

const TIER_COLORS: Record<string, string> = {
  opus: '\x1b[38;5;141m',
  sonnet: '\x1b[38;5;75m',
  haiku: '\x1b[38;5;114m',
  fable: '\x1b[38;5;214m',
}

const SPARK = '▁▂▃▄▅▆▇█'
const SPARK_POINTS = 8
const DEFAULT_COLUMNS = 100
const ANSI_AT_START = /^\x1b\[[0-9;]*m/
const ANSI_ALL = /\x1b\[[0-9;]*m/g

export type RowProps = {
  type?: unknown
  name?: unknown
  status?: unknown
  label?: unknown
  description?: unknown
  startTime?: unknown
  model?: unknown
  effort?: unknown
  contextWindowSize?: unknown
  tokenCount?: unknown
  tokenSamples?: unknown
  columns?: unknown
}

// Untrusted text is one line with no control, escape or bidi-override bytes,
// so only this module's own SGR codes reach the terminal.
export function sanitize(value: unknown): string {
  if (value == null) return ''
  return String(value)
    .replace(/\s+/g, ' ')
    .replace(/[\u0000-\u001f\u007f-\u009f\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, '')
    .trim()
}

export function buildRow(props: RowProps, now: number, columns?: unknown): string {
  const status = sanitize(props.status).toLowerCase()
  const running = status === 'running'
  const role = sanitize(props.type) || sanitize(props.name)
  const tier = modelTier(sanitize(props.model))
  const tierColor = TIER_COLORS[tier.family] || GRAY

  const parts: string[] = [statusGlyph(status)]
  if (role) parts.push(`${BOLD}${role}${RESET}`)
  if (tier.short) parts.push(`${tierColor}${tier.short}${RESET}`)

  const start = Number(props.startTime)
  if (running && start > 0) {
    parts.push(`${GRAY}${formatDuration(Math.max(0, Math.floor((now - start) / 1000)))}${RESET}`)
  } else if (!running && status) {
    parts.push(`${GRAY}${status}${RESET}`)
  }

  const tokens = Number(props.tokenCount) || 0
  const windowSize = Number(props.contextWindowSize) || 0
  if (windowSize > 0 && tokens > 0) {
    const pct = Math.min(100, Math.round((tokens / windowSize) * 100))
    parts.push(`${contextColor(pct)}${pct}%${RESET} ${DIM}${formatTokens(tokens)}${RESET}`)
  } else if (tokens > 0) {
    parts.push(`${DIM}${formatTokens(tokens)}${RESET}`)
  }

  const spark = sparkline(props.tokenSamples)
  if (spark) parts.push(`${GRAY}${spark}${RESET}`)
  const effort = sanitize(props.effort)
  if (effort) parts.push(`${DIM}⚡${effort}${RESET}`)

  let head = parts.join(' ')
  const label = sanitize(props.label) || sanitize(props.description)
  if (label) head += ` ${DIM}${label}${RESET}`

  const requested = Number(columns)
  const width = Math.max(1, (requested > 0 ? Math.floor(requested) : DEFAULT_COLUMNS) - 1)
  return truncate(head, width)
}

function modelTier(id: string): { family: string; short: string } {
  if (!id) return { family: '', short: '' }
  const match = id.match(/(opus|sonnet|haiku|fable)/i)
  if (!match || match.index === undefined) return { family: '', short: id.replace(/^claude-/, '') }
  const family = match[1]!.toLowerCase()
  const version = id
    .slice(match.index + family.length)
    .replace(/-\d{8}$/, '')
    .replace(/\[.*\]$/, '')
  return { family, short: family + version }
}

function statusGlyph(status: string): string {
  if (status === 'running') return `${ORANGE}●${RESET}`
  if (['completed', 'complete', 'done', 'succeeded', 'success'].includes(status)) return `${GREEN}✓${RESET}`
  if (['failed', 'error', 'errored'].includes(status)) return `${RED}✗${RESET}`
  if (['killed', 'stopped', 'cancelled', 'canceled'].includes(status)) return `${GRAY}■${RESET}`
  if (['pending', 'queued', 'starting'].includes(status)) return `${YELLOW}○${RESET}`
  return `${GRAY}·${RESET}`
}

function contextColor(pct: number): string {
  if (pct < 50) return GREEN
  if (pct < 65) return YELLOW
  if (pct < 80) return ORANGE
  return RED
}

function sparkline(samples: unknown): string {
  if (!Array.isArray(samples) || samples.length < 2) return ''
  const recent = samples.slice(-SPARK_POINTS).map(Number).filter(Number.isFinite)
  if (recent.length < 2) return ''
  const max = Math.max(...recent)
  if (max <= 0) return ''
  return recent
    .map(v => SPARK[Math.max(0, Math.min(SPARK.length - 1, Math.floor((v / max) * (SPARK.length - 1))))])
    .join('')
}

function formatTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1000) return `${Math.round(n / 1000)}k`
  return String(n)
}

function formatDuration(totalSeconds: number): string {
  const h = Math.floor(totalSeconds / 3600)
  const m = Math.floor((totalSeconds % 3600) / 60)
  const s = totalSeconds % 60
  if (h > 0) return `${h}h ${m}m`
  if (m > 0) return `${m}m ${s}s`
  return `${s}s`
}

export function visibleLength(str: string): number {
  return Array.from(str.replace(ANSI_ALL, '')).length
}

// Cut to `width` visible cells and close any open color.
function truncate(str: string, width: number): string {
  if (visibleLength(str) <= width) return str + RESET
  const limit = width - 1
  let visible = 0
  let out = ''
  let i = 0
  while (i < str.length && visible < limit) {
    const ansi = str.slice(i).match(ANSI_AT_START)
    if (ansi) {
      out += ansi[0]
      i += ansi[0].length
      continue
    }
    const ch = String.fromCodePoint(str.codePointAt(i)!)
    out += ch
    visible += 1
    i += ch.length
  }
  return `${out}…${RESET}`
}
