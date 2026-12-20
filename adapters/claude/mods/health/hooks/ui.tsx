// Types and drawing helpers shared by the shell and the tab modules. Pure: no
// `$`, nothing registered. Everything drawn is Text, Box and Button (plus Svg
// where the surface has it): file content is never drawn as Markdown.
import type { Card, Decision, Level, Mark, Queue, QueueItem } from './data'

// Props are checked by the engine on a real surface; a loose type keeps this
// module free of the engine's generated types.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Component = (props: any) => any
// Svg is absent on the terminal.
export type Ui = { Box: Component; Text: Component; Button: Component; Svg?: Component }

export type Tab = 'health' | 'usage' | 'kb' | 'reviewer' | 'proposals'

export const TABS: readonly { id: Tab; label: string; hotkey: string }[] = [
  { id: 'health', label: 'Health', hotkey: '1' },
  { id: 'usage', label: 'Usage', hotkey: '2' },
  { id: 'kb', label: 'Knowledge base', hotkey: '3' },
  { id: 'reviewer', label: 'Reviewer', hotkey: '4' },
  { id: 'proposals', label: 'Proposals', hotkey: '5' },
]

export type QueueFilter = 'all' | 'session' | 'monitor'

export type ProposalsOptions = {
  queue: Queue | null
  marks: readonly Mark[]
  selected: string | null
  filter: QueueFilter
  error: string
  onSelect: (id: string) => void
  onFilter: (filter: QueueFilter) => void
  onMark: (item: QueueItem, decision: Decision | null) => void
  // done_at of the marks file, '' when unset; onDone writes it.
  doneAt?: string
  onDone?: () => void
  onCopy: (item: QueueItem, decision: 'accept' | 'reject', press?: { surface?: unknown }) => void
}

export type PaneOptions = {
  showNever: boolean
  onToggleNever: () => void
  proposals?: ProposalsOptions
  onInvestigate?: (cards: readonly Card[]) => void
  // Absolute path of report.html, '' when it is missing. Undefined draws no control.
  reportPath?: string
  onCopyReport?: (press?: { surface?: unknown }) => void
}

export const REFRESH_HINT = 'kb/mnemosyne status'
export const NOT_YET = 'not available yet'
const SPARK = '▁▂▃▄▅▆▇█'
const ELLIPSIS = '…'

export const LEVEL_COLOR: Record<Level, string | undefined> = {
  neutral: undefined,
  ok: 'success',
  warn: 'warning',
  bad: 'error',
}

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

export function badge(level: Level): string {
  return level === 'neutral' ? 'NEUTRAL' : level.toUpperCase()
}

export function line(ui: Ui, text: string, props: Record<string, unknown> = {}) {
  const { Text } = ui
  // A Text takes no key.
  const { key: _key, ...rest } = props

  return <Text {...rest}>{text}</Text>
}

export function heading(ui: Ui, text: string) {
  return line(ui, text, { weight: 'bold' })
}

export function missing(ui: Ui, what: string) {
  return line(ui, `${what}: ${NOT_YET}`, { dimColor: true })
}

// The sentence for a reason code, or the code itself: an inherited key such as `constructor` is not a sentence.
export function reasonText(snap: { reason_text: Record<string, string> }, code: string): string {
  return Object.prototype.hasOwnProperty.call(snap.reason_text, code) ? (snap.reason_text[code] ?? code) : code
}

export function rangeText(values: readonly number[]): string {
  const total = values.reduce((sum, value) => sum + value, 0)

  return `min ${Math.min(...values)}, max ${Math.max(...values)}, total ${total}`
}

// ---- Tiles, gauges, bars, chips. Percent values are clamped to 0..100 here,
// so a hostile number can never size an element out of range.

export const TYPE_PALETTE: readonly string[] = ['permission', 'suggestion', 'remember', 'claude', 'planMode', 'autoAccept']
const BLOCK_WIDTH = 20

export function clampPercent(value: unknown): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) return 0

  return Math.min(100, Math.max(0, Math.round(value)))
}

export function ratioPercent(value: unknown, max: number): number {
  if (typeof value !== 'number' || !Number.isFinite(value) || !(max > 0)) return 0

  return clampPercent((value / max) * 100)
}

// Green below 75%, amber to 100%, red beyond: for a measure against a budget.
export function budgetColor(value: unknown, max: number): string {
  const share = typeof value === 'number' && Number.isFinite(value) && max > 0 ? value / max : 0
  if (share >= 1) return 'error'
  if (share >= 0.75) return 'warning'

  return 'success'
}

