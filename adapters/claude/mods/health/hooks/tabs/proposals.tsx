// The Proposals tab: the review queue in two groups, one item expanded in place, the approve and reject marks.
import { canMark, markFor } from '../data'
import type { Kind, Mark, Queue, QueueItem } from '../data'
import { heading, line, missing } from '../ui'
import type { ProposalsOptions, QueueFilter, Ui } from '../ui'

const FILTERS: readonly { id: QueueFilter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'session', label: 'From sessions' },
  { id: 'monitor', label: 'Upkeep' },
]

const GROUPS: readonly { source: 'session' | 'monitor'; label: string }[] = [
  { source: 'session', label: 'From sessions' },
  { source: 'monitor', label: 'Upkeep' },
]

const KIND_COLOR: Record<Kind, string | undefined> = {
  new: 'success',
  update: undefined,
  shorten: undefined,
  retag: undefined,
  rewrite: 'warning',
  merge: 'warning',
  prune: 'error',
  gap: undefined,
}

// Flags that add a word to the sub line. Leak flags and mark_stale have their own badge.
const NOTE_TEXT: Record<string, string> = {
  dup_suspect: 'duplicate?',
  entry_changed: 'entry changed',
  new_tag: 'new tag',
}

// Commands never come from the file: only the validated id is spliced in.
export function copyCommand(id: string, decision: 'accept' | 'reject' = 'accept'): string {
  return `~/.config/mnemosyne/home/kb/kb-learn review ${decision} -- ${id}`
}

function numbersText(item: QueueItem, max: number): string {
  return Object.keys(item.numbers)
    .slice(0, max)
    .map(key => `${key.replace(/_/g, ' ')} ${item.numbers[key]}`)
    .join(' · ')
}

function rowTitle(item: QueueItem): string {
  if (item.title) return item.title
  const target = item.targets[0]

  return target ? target.slug : item.id
}

function noteText(item: QueueItem): string {
  return item.flags
    .map(flag => NOTE_TEXT[flag] ?? '')
    .filter((text, index, all) => text !== '' && all.indexOf(text) === index)
    .join(', ')
}

function subLine(item: QueueItem): string {
  const verdict = item.verdict === null ? '' : `judge: ${item.verdict}`

  return [item.store, verdict, numbersText(item, 3), noteText(item)].filter(part => part !== '').join(' · ')
}

function markState(item: QueueItem, marks: readonly Mark[]): { mark: Mark | null; isStale: boolean } {
  const found = markFor(marks, item)

  return { mark: found.mark, isStale: found.isStale || item.flags.includes('mark_stale') }
}

function isLeak(item: QueueItem): boolean {
  return item.flags.includes('leak') || item.flags.includes('judge_leak')
}

// The state badge of a row. A mark outranks the flags, a stale mark outranks both.
export function stateBadge(
  item: QueueItem,
  queue: Queue,
  marks: readonly Mark[],
  isDone = true,
): { text: string; color: string | undefined } | null {
  const { mark, isStale } = markState(item, marks)
  if (isStale) return { text: 'stale', color: 'warning' }
  if (mark) {
    const word = mark.decision === 'accept' ? 'approved' : 'rejected'

    const phase = !isDone ? 'waiting for Done' : queue.marks_watcher ? 'applying' : 'next run'

    return { text: `${word} · ${phase}`, color: mark.decision === 'accept' ? 'success' : undefined }
  }
  if (isLeak(item)) return { text: 'leak?', color: 'error' }
  if (!canMark(item)) return { text: 'terminal', color: 'warning' }

  return null
}

const HUNK = /^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@/

