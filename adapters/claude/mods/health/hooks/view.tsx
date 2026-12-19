// Pure drawing of the health row and the pane. The caller passes the element
// table from $.ui.resolve(e); this module holds no `$` and registers nothing.
// Everything is Text, Box and Button: file content is never drawn as Markdown.
import type { Card, Insights, Level, ReviewerRun, Snapshot } from './data'

// Props are checked by the engine on a real surface; a loose type keeps this
// module free of the engine's generated types.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Component = (props: any) => any
export type Ui = { Box: Component; Text: Component; Button: Component }

export type Tab = 'health' | 'usage' | 'kb' | 'reviewer'

export const TABS: readonly { id: Tab; label: string; hotkey: string }[] = [
  { id: 'health', label: 'Health', hotkey: '1' },
  { id: 'usage', label: 'Usage', hotkey: '2' },
  { id: 'kb', label: 'Knowledge base', hotkey: '3' },
  { id: 'reviewer', label: 'Reviewer', hotkey: '4' },
]

export type PaneOptions = {
  showNever: boolean
  onToggleNever: () => void
}

export const REFRESH_HINT = 'kb/mnemosyne status'
const NOT_YET = 'not available yet'
const SPARK = '▁▂▃▄▅▆▇█'
const ELLIPSIS = '…'

const LEVEL_COLOR: Record<Level, string | undefined> = {
  neutral: undefined,
  ok: 'success',
  warn: 'warning',
  bad: 'error',
}

const AUDIT_LABELS: readonly (readonly [string, string])[] = [
  ['Stale entries marked', 'stale_marked'],
  ['Prune candidates', 'prune_candidates'],
  ['Untagged evergreen', 'untagged_evergreen'],
  ['Nested-schema', 'nested_schema'],
  ['Missing metadata', 'missing_metadata'],
  ['Long descriptions', 'long_descriptions'],
  ['Invalid critical', 'invalid_critical'],
  ['Mandatory context over budget', 'mandatory_over_budget'],
  ['Duplicate slugs', 'duplicate_slugs'],
  ['Unfiled entries', 'unfiled'],
  ['Misfiled entries', 'misfiled'],
]

export function sparkline(values: readonly number[]): string {
  const max = Math.max(0, ...values)

  return values
    .map(value => {
      if (max <= 0 || value <= 0) return SPARK[0]
      const step = Math.ceil((value / max) * (SPARK.length - 1))

      return SPARK[Math.min(SPARK.length - 1, Math.max(0, step))]
    })
    .join('')
}

export function cut(text: string, width: number): string {
  if (text.length <= width) return text
  if (width <= 1) return ELLIPSIS.slice(0, Math.max(0, width))

  return text.slice(0, width - 1) + ELLIPSIS
}

export function percent(ratio: number | null | undefined): string {
  return typeof ratio === 'number' ? `${Math.round(ratio * 100)}%` : 'n/a'
}

