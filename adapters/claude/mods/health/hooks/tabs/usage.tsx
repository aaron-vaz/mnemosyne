// The Usage tab: number tiles with gauges, day charts, the activity mix and the
// ranked top queries and reads.
import { CAPS, clean } from '../data'
import type { Insights, Snapshot } from '../data'
import { TYPE_PALETTE, budgetColor, card, chip, clampPercent, dayBars, fmt, gauge, heading, line, missing, NOT_YET, percent, rangeText, ratioPercent, stacked, tile } from '../ui'
import type { Segment, Ui } from '../ui'

const SEARCHES_GAUGE_MAX = 5
const TOP_SHOWN = 10

function tiles(ui: Ui, snap: Snapshot) {
  const { Box } = ui
  const usage = snap.usage30
  if (!usage) return missing(ui, 'Usage measures')
  const latency = usage.push_latency_ms
  const useful = usage.push_usefulness
  const compliance = usage.search_compliance
  const perSession = usage.searches_per_session

  return (
    <Box flexWrap="wrap">
      {tile(
        ui,
        'tile-latency',
        latency
          ? {
              label: 'push latency, median / 95th',
              value: `${fmt(latency.median)} / ${fmt(latency.p95)} ms`,
              note: `budget ${fmt(latency.budget)} ms, ${fmt(latency.n)} session pushes`,
              gaugeNode: gauge(ui, ratioPercent(latency.p95, latency.budget), budgetColor(latency.p95, latency.budget), 'gauge-latency'),
            }
          : { label: 'push latency', value: 'n/a', note: NOT_YET },
      )}
      {tile(
        ui,
        'tile-opened',
        useful
          ? {
              label: 'pushed entries opened in 30 min',
              value: percent(useful.ratio),
              note: `${fmt(useful.opened_30min)} of ${fmt(useful.pushed)}`,
              gaugeNode: gauge(ui, clampPercent((useful.ratio ?? 0) * 100), 'permission', 'gauge-opened'),
            }
          : { label: 'pushed entries opened', value: 'n/a', note: NOT_YET },
      )}
      {tile(
        ui,
        'tile-compliance',
        compliance
          ? {
              label: 'sessions that searched after a push',
              value: percent(compliance.ratio),
              note: `${fmt(compliance.searched_30min)} of ${fmt(compliance.sessions_pushed)}`,
              gaugeNode: gauge(ui, clampPercent((compliance.ratio ?? 0) * 100), 'success', 'gauge-compliance'),
            }
          : { label: 'search compliance', value: 'n/a', note: NOT_YET },
      )}
      {tile(ui, 'tile-per-session', {
        label: 'agent searches per session',
        value: fmt(perSession),
        gaugeNode: gauge(ui, ratioPercent(perSession, SEARCHES_GAUGE_MAX), 'suggestion', 'gauge-per-session'),
      })}
    </Box>
  )
}

function perDay(ui: Ui, snap: Snapshot, key: string, title: string, values: readonly number[]) {
  const { Box } = ui
  const total = values.reduce((sum, value) => sum + value, 0)
  const days = values.length > 0 ? `${values.length} days, ${total} total` : NOT_YET

  return card(
    ui,
    key,
    title,
    <Box flexDirection="column">
      {line(ui, days, { dimColor: true })}
      {values.length > 1 ? dayBars(ui, `${key}-bars`, values, snap.generated, 1, 5) : null}
      {values.length > 0 && line(ui, rangeText(values), { dimColor: true })}
    </Box>,
  )
}

function activity(ui: Ui, snap: Snapshot) {
  const pushes = snap.pushes
  const usage = snap.usage
  const parts: readonly (readonly [string, number | undefined])[] = [
    ['session', pushes?.session],
    ['rule', pushes?.rule],
    ['action', pushes?.action],
    ['guard', pushes?.guard],
    ['search', usage?.searches],
    ['open', usage?.opens],
  ]
  const segments: Segment[] = parts
    .filter((part): part is readonly [string, number] => typeof part[1] === 'number')
    .map(([label, value], index) => ({ label, value, color: TYPE_PALETTE[index % TYPE_PALETTE.length] ?? 'permission' }))
  if (segments.length === 0) return missing(ui, 'Activity by type')

  return card(ui, 'activity', 'Activity by type', stacked(ui, 'activity-bar', segments))
}

type Row = { text: string; n: number; isPrivate: boolean }

function ranked(ui: Ui, title: string, cap: number, rows: readonly Row[] | undefined) {
  const { Box } = ui
  if (rows === undefined) return missing(ui, title)
  const shown = rows.slice(0, TOP_SHOWN)
  const top = Math.max(0, ...shown.map(row => row.n))

  return card(
    ui,
    `top-${title}`,
    title,
    <Box flexDirection="column">
      {rows.length === 0 && line(ui, 'None in the last 30 days.', { dimColor: true })}
      {shown.map((row, index) => (
        <Box key={`${title}-${index}`} gap="sm">
          {line(ui, String(index + 1).padStart(2), { dimColor: true })}
          <Box flexGrow={1} gap="sm">
            {line(ui, clean(row.text, cap))}
            {row.isPrivate && chip(ui, '[private]', 'warning', `${title}-private-${index}`)}
          </Box>
          <Box width={12}>{gauge(ui, ratioPercent(row.n, top), 'permission', `${title}-bar-${index}`)}</Box>
          {line(ui, fmt(row.n), { weight: 'bold' })}
        </Box>
      ))}
      {rows.length > shown.length && line(ui, `Top ${shown.length} of ${rows.length} shown.`, { dimColor: true })}
    </Box>,
  )
}

export function usageTab(ui: Ui, snap: Snapshot, insights: Insights | null) {
  const { Box } = ui
  const usage = snap.usage30

  return (
    <Box flexDirection="column" gap="sm">
      {heading(ui, 'Usage (30 d)')}
      {tiles(ui, snap)}
      {usage && perDay(ui, snap, 'per-day-pushes', 'Pushes per day', usage.pushes_per_day)}
      {usage && perDay(ui, snap, 'per-day-searches', 'Agent searches per day', usage.searches_per_day)}
      {activity(ui, snap)}
      {ranked(
        ui,
        'Top queries',
        CAPS.query,
        insights?.top_queries.map(item => ({ text: item.query, n: item.n, isPrivate: false })),
      )}
      {ranked(
        ui,
        'Top reads',
        CAPS.slug,
        insights?.top_reads.map(item => ({ text: item.slug, n: item.n, isPrivate: item.private })),
      )}
    </Box>
  )
}
