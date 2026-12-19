// The Knowledge base tab: store tiles, types, weekly growth, reach and quality.
import { CAPS, clean } from '../data'
import type { Insights, KbStats, Snapshot } from '../data'
import { TYPE_PALETTE, card, chip, dayBars, fmt, gauge, heading, line, missing, NOT_YET, ratioPercent, rangeText, stacked, tile } from '../ui'
import type { PaneOptions, Segment, Ui } from '../ui'

const QUALITY_LABELS: readonly (readonly [string, string])[] = [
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

const REACH_WINDOWS: readonly (readonly [string, number])[] = [
  ['30 d', 30],
  ['90 d', 90],
]
const NEVER_SHOWN = 50

// The snapshot may carry the log coverage and the store split; parseKb passes
// them on only once data.ts knows them, so each is read as optional.
type KbReading = KbStats & { log_coverage_days?: number; public?: number; private?: number }

function count(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined
}

function storeTiles(ui: Ui, kb: KbReading) {
  const { Box } = ui
  const total = count(kb.total)
  const active = count(kb.active)
  const open = count(kb.public)
  const hidden = count(kb.private)

  return (
    <Box flexWrap="wrap">
      {tile(ui, 'tile-total', { label: 'entries', value: fmt(total), note: `${fmt(kb.added_unknown_date)} without a date` })}
      {tile(ui, 'tile-active', {
        label: 'active',
        value: fmt(active),
        gaugeNode: gauge(ui, ratioPercent(active, total ?? 0), 'success', 'gauge-active'),
      })}
      {open !== undefined && tile(ui, 'tile-public', { label: 'public in this repo', value: fmt(open) })}
      {hidden !== undefined && tile(ui, 'tile-private', { label: 'private kb/private', value: fmt(hidden) })}
    </Box>
  )
}

function types(ui: Ui, kb: KbReading) {
  const { Box } = ui
  const byType = kb.by_type ?? {}
  const names = Object.keys(byType).sort((a, b) => (byType[b] ?? 0) - (byType[a] ?? 0) || a.localeCompare(b))
  const top = Math.max(0, ...names.map(name => byType[name] ?? 0))
  const segments: Segment[] = names.map((name, index) => ({
    label: clean(name, CAPS.word),
    value: byType[name] ?? 0,
    color: TYPE_PALETTE[index % TYPE_PALETTE.length] ?? 'permission',
  }))

  return card(
    ui,
    'types',
    'By type',
    <Box flexDirection="column">
      {stacked(ui, 'types-bar', segments)}
      {names.map((name, index) => (
        <Box key={`type-${name}`} gap="sm">
          <Box width={14}>{line(ui, clean(name, CAPS.word))}</Box>
          <Box width={12}>{gauge(ui, ratioPercent(byType[name], top), TYPE_PALETTE[index % TYPE_PALETTE.length], `type-bar-${name}`)}</Box>
          {line(ui, fmt(byType[name]), { weight: 'bold' })}
        </Box>
      ))}
    </Box>,
  )
}

function growth(ui: Ui, snap: Snapshot, kb: KbReading) {
  const { Box } = ui
  const weeks = kb.added_per_week
  const unknown = count(kb.added_unknown_date)

  return card(
    ui,
    'growth',
    'Added per week',
    <Box flexDirection="column">
      {weeks && weeks.length > 1 ? dayBars(ui, 'growth-bars', weeks, snap.generated, 7, 4) : line(ui, weeks ? '' : NOT_YET, { dimColor: true })}
      {weeks && line(ui, `${weeks.length} weeks, ${rangeText(weeks)}`, { dimColor: true })}
      {unknown !== undefined && unknown > 0 && line(ui, `${unknown} undated entries not shown`, { dimColor: true })}
    </Box>,
  )
}

function reach(ui: Ui, kb: KbReading, insights: Insights | null, opts: PaneOptions) {
  const { Box, Button } = ui
  const coverage = count(kb.log_coverage_days)
  const widest = REACH_WINDOWS[REACH_WINDOWS.length - 1]?.[1] ?? 90
  const figures: Record<number, unknown> = { 30: kb.never_surfaced_30d, 90: kb.never_surfaced_90d }
  const covered = coverage !== undefined && coverage >= widest
  const never = insights?.never_surfaced_90d

  return card(
    ui,
    'reach',
    'Reach',
    <Box flexDirection="column">
      {REACH_WINDOWS.map(([label, window]) =>
        line(ui, `${coverage !== undefined && coverage >= window ? fmt(figures[window]) : 'n/a'}  never surfaced, ${label}`, { key: `reach-${window}` }),
      )}
      {coverage === undefined && line(ui, 'The events log coverage is unknown, so reach shows n/a.', { dimColor: true })}
      {coverage !== undefined && !covered && line(ui, `The log covers ${fmt(coverage)} days. Counts start at 30 days and the longest window needs ${widest}.`, { dimColor: true })}
      {covered && (
        <Box flexDirection="column">
          <Button key="toggle-never" label={opts.showNever ? 'Hide' : 'Show'} onPress={opts.onToggleNever} />
          {opts.showNever &&
            (never === undefined
              ? missing(ui, 'Never-surfaced list')
              : never.length === 0
                ? line(ui, 'None.', { dimColor: true })
                : never.slice(0, NEVER_SHOWN).map((item, index) => (
                    <Box key={`never-${index}`} gap="sm">
                      {line(ui, clean(item.slug, CAPS.slug))}
                      {item.private && chip(ui, '[private]', 'warning', `never-private-${index}`)}
                    </Box>
                  )))}
        </Box>
      )}
    </Box>,
  )
}

function quality(ui: Ui, snap: Snapshot) {
  const { Box } = ui
  const store = snap.cards.find(item => item.id === 'kb-store')
  const rows = store
    ? QUALITY_LABELS.filter(([, key]) => typeof store.figures[key] === 'number').map(([label, key]) => [label, Number(store.figures[key])] as const)
    : []
  if (rows.length === 0) return null

  return card(
    ui,
    'quality',
    'Quality',
    <Box flexDirection="column">
      {rows.map(([label, value]) => (
        <Box key={`quality-${label}`} gap="sm">
          {line(ui, value === 0 ? '✓' : '●', { color: value === 0 ? 'success' : 'warning', weight: 'bold' })}
          <Box flexGrow={1}>{line(ui, label)}</Box>
          {line(ui, fmt(value), { weight: 'bold' })}
        </Box>
      ))}
    </Box>,
  )
}

export function kbTab(ui: Ui, snap: Snapshot, insights: Insights | null, opts: PaneOptions) {
  const { Box } = ui
  const kb: KbReading | undefined = snap.kb
  if (!kb || !kb.available) {
    return (
      <Box flexDirection="column" gap="sm">
        {heading(ui, 'Knowledge base')}
        {missing(ui, 'KB measures')}
        {quality(ui, snap)}
      </Box>
    )
  }

  return (
    <Box flexDirection="column" gap="sm">
      {heading(ui, 'Knowledge base')}
      {storeTiles(ui, kb)}
      {types(ui, kb)}
      {growth(ui, snap, kb)}
      {reach(ui, kb, insights, opts)}
      {quality(ui, snap)}
    </Box>
  )
}
