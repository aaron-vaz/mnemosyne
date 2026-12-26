// The Health tab: a summary, the cards that need attention with a fix line and
// an Investigate button, and the healthy cards in a compact grid. The prompt the
// button sends is built here from fixed tables only (see investigateText).
import type { Card, Level, Snapshot } from '../data'
import { LEVEL_COLOR, badge, line, reasonText } from '../ui'
import type { Ui } from '../ui'

const DEFAULT_FIX = 'kb/mnemosyne status'

// Fixed titles by card id: the prompt never takes a title from health.json.
export const CARD_TITLES: Readonly<Record<string, string>> = {
  hooks: 'Hooks',
  recording: 'Recording',
  'kb-store': 'KB store',
  index: 'Index and search',
  'reviewer-run': 'Reviewer last run',
  'reviewer-token': 'Reviewer token',
  'reviewer-schedule': 'Reviewer schedule',
  backups: 'Backups',
}

// The reason codes kb/health/health.py can set, each with the command that fixes it.
// A code outside this table is never sent in a prompt and shows the default fix.
export const REASON_FIX: Readonly<Record<string, string>> = {
  'card-error': 'kb/mnemosyne status',
  'no-events': 'kb/mnemosyne status',
  'hooks-json-invalid': './install.sh',
  'hook-script-missing': './install.sh',
  'stable-link-missing': './install.sh',
  'selftest-failed': 'kb/mnemosyne selftest',
  'selftest-slow': 'kb/mnemosyne selftest',
  'push-failures': 'kb/mnemosyne status',
  'push-late': 'kb/mnemosyne status',
  'log-absent': 'kb/mnemosyne status',
  'log-dir-unwritable': 'kb/mnemosyne status',
  'log-mode-open': 'kb/mnemosyne status',
  'log-stale': 'kb/mnemosyne status',
  'audit-failed': 'kb/audit-kb.sh',
  'audit-unavailable': 'kb/audit-kb.sh',
  'audit-warnings': 'kb/audit-kb.sh',
  'index-absent': 'kb/search-kb.sh --rebuild-index',
  'index-unreadable': 'kb/search-kb.sh --rebuild-index',
  'semantic-not-installed': 'kb/setup-semantic.sh',
  'semantic-not-built': 'kb/search-kb.sh --refresh-semantic',
  'semantic-status-failed': 'kb/setup-semantic.sh',
  'private-absent': 'kb/mnemosyne status',
  'reviewer-status-unreadable': 'kb/kb-learn status',
  'no-token': 'kb/kb-learn status',
  'reviewer-never-run': 'kb/kb-learn status',
  'reviewer-failed': 'kb/kb-learn status',
  'reviewer-auth-failed': 'kb/kb-learn status',
  'reviewer-time-cap': 'kb/kb-learn status',
  'reviewer-spend-cap': 'kb/kb-learn status',
  'reviewer-busy': 'kb/kb-learn status',
  'reviewer-interrupted': 'kb/kb-learn status',
  'reviewer-result-unknown': 'kb/kb-learn status',
  'reviewer-failures': 'kb/kb-learn status',
  'reviewer-failures-repeated': 'kb/kb-learn status',
  'reviewer-failed-permanently': 'kb/kb-learn status',
  'reviewer-overdue': 'kb/kb-learn status',
  'reviewer-stale': 'kb/kb-learn status',
  'token-unknown': 'kb/kb-learn token status',
  'token-expiring': 'kb/kb-learn token status',
  'token-no-meta': 'kb/kb-learn token status',
  'token-expired': 'kb/kb-learn token status',
  'token-meta-unreadable': 'kb/kb-learn token status',
  'no-scheduler': 'kb/kb-learn schedule status',
  'schedule-unknown': 'kb/kb-learn schedule status',
  'schedule-not-loaded': 'kb/kb-learn schedule status',
  'state-dir-mismatch': 'kb/kb-learn schedule status',
  'backup-not-tracked': 'kb/mnemosyne status',
  'backup-uncommitted': 'git status',
  'backup-unpushed': 'git status',
  'sync-install-needed': 'up',
  'sync-diverged': 'kb/mnemosyne sync --dry-run',
  'sync-failing': 'kb/mnemosyne sync --force --json',
  'sync-never': 'kb/mnemosyne sync --force',
  'sync-stuck': 'kb/mnemosyne sync --dry-run',
  'in-progress': 'kb/mnemosyne sync --dry-run',
}

const CODE_SHAPE = /^[a-z0-9-]{1,40}$/

function knownCodes(card: Card): string[] {
  return card.reasons.filter(code => CODE_SHAPE.test(code) && Object.prototype.hasOwnProperty.call(REASON_FIX, code))
}

export function fixFor(card: Card): string {
  const code = knownCodes(card)[0]

  return code === undefined ? DEFAULT_FIX : (REASON_FIX[code] ?? DEFAULT_FIX)
}

function investigateLine(card: Card): string | null {
  if (card.level !== 'warn' && card.level !== 'bad') return null
  if (!Object.prototype.hasOwnProperty.call(CARD_TITLES, card.id)) return null
  const codes = knownCodes(card)
  const listed = codes.length > 0 ? codes.join(', ') : 'none'

  return `Investigate the Mnemosyne health ${card.level.toUpperCase()} on the ${CARD_TITLES[card.id]} card (reason codes: ${listed}). Run \`kb/mnemosyne status --json\`, read the 'Check Mnemosyne health' runbook section and the code that sets these reasons, find the cause, and report it with a proposed fix. Do not change files, settings or state until I approve the fix.`
}

