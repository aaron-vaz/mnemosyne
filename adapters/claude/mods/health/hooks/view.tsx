// Pure drawing of the health row and the pane. The caller passes the element
// table from $.ui.resolve(e); this module holds no `$` and registers nothing.
// Everything is Text, Box and Button, plus Svg for the icon where the surface
// has it: file content is never drawn as Markdown.
import { reportControl } from './data'
import type { Card, Insights, Snapshot } from './data'
import { ICON_SVG } from './icon'
import { healthTab } from './tabs/health'
import { kbTab } from './tabs/kb'
import { proposalsTab } from './tabs/proposals'
import { reviewerTab } from './tabs/reviewer'
import { usageTab } from './tabs/usage'
import { LEVEL_COLOR, REFRESH_HINT, TABS, age, badge, cut, reasonText } from './ui'
import type { PaneOptions, Tab, Ui } from './ui'

export { CARD_TITLES, REASON_FIX, fixFor, investigateText } from './tabs/health'
export { copyCommand } from './tabs/proposals'
export { ICON_SVG } from './icon'
export { REFRESH_HINT, TABS, age, cut, percent, sparkline } from './ui'
export type { PaneOptions, ProposalsOptions, QueueFilter, Tab, Ui } from './ui'

function reason(snap: Snapshot, code: string): string {
  return reasonText(snap, code)
}

function flagged(snap: Snapshot): Card[] {
  const bad = snap.cards.filter(card => card.level === 'bad')
  const warn = snap.cards.filter(card => card.level === 'warn')

  return [...bad, ...warn]
}

export function aboveRow(
  ui: Ui,
  snap: Snapshot | null,
  width: number | undefined,
  onDetails: () => void,
  onInvestigate?: (cards: readonly Card[]) => void,
) {
  if (!snap || (snap.level !== 'warn' && snap.level !== 'bad')) return null
  const { Box, Text, Button } = ui
  const cards = flagged(snap)
  const parts = cards.map(card => {
    const first = card.reasons[0]

    return first === undefined ? card.title : `${card.title}: ${reason(snap, first)}`
  })
  const summary = parts.join(' · ')
  const buttons = 'Details'.length + (onInvestigate ? 'Investigate'.length + 4 : 0)
  const room = width === undefined ? undefined : Math.max(1, width - badge(snap.level).length - 'Mnemosyne'.length - buttons - 12)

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
      {onInvestigate && <Button key="investigate" label="Investigate" onPress={() => onInvestigate(cards)} />}
    </Box>
  )
}

function content(ui: Ui, snap: Snapshot, insights: Insights | null, tab: Tab, opts: PaneOptions) {
  if (tab === 'proposals') return proposalsTab(ui, opts.proposals)
  if (tab === 'usage') return usageTab(ui, snap, insights)
  if (tab === 'kb') return kbTab(ui, snap, insights, opts)
  if (tab === 'reviewer') return reviewerTab(ui, snap, opts.proposals?.queue ? opts.proposals.queue.waiting : null)

  return healthTab(ui, snap, opts.onInvestigate)
}

function stamp(snap: Snapshot, nowMs: number): string {
  if (!snap.generated) return 'snapshot time unknown'
  const then = Date.parse(snap.generated)
  if (Number.isNaN(then)) return 'snapshot time unknown'

  return `snapshot ${snap.generated} (${age(Math.max(0, (nowMs - then) / 1000))})`
}

// Copy report path button when report.html exists, else plain text. Drawn only when the caller wires it.
function reportRow(ui: Ui, opts: PaneOptions) {
  const { Text, Button } = ui
  if (opts.reportPath === undefined || !opts.onCopyReport) return null
  const control = reportControl(opts.reportPath)
  if (control.kind === 'missing') return <Text dimColor>{control.text}</Text>
  const onCopy = opts.onCopyReport

  return (
    <Button key="copy-report" label={control.label} onPress={(press: { surface?: unknown }) => onCopy(press)}>
      {control.label}
    </Button>
  )
}

function icon(ui: Ui) {
  const { Box, Text, Svg } = ui
  if (Svg) return <Svg key="icon" source={ICON_SVG} alt="Mnemosyne" width={28} height={28} />

  return (
    <Box borderStyle="round" paddingX={1}>
      <Text weight="bold">M</Text>
    </Box>
  )
}

// One segment for each card, in the snapshot's order, coloured by level.
function strip(ui: Ui, snap: Snapshot) {
  const { Box, Text } = ui

  return (
    <Box>
      {snap.cards.map(card =>
        ui.Svg ? (
          <Box key={`seg-${card.id}`} flexGrow={1} height={1} marginRight={1} backgroundColor={LEVEL_COLOR[card.level] ?? 'inactive'} />
        ) : (
          <Text key={`seg-${card.id}`} color={LEVEL_COLOR[card.level]} dimColor={LEVEL_COLOR[card.level] === undefined} mono>
            {'███ '}
          </Text>
        ),
      )}
    </Box>
  )
}

function tabControl(ui: Ui, tab: Tab, onTab: (tab: Tab) => void, waiting: number | null) {
  const { Box, Text, Button } = ui

  return (
    <Box gap="sm" paddingX={1} backgroundColor="userMessageBackground">
      {TABS.map(item => (
        <Button
          key={`tab-${item.id}`}
          label={item.label}
          hotkey={item.hotkey}
          variant={item.id === tab ? 'primary' : 'secondary'}
          onPress={() => onTab(item.id)}
        >
          {item.id === tab ? <Text underline>{item.label}</Text> : item.label}
          {item.id === 'proposals' && waiting !== null && waiting > 0 && (
            <Text key="waiting" color="permission" weight="bold">{` ${waiting}`}</Text>
          )}
        </Button>
      ))}
    </Box>
  )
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
  const { Box, Text } = ui
  const waiting = opts.proposals?.queue ? opts.proposals.queue.waiting : null

  return (
    <Box flexDirection="column" gap="sm">
      <Box gap="sm" alignItems="center">
        {icon(ui)}
        <Box flexDirection="column" flexGrow={1}>
          <Text weight="bold">Mnemosyne</Text>
          {snap && <Text dimColor>{stamp(snap, nowMs)}</Text>}
          <Text dimColor>{`Refresh with ${REFRESH_HINT}`}</Text>
          {reportRow(ui, opts)}
        </Box>
        {snap && (
          <Text weight="bold" color={LEVEL_COLOR[snap.level]}>
            {`● ${badge(snap.level)}`}
          </Text>
        )}
      </Box>
      {snap ? (
        <Box flexDirection="column" gap="sm">
          {strip(ui, snap)}
          {tabControl(ui, tab, onTab, waiting)}
          {content(ui, snap, insights, tab, opts)}
        </Box>
      ) : (
        <Text>{`The snapshot is missing or unreadable. Run ${REFRESH_HINT} to write it.`}</Text>
      )}
    </Box>
  )
}