// A header is decided by hunk length: the counts in `@@ -a,b +c,d @@` say how many lines are
// content, so a removed `----` or an added `+++ x` inside a hunk keeps its sign. An upkeep diff
// joins several file diffs, so `---`, `+++` and `rename ` headers can follow a hunk.
// A malformed `@@` line gives no length: every following `-`, `+`, space or backslash line is content, and any other line ends it.
function headerFlags(lines: readonly string[]): boolean[] {
  let old = 0
  let added = 0
  let isBlind = false

  return lines.map(text => {
    const sign = text.slice(0, 1)
    if ((isBlind || old > 0 || added > 0) && ['-', '+', ' ', '\\', ''].includes(sign)) {
      if (sign === '-') old -= 1
      else if (sign === '+') added -= 1
      else if (sign !== '\\') {
        old -= 1
        added -= 1
      }

      return false
    }
    old = 0
    added = 0
    isBlind = false
    if (text.startsWith('@@')) {
      const match = HUNK.exec(text)
      if (match) {
        old = Number(match[1] ?? 1)
        added = Number(match[2] ?? 1)
      } else {
        isBlind = true
      }

      return true
    }

    return text.startsWith('---') || text.startsWith('+++') || text.startsWith('rename ')
  })
}

function diffRow(ui: Ui, text: string, key: string, isHeader: boolean) {
  const { Box } = ui
  if (isHeader) {
    return (
      <Box key={key} backgroundColor="userMessageBackground" paddingX={1}>
        {line(ui, text, { weight: 'bold', mono: true })}
      </Box>
    )
  }
  const sign = text.startsWith('+') ? '+' : text.startsWith('-') ? '-' : ' '
  const color = sign === '+' ? 'success' : sign === '-' ? 'error' : undefined
  const body = sign === ' ' && !text.startsWith(' ') ? text : text.slice(1)

  return (
    <Box key={key} paddingX={1}>
      <Box width={2}>{line(ui, sign, { color, weight: 'bold', mono: true })}</Box>
      {line(ui, body, { color, dimColor: sign === ' ', mono: true })}
    </Box>
  )
}

function fieldRows(ui: Ui, item: QueueItem) {
  const { Box } = ui

  return item.change.fields.map((field, index) => (
    <Box key={`field-${index}`} flexDirection="column">
      <Box backgroundColor="userMessageBackground" paddingX={1}>
        {line(ui, field.name, { weight: 'bold', mono: true })}
      </Box>
      {field.before !== '' && field.before.split('\n').map((text, at) => diffRow(ui, `-${text}`, `b-${index}-${at}`, false))}
      {field.after.split('\n').map((text, at) => diffRow(ui, `+${text}`, `a-${index}-${at}`, false))}
    </Box>
  ))
}

function warningText(item: QueueItem, isStale: boolean): string {
  if (isStale) return 'The proposal changed after the mark: mark it again.'
  if (isLeak(item)) return 'Possible leak: review it in a terminal.'
  if (item.store === 'public') return 'Public store: accept it in a terminal.'

  return ''
}

function markedText(mark: Mark, isWatcher: boolean, isDone: boolean): string {
  const word = mark.decision === 'accept' ? 'approved' : 'rejected'
  if (!isDone) return `${word}: waiting for Done`

  return isWatcher ? `${word}: applying…` : `${word}, applies at the next run`
}

function badge(ui: Ui, text: string, color: string | undefined, key: string) {
  const { Text } = ui

  return (
    <Text key={key} weight="bold" color={color}>
      {`● ${text}`}
    </Text>
  )
}

function chips(ui: Ui, item: QueueItem) {
  const { Box } = ui
  const keys = Object.keys(item.numbers).slice(0, 16)
  if (keys.length === 0) return null

  return (
    <Box flexWrap="wrap" gap="sm">
      {keys.map(key => line(ui, `[${key.replace(/_/g, ' ')} ${item.numbers[key]}]`, { key: `chip-${key}`, dimColor: true }))}
    </Box>
  )
}