export function age(seconds: number): string {
  if (seconds < 90) return 'just now'
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`
  if (seconds < 129600) return `${Math.round(seconds / 3600)} h ago`

  return `${Math.round(seconds / 86400)} d ago`
}

function reason(snap: Snapshot, code: string): string {
  return snap.reason_text[code] ?? code
}

function flagged(snap: Snapshot): Card[] {
  const bad = snap.cards.filter(card => card.level === 'bad')
  const warn = snap.cards.filter(card => card.level === 'warn')

  return [...bad, ...warn]
}

function badge(level: Level): string {
  return level === 'neutral' ? 'NEUTRAL' : level.toUpperCase()
}

export function aboveRow(ui: Ui, snap: Snapshot | null, width: number | undefined, onDetails: () => void) {
  if (!snap || (snap.level !== 'warn' && snap.level !== 'bad')) return null
  const { Box, Text, Button } = ui
  const parts = flagged(snap).map(card => {
    const first = card.reasons[0]

    return first === undefined ? card.title : `${card.title}: ${reason(snap, first)}`
  })
  const summary = parts.join(' · ')
  const room = width === undefined ? undefined : Math.max(1, width - badge(snap.level).length - 'Mnemosyne'.length - 'Details'.length - 12)

  return (
    <Box gap="sm">
      <Text weight="bold" color={LEVEL_COLOR[snap.level]}>
        {badge(snap.level)}
      </Text>
      <Text weight="bold">Mnemosyne</Text>
      <Text dimColor wrap="truncate-end">
        {room === undefined ? summary : cut(summary, room)}
      </Text>
      <Button key="details" label="Details" onPress={onDetails} />
    </Box>
  )
}

function line(ui: Ui, text: string, props: Record<string, unknown> = {}) {
  const { Text } = ui
  // A Text takes no key.
  const { key: _key, ...rest } = props

  return <Text {...rest}>{text}</Text>
}

function heading(ui: Ui, text: string) {
  return line(ui, text, { weight: 'bold' })
}

function missing(ui: Ui, what: string) {
  return line(ui, `${what}: ${NOT_YET}`, { dimColor: true })
}

function figureText(card: Card): string {
  return Object.keys(card.figures)
    .map(key => `${key} ${String(card.figures[key])}`)
    .join(', ')
}

function healthTab(ui: Ui, snap: Snapshot) {
  const { Box, Text } = ui
  if (snap.cards.length === 0) return line(ui, 'No cards in this snapshot.', { dimColor: true })

  return (
    <Box flexDirection="column">
      {snap.cards.map(card => (
        <Box key={`card-${card.id}`} flexDirection="column">
          <Box gap="sm">
            <Text weight="bold" color={LEVEL_COLOR[card.level]}>
              {`● ${badge(card.level)}`}
            </Text>
            <Text weight="bold">{card.title}</Text>
          </Box>
          {card.reasons.length > 0
            ? line(ui, card.reasons.map(code => `${reason(snap, code)}.`).join(' '))
            : line(ui, 'No findings.', { dimColor: true })}
          {Object.keys(card.figures).length > 0 && line(ui, figureText(card), { dimColor: true })}
        </Box>
      ))}
    </Box>
  )
}

function rangeText(values: readonly number[]): string {
  const total = values.reduce((sum, value) => sum + value, 0)

  return `min ${Math.min(...values)}, max ${Math.max(...values)}, total ${total}`
}

function perDay(ui: Ui, label: string, values: readonly number[]) {
  const { Box } = ui

  return (
    <Box flexDirection="column">
      {line(ui, `${label} (oldest to today)`)}
      {line(ui, sparkline(values), { mono: true })}
      {line(ui, values.length > 0 ? rangeText(values) : NOT_YET, { dimColor: true })}
    </Box>
  )
}

function topList(ui: Ui, title: string, rows: readonly { text: string; n: number; isPrivate: boolean }[] | undefined) {
  const { Box } = ui
  if (rows === undefined) return missing(ui, title)

  return (
    <Box flexDirection="column">
      {heading(ui, title)}
      {rows.length === 0 && line(ui, 'None in the last 30 days.', { dimColor: true })}
      {rows.map((row, index) => line(ui, `${row.n}x  ${row.text}${row.isPrivate ? ' (private)' : ''}`, { key: `${title}-${index}` }))}
    </Box>
  )
}

function usageTab(ui: Ui, snap: Snapshot, insights: Insights | null) {
  const { Box } = ui
  const usage = snap.usage30
  const body = usage ? (
    <Box flexDirection="column">
      {perDay(ui, 'Pushes per day', usage.pushes_per_day)}
      {perDay(ui, 'Searches per day', usage.searches_per_day)}
      {usage.push_latency_ms
        ? line(
            ui,
            `Push latency: median ${usage.push_latency_ms.median ?? 'n/a'} ms, p95 ${usage.push_latency_ms.p95 ?? 'n/a'} ms, budget ${usage.push_latency_ms.budget} ms (${usage.push_latency_ms.n} session pushes)`,
          )
        : missing(ui, 'Push latency')}
      {usage.push_usefulness
        ? line(
            ui,
            `Push usefulness: ${percent(usage.push_usefulness.ratio)} (${usage.push_usefulness.opened_30min} of ${usage.push_usefulness.pushed} pushed entries opened within 30 min)`,
          )
        : missing(ui, 'Push usefulness')}
      {usage.search_compliance
        ? line(
            ui,
            `Search compliance: ${percent(usage.search_compliance.ratio)} (${usage.search_compliance.searched_30min} of ${usage.search_compliance.sessions_pushed} sessions searched within 30 min)`,
          )
        : missing(ui, 'Search compliance')}
      {line(ui, `Searches per session: ${usage.searches_per_session ?? 'n/a'}`)}
    </Box>
  ) : (
    missing(ui, 'Usage measures')
  )

  return (
    <Box flexDirection="column" gap="sm">
      {heading(ui, 'Usage (30 d)')}
      {body}
      {topList(
        ui,
        'Top queries',
        insights?.top_queries.map(item => ({ text: item.query, n: item.n, isPrivate: false })),
      )}
      {topList(
        ui,
        'Top reads',
        insights?.top_reads.map(item => ({ text: item.slug, n: item.n, isPrivate: item.private })),
      )}
    </Box>
  )
}

function bar(value: number, max: number): string {
  if (max <= 0 || value <= 0) return ''

  return '█'.repeat(Math.max(1, Math.round((value / max) * 20)))
}

function kbTab(ui: Ui, snap: Snapshot, insights: Insights | null, opts: PaneOptions) {
  const { Box, Button } = ui
  const kb = snap.kb
  const store = snap.cards.find(card => card.id === 'kb-store')
  const audit = store
    ? AUDIT_LABELS.filter(([, key]) => typeof store.figures[key] === 'number').map(([label, key]) => `${label}: ${store.figures[key]}`)
    : []
  if (!kb || !kb.available) {
    return (
      <Box flexDirection="column" gap="sm">
        {heading(ui, 'Knowledge base')}
        {missing(ui, 'KB measures')}
        {audit.length > 0 && auditBlock(ui, audit)}
      </Box>
    )
  }
  const types = kb.by_type ?? {}
  const names = Object.keys(types).sort((a, b) => (types[b] ?? 0) - (types[a] ?? 0) || a.localeCompare(b))
  const top = Math.max(0, ...names.map(name => types[name] ?? 0))
  const weeks = kb.added_per_week
  const never = insights?.never_surfaced_90d

  return (
    <Box flexDirection="column" gap="sm">
      {heading(ui, 'Knowledge base')}
      {line(ui, `Entries: ${kb.total ?? 'n/a'} total, ${kb.active ?? 'n/a'} active`)}
      <Box flexDirection="column">
        {heading(ui, 'By type')}
        {names.map(name => line(ui, `${name.padEnd(12)} ${String(types[name]).padStart(4)}  ${bar(types[name] ?? 0, top)}`, { key: `type-${name}`, mono: true }))}
      </Box>
      <Box flexDirection="column">
        {heading(ui, 'Added per week (12 weeks, oldest to now)')}
        {weeks ? line(ui, sparkline(weeks), { mono: true }) : line(ui, NOT_YET, { dimColor: true })}
        {weeks && line(ui, rangeText(weeks), { dimColor: true })}
        {line(ui, `Unknown date: ${kb.added_unknown_date ?? 'n/a'}`, { dimColor: true })}
      </Box>
      <Box flexDirection="column">
        {heading(ui, 'Never surfaced')}
        {line(ui, `30 d: ${kb.never_surfaced_30d ?? 'n/a'}   90 d: ${kb.never_surfaced_90d ?? 'n/a'}`)}
        <Button key="toggle-never" label={opts.showNever ? 'Hide' : 'Show'} onPress={opts.onToggleNever} />
        {opts.showNever &&
          (never === undefined
            ? missing(ui, 'Never-surfaced list')
            : never.length === 0
              ? line(ui, 'None.', { dimColor: true })
              : never.map((item, index) => line(ui, `${item.slug}${item.private ? ' (private)' : ''}`, { key: `never-${index}` })))}
      </Box>
      {audit.length > 0 && auditBlock(ui, audit)}
    </Box>
  )
}

function auditBlock(ui: Ui, audit: readonly string[]) {
  const { Box } = ui

  return (
    <Box flexDirection="column">
      {heading(ui, 'Audit details')}
      {audit.map(text => line(ui, text, { key: `audit-${text}` }))}
    </Box>
  )
}

function runRow(run: ReviewerRun): string {
  const duration = run.duration_s === null ? 'n/a' : `${run.duration_s}s`

  return [
    run.started.padEnd(22),
    duration.padStart(7),
    String(run.sessions).padStart(9),
    String(run.proposals).padStart(10),
    String(run.failed).padStart(7),
    `  ${run.status}`,
  ].join(' ')
}

function reviewerTab(ui: Ui, snap: Snapshot) {
  const { Box } = ui
  const runs = snap.reviewer_runs
  const head = ['Started'.padEnd(22), 'Duration'.padStart(7), 'Sessions'.padStart(9), 'Proposals'.padStart(10), 'Failed'.padStart(7), '  Result'].join(' ')

  return (
    <Box flexDirection="column" gap="sm">
      {heading(ui, 'Reviewer')}
      {runs === undefined ? (
        missing(ui, 'Reviewer runs')
      ) : runs.length === 0 ? (
        line(ui, 'No reviewer runs recorded.', { dimColor: true })
      ) : (
        <Box flexDirection="column">
          {line(ui, head, { mono: true, dimColor: true })}
          {runs.map((run, index) => line(ui, runRow(run), { key: `run-${index}`, mono: true }))}
        </Box>
      )}
      {line(ui, `Sessions that failed repeatedly: ${snap.reviewer_repeat_failures ?? NOT_YET}`)}
    </Box>
  )
}

function content(ui: Ui, snap: Snapshot, insights: Insights | null, tab: Tab, opts: PaneOptions) {
  if (tab === 'usage') return usageTab(ui, snap, insights)
  if (tab === 'kb') return kbTab(ui, snap, insights, opts)
  if (tab === 'reviewer') return reviewerTab(ui, snap)

  return healthTab(ui, snap)
}

function stamp(snap: Snapshot, nowMs: number): string {
  if (!snap.generated) return 'snapshot time unknown'
  const then = Date.parse(snap.generated)
  if (Number.isNaN(then)) return 'snapshot time unknown'

  return `snapshot ${snap.generated} (${age(Math.max(0, (nowMs - then) / 1000))})`
}

export function pane(
  ui: Ui,
  snap: Snapshot | null,
  insights: Insights | null,
  tab: Tab,
  onTab: (tab: Tab) => void,
  nowMs: number,
  opts: PaneOptions,
) {
  const { Box, Text, Button } = ui

  return (
    <Box flexDirection="column" gap="sm">
      <Box gap="sm">
        <Text weight="bold">Mnemosyne</Text>
        {snap && (
          <Text weight="bold" color={LEVEL_COLOR[snap.level]}>
            {badge(snap.level)}
          </Text>
        )}
        {snap && <Text dimColor>{stamp(snap, nowMs)}</Text>}
      </Box>
      <Text dimColor>{`Refresh with ${REFRESH_HINT}`}</Text>
      {snap ? (
        <Box flexDirection="column" gap="sm">
          <Box gap="sm">
            {TABS.map(item => (
              <Button
                key={`tab-${item.id}`}
                label={item.label}
                hotkey={item.hotkey}
                variant={item.id === tab ? 'primary' : 'secondary'}
                onPress={() => onTab(item.id)}
              >
                {item.id === tab ? <Text underline>{item.label}</Text> : item.label}
              </Button>
            ))}
          </Box>
          {content(ui, snap, insights, tab, opts)}
        </Box>
      ) : (
        <Text>{`The snapshot is missing or unreadable. Run ${REFRESH_HINT} to write it.`}</Text>
      )}
    </Box>
  )
}