// The only text sent to the model: the fixed template, a fixed title, the level
// and allowlisted codes. reason_text, figures and other file text never enter it.
export function investigateText(cards: readonly Card[]): string | null {
  const lines = cards.map(investigateLine).filter((text): text is string => text !== null)

  return lines.length === 0 ? null : lines.join('\n')
}

function count(snap: Snapshot, level: Level): number {
  return snap.cards.filter(card => card.level === level).length
}

function chip(ui: Ui, text: string, color: string | undefined, key: string) {
  const { Text } = ui

  return (
    <Text key={key} color={color} weight="bold">
      {text}
    </Text>
  )
}

function summary(ui: Ui, snap: Snapshot) {
  const { Box } = ui
  const bad = count(snap, 'bad')
  const warn = count(snap, 'warn')
  const ok = count(snap, 'ok')
  const off = count(snap, 'neutral')
  const flagged = bad + warn
  const title = flagged === 0 ? 'No card needs attention' : `${flagged} ${flagged === 1 ? 'card needs' : 'cards need'} attention`

  return (
    <Box key="summary" flexDirection="column" borderStyle="round" borderColor="promptBorder" paddingX={1}>
      {line(ui, title, { weight: 'bold' })}
      <Box gap="sm">
        {bad > 0 && chip(ui, `● ${bad} BAD`, 'error', 'count-bad')}
        {warn > 0 && chip(ui, `● ${warn} WARN`, 'warning', 'count-warn')}
        {chip(ui, `● ${ok} OK`, 'success', 'count-ok')}
        {off > 0 && chip(ui, `● ${off} OFF`, undefined, 'count-off')}
      </Box>
    </Box>
  )
}

function figureChips(ui: Ui, card: Card) {
  const { Box } = ui
  const keys = Object.keys(card.figures)
  if (keys.length === 0) return null

  return (
    <Box flexWrap="wrap" gap="sm">
      {keys.map(key => line(ui, `[${key} ${String(card.figures[key])}]`, { key: `fig-${key}`, dimColor: true }))}
    </Box>
  )
}

function attention(ui: Ui, snap: Snapshot, card: Card, onInvestigate: ((cards: readonly Card[]) => void) | undefined) {
  const { Box, Text, Button } = ui
  const color = LEVEL_COLOR[card.level]
  const canInvestigate = onInvestigate !== undefined && investigateLine(card) !== null

  return (
    <Box key={`card-${card.id}`} borderStyle="round" borderColor={color}>
      <Box flexDirection="column" paddingX={1} flexGrow={1}>
        <Box gap="sm">
          <Text weight="bold" color={color}>
            {`● ${badge(card.level)}`}
          </Text>
          <Text weight="bold">{card.title}</Text>
        </Box>
        {card.reasons.length > 0
          ? line(ui, card.reasons.map(code => `${reasonText(snap, code)}.`).join(' '))
          : line(ui, 'No findings.', { dimColor: true })}
        {figureChips(ui, card)}
        {line(ui, `Fix: ${fixFor(card)}`, { dimColor: true })}
        {canInvestigate && (
          <Box>
            <Button key={`investigate-${card.id}`} label="Investigate" onPress={() => onInvestigate([card])}>
              Investigate
            </Button>
          </Box>
        )}
      </Box>
    </Box>
  )
}

function firstFigure(card: Card): string {
  const key = Object.keys(card.figures)[0]

  return key === undefined ? '' : `${key} ${String(card.figures[key])}`
}

function healthy(ui: Ui, cards: readonly Card[]) {
  const { Box, Text } = ui

  return (
    <Box flexWrap="wrap">
      {cards.map(card => (
        <Box key={`ok-${card.id}`} width="50%" gap="sm">
          <Text color={LEVEL_COLOR[card.level]}>●</Text>
          <Text>{card.title}</Text>
          <Text dimColor>{card.level === 'neutral' ? 'not set up' : firstFigure(card)}</Text>
        </Box>
      ))}
    </Box>
  )
}

export function healthTab(ui: Ui, snap: Snapshot, onInvestigate?: (cards: readonly Card[]) => void) {
  const { Box } = ui
  if (snap.cards.length === 0) return line(ui, 'No cards in this snapshot.', { dimColor: true })
  const flagged = [...snap.cards.filter(card => card.level === 'bad'), ...snap.cards.filter(card => card.level === 'warn')]
  const rest = snap.cards.filter(card => card.level === 'ok' || card.level === 'neutral')

  return (
    <Box flexDirection="column" gap="sm">
      {summary(ui, snap)}
      {flagged.length > 0 && line(ui, 'NEEDS ATTENTION', { weight: 'bold', dimColor: true })}
      {flagged.map(card => attention(ui, snap, card, onInvestigate))}
      {rest.length > 0 && line(ui, 'HEALTHY', { weight: 'bold', dimColor: true })}
      {rest.length > 0 && healthy(ui, rest)}
    </Box>
  )
}