function actions(ui: Ui, item: QueueItem, queue: Queue, mark: Mark | null, opts: ProposalsOptions) {
  const { Box, Button } = ui
  const markable = canMark(item)
  const hint = !markable || mark ? '' : queue.marks_watcher ? 'Approve applies it within seconds.' : 'Approve applies it at the next run.'

  return (
    <Box gap="sm" alignItems="center">
      <Box flexGrow={1}>{hint !== '' && line(ui, hint, { dimColor: true })}</Box>
      <Button key="copy-accept" label="Copy accept" onPress={(press: { surface?: unknown }) => opts.onCopy(item, 'accept', press)}>
        Copy accept
      </Button>
      <Button key="copy-reject" label="Copy reject" onPress={(press: { surface?: unknown }) => opts.onCopy(item, 'reject', press)}>
        Copy reject
      </Button>
      {markable && !mark && (
        <Button key="reject" label="Reject" onPress={() => opts.onMark(item, 'reject')}>
          Reject
        </Button>
      )}
      {markable && !mark && (
        <Button key="approve" label="Approve" variant="primary" onPress={() => opts.onMark(item, 'accept')}>
          Approve
        </Button>
      )}
      {markable && mark && (
        <Button key="undo" label="Undo mark" onPress={() => opts.onMark(item, null)}>
          Undo mark
        </Button>
      )}
    </Box>
  )
}

function detail(ui: Ui, item: QueueItem, queue: Queue, opts: ProposalsOptions) {
  const { Box } = ui
  const { mark, isStale } = markState(item, opts.marks)
  const warning = warningText(item, isStale)
  const headers = headerFlags(item.change.diff)

  return (
    <Box flexDirection="column" gap="sm" paddingX={1}>
      {item.reason_text !== '' && line(ui, item.reason_text)}
      {chips(ui, item)}
      {item.change.diff.length > 0 && (
        <Box flexDirection="column" borderStyle="round" borderColor="promptBorder">
          {item.change.diff.map((text, index) => diffRow(ui, text, `diff-${index}`, headers[index] === true))}
        </Box>
      )}
      {item.change.diff_truncated && line(ui, 'The diff is cut. Review the whole change in a terminal.', { dimColor: true })}
      {item.change.diff.length === 0 && item.change.fields.length > 0 && (
        <Box flexDirection="column" borderStyle="round" borderColor="promptBorder">
          {fieldRows(ui, item)}
        </Box>
      )}
      {item.evidence.length > 0 && (
        <Box flexDirection="column">
          {item.evidence.map((quote, index) => line(ui, `turn ${quote.turn}: "${quote.quote}"`, { key: `quote-${index}`, dimColor: true }))}
        </Box>
      )}
      {item.note !== '' && line(ui, item.note, { dimColor: true })}
      {warning !== '' && line(ui, warning, { color: 'warning' })}
      {mark && line(ui, markedText(mark, queue.marks_watcher, (opts.doneAt ?? '') !== ''), { weight: 'bold' })}
      {actions(ui, item, queue, mark, opts)}
      {opts.error !== '' && line(ui, opts.error, { color: 'error' })}
    </Box>
  )
}

function rowButton(ui: Ui, item: QueueItem, queue: Queue, opts: ProposalsOptions, isSelected: boolean) {
  const { Box, Text, Button } = ui
  const state = stateBadge(item, queue, opts.marks, (opts.doneAt ?? '') !== '')
  const sub = isSelected ? `${item.id} · ${subLine(item)}` : subLine(item)

  return (
    <Box key={`line-${item.id}`} gap="sm" alignItems="center">
      <Button
        key={`row-${item.id}`}
        label="Open"
        variant={isSelected ? 'primary' : 'secondary'}
        onPress={() => opts.onSelect(item.id)}
      >
        Open
      </Button>
      <Box width={9}>
        <Text weight="bold" color={KIND_COLOR[item.kind]}>
          {item.kind}
        </Text>
      </Box>
      <Box flexDirection="column" flexGrow={1}>
        <Text weight="bold">{rowTitle(item)}</Text>
        <Text dimColor>{sub}</Text>
      </Box>
      {state && badge(ui, state.text, state.color, `state-${item.id}`)}
    </Box>
  )
}