export function fmt(value: unknown): string {
  return typeof value === 'number' && Number.isFinite(value) ? String(Math.round(value * 10) / 10) : 'n/a'
}

export function blocks(percentValue: number, width: number = BLOCK_WIDTH): string {
  const filled = Math.round((clampPercent(percentValue) / 100) * width)

  return '█'.repeat(filled) + '░'.repeat(width - filled)
}

// Boxes with a background on a surface that draws them (it has Svg), block
// characters on the terminal.
export function gauge(ui: Ui, percentValue: number, color: string | undefined, key: string) {
  const { Box, Text } = ui
  const share = clampPercent(percentValue)
  if (!ui.Svg) {
    return (
      <Text key={key} color={color} mono>
        {blocks(share)}
      </Text>
    )
  }

  return (
    <Box key={key} height={1} width="100%" backgroundColor="inactive">
      <Box width={`${share}%`} height={1} backgroundColor={color ?? 'permission'} />
    </Box>
  )
}

export function chip(ui: Ui, text: string, color: string | undefined, key: string) {
  const { Text } = ui

  return (
    <Text key={key} color={color} weight="bold">
      {text}
    </Text>
  )
}

export function card(ui: Ui, key: string, title: string | null, children: unknown) {
  const { Box } = ui

  return (
    <Box key={key} flexDirection="column" borderStyle="round" borderColor="promptBorder" paddingX={1}>
      {title !== null && line(ui, title, { weight: 'bold' })}
      {children}
    </Box>
  )
}

export type TileOptions = { label: string; value: string; note?: string; gaugeNode?: unknown }

// Half the row, so two tiles side by side make the 2x2 grid.
export function tile(ui: Ui, key: string, options: TileOptions) {
  const { Box } = ui

  return (
    <Box key={key} width="50%">
      <Box flexDirection="column" borderStyle="round" borderColor="promptBorder" paddingX={1} flexGrow={1}>
        {line(ui, options.value, { weight: 'bold' })}
        {line(ui, options.label)}
        {options.note !== undefined && line(ui, options.note, { dimColor: true })}
        {options.gaugeNode}
      </Box>
    </Box>
  )
}

export type Segment = { label: string; value: number; color: string }

// One bar split by share, plus a legend line below it.
export function stacked(ui: Ui, key: string, segments: readonly Segment[]) {
  const { Box, Text } = ui
  const live = segments.filter(segment => Number.isFinite(segment.value) && segment.value > 0)
  const total = live.reduce((sum, segment) => sum + segment.value, 0)

  return (
    <Box key={key} flexDirection="column">
      {total > 0 && (
        <Box>
          {live.map(segment => {
            const share = clampPercent((segment.value / total) * 100)
            if (!ui.Svg) {
              return (
                <Text key={`seg-${segment.label}`} color={segment.color} mono>
                  {'█'.repeat(Math.max(1, Math.round((share / 100) * 30)))}
                </Text>
              )
            }

            return <Box key={`seg-${segment.label}`} width={`${Math.max(1, share)}%`} height={1} backgroundColor={segment.color} />
          })}
        </Box>
      )}
      <Box flexWrap="wrap" gap="sm">
        {segments.map(segment => (
          <Text key={`legend-${segment.label}`} color={segment.color}>
            {`● ${segment.label} ${fmt(segment.value)}`}
          </Text>
        ))}
      </Box>
    </Box>
  )
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

// "Nov 20" for the day `back` days (or weeks of 7) before the snapshot day.
export function dayLabel(generated: string | undefined, back: number): string | null {
  if (generated === undefined) return null
  const then = Date.parse(generated)
  if (Number.isNaN(then) || !Number.isFinite(back)) return null
  const day = new Date(then - back * 86400000)

  return `${MONTHS[day.getUTCMonth()]} ${day.getUTCDate()}`
}

// Block bars for a series with `count` date labels spread underneath.
export function dayBars(ui: Ui, key: string, values: readonly number[], generated: string | undefined, stepDays: number, labels: number) {
  const { Box } = ui
  const last = values.length - 1
  const shown = Array.from({ length: labels }, (_, index) => Math.round((last * index) / Math.max(1, labels - 1)))
  const texts = shown.map(index => dayLabel(generated, (last - index) * stepDays))

  return (
    <Box key={key} flexDirection="column">
      {line(ui, sparkline(values), { mono: true })}
      {texts.every(text => text !== null) && (
        <Box justifyContent="space-between">
          {texts.map((text, index) => line(ui, text ?? '', { key: `${key}-d${index}`, dimColor: true }))}
        </Box>
      )}
    </Box>
  )
}