function group(ui: Ui, label: string, items: readonly QueueItem[], queue: Queue, opts: ProposalsOptions, selectedId: string | undefined) {
  const { Box } = ui

  return (
    <Box key={`group-${label}`} flexDirection="column" gap="sm">
      <Box gap="sm">
        {line(ui, label, { weight: 'bold', dimColor: true })}
        {line(ui, String(items.length), { dimColor: true })}
      </Box>
      {items.map(item =>
        item.id === selectedId ? (
          <Box key={`open-${item.id}`} flexDirection="column" gap="sm" borderStyle="round" borderColor="permission">
            {rowButton(ui, item, queue, opts, true)}
            {detail(ui, item, queue, opts)}
          </Box>
        ) : (
          rowButton(ui, item, queue, opts, false)
        ),
      )}
    </Box>
  )
}

function coverageLine(queue: Queue): string {
  if (queue.coverage_days === null) return ''
  const date = queue.upkeep_ready_on ? ` (about ${queue.upkeep_ready_on})` : ''
  if (queue.upkeep_ready_on === null) return `The events log covers ${queue.coverage_days} days.`

  return `Usage upkeep (retag, rewrite, merge, gap) starts when the events log covers 30 days${date}. It covers ${queue.coverage_days} now.`
}

function segmented(ui: Ui, queue: Queue, opts: ProposalsOptions) {
  const { Box, Text, Button } = ui
  const counts: Record<QueueFilter, number> = {
    all: queue.items.length,
    session: queue.items.filter(item => item.source === 'session').length,
    monitor: queue.items.filter(item => item.source === 'monitor').length,
  }

  return (
    <Box gap="sm" paddingX={1} backgroundColor="userMessageBackground">
      {FILTERS.map(item => (
        <Button
          key={`filter-${item.id}`}
          label={item.label}
          variant={item.id === opts.filter ? 'primary' : 'secondary'}
          onPress={() => opts.onFilter(item.id)}
        >
          {item.label}
          <Text dimColor>{` ${counts[item.id]}`}</Text>
        </Button>
      ))}
    </Box>
  )
}

export function proposalsTab(ui: Ui, opts: ProposalsOptions | undefined) {
  const { Box, Button } = ui
  const queue = opts?.queue ?? null
  if (!opts || !queue) {
    return (
      <Box flexDirection="column" gap="sm">
        {heading(ui, 'Proposals')}
        {missing(ui, 'Proposals')}
      </Box>
    )
  }
  const fromSessions = queue.items.filter(item => item.source === 'session').length
  const upkeep = queue.items.length - fromSessions
  const unreadable = queue.invalid > 0 ? ` · ${queue.invalid} unreadable` : ""
  const shown = queue.items.filter(item => opts.filter === 'all' || item.source === opts.filter)
  const selected = shown.find(item => item.id === opts.selected) ?? shown[0]
  const coverage = coverageLine(queue)

  return (
    <Box flexDirection="column" gap="sm">
      {heading(
        ui,
        `${queue.waiting} waiting · ${fromSessions} from sessions · ${upkeep} upkeep · ${queue.filtered} dropped by the judge${unreadable}`,
      )}
      {opts.onDone && opts.marks.length > 0 && (
        <Box gap="sm" alignItems="center">
          <Button key="done" label="Done reviewing" variant="primary" onPress={() => opts.onDone?.()}>
            Done reviewing
          </Button>
          {line(ui, 'Marks apply after Done.', { dimColor: true })}
        </Box>
      )}
      {queue.truncated && line(ui, 'The list was cut to fit its size cap.', { dimColor: true })}
      {segmented(ui, queue, opts)}
      {shown.length === 0 && line(ui, 'Nothing waiting here.', { dimColor: true })}
      {GROUPS.map(one => ({ ...one, items: shown.filter(item => item.source === one.source) }))
        .filter(one => one.items.length > 0)
        .map(one => group(ui, one.label, one.items, queue, opts, selected?.id))}
      {coverage !== '' && line(ui, coverage, { dimColor: true })}
    </Box>
  )
}
