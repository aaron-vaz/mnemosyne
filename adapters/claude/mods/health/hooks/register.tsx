import { update } from 'claude-code'
import type { Register } from 'claude-code'

import {
  HEALTH_MAX_BYTES,
  INSIGHTS_MAX_BYTES,
  MARKS_MAX_BYTES,
  MAX_MARKS,
  QUEUE_MAX_BYTES,
  buildMarks,
  canMark,
  changed,
  isId,
  marksPath,
  monitorDir,
  reportPath,
  parseInsights,
  parseMarksFile,
  parseQueue,
  parseSnapshot,
  stampOf,
  withMark,
} from './data'
import type { Card, Decision, FileStamp, Insights, Mark, MarksFile, Queue, QueueItem, Snapshot } from './data'
import { aboveRow, copyCommand, investigateText, pane } from './view'
import type { QueueFilter, Tab } from './view'

const PANE = 'mnemosyne-health'
const REFRESH_MS = 60_000

const snapshotRef = { plugin: 'mnemosyne-health', key: 'snapshot' } as const
const insightsRef = { plugin: 'mnemosyne-health', key: 'insights' } as const
const tabRef = { plugin: 'mnemosyne-health', key: 'tab' } as const
const showNeverRef = { plugin: 'mnemosyne-health', key: 'showNever' } as const
const queueRef = { plugin: 'mnemosyne-health', key: 'queue' } as const
const queueSelRef = { plugin: 'mnemosyne-health', key: 'queueSel' } as const
const queueFilterRef = { plugin: 'mnemosyne-health', key: 'queueFilter' } as const
const marksRef = { plugin: 'mnemosyne-health', key: 'marks' } as const
const doneAtRef = { plugin: 'mnemosyne-health', key: 'doneAt' } as const
const reportPathRef = { plugin: 'mnemosyne-health', key: 'reportPath' } as const
const markErrorRef = { plugin: 'mnemosyne-health', key: 'markError' } as const

type Stamps = { health: FileStamp | null; insights: FileStamp | null; queue: FileStamp | null; marks: FileStamp | null; report: string | null }
type Loaded<T> = { stamp: FileStamp | null; value: T | null; isStale: boolean }

// A file that is missing, too large, unreadable or invalid is treated as absent.
async function load<T>(
  $: any,
  path: string,
  max: number,
  parse: (text: string) => T | null,
  prev: FileStamp | null,
  isForced: boolean,
): Promise<Loaded<T>> {
  try {
    const stat = await $.fs.stat(path)
    const stamp: FileStamp = { size: stat.size, mtimeMs: stat.mtimeMs }
    if (!isForced && !changed(prev, stamp)) return { stamp, value: null, isStale: false }
    if (stat.kind !== 'file' || stat.size > max) return { stamp, value: null, isStale: true }

    // The read is capped so a file that grew after the stat is not read whole.
    const text: string = await $.fs.read(path, { length: max + 1 })
    if (new TextEncoder().encode(text).length > max) return { stamp, value: null, isStale: true }

    return { stamp, value: parse(text), isStale: true }
  } catch {
    return { stamp: null, value: null, isStale: isForced || prev !== null }
  }
}

async function directory($: any): Promise<string | null> {
  return monitorDir({
    HOME: await $.env.get('HOME'),
    XDG_STATE_HOME: await $.env.get('XDG_STATE_HOME'),
    KB_EVENTS_LOG: await $.env.get('KB_EVENTS_LOG'),
  })
}

async function refresh($: any, stamps: Stamps, isForced: boolean): Promise<void> {
  try {
    const dir = await directory($)
    if (!dir) return

    const health = await load($, `${dir}/health.json`, HEALTH_MAX_BYTES, parseSnapshot, stamps.health, isForced)
    const insights = await load($, `${dir}/insights.json`, INSIGHTS_MAX_BYTES, parseInsights, stamps.insights, isForced)
    const queue = await load($, `${dir}/review-queue.json`, QUEUE_MAX_BYTES, parseQueue, stamps.queue, isForced)
    const marks = await load($, marksPath(dir), MARKS_MAX_BYTES, parseMarksFile, stamps.marks, isForced)
    stamps.health = health.stamp
    stamps.insights = insights.stamp
    stamps.queue = queue.stamp
    stamps.marks = marks.stamp
    if (health.isStale) await $.state.set(snapshotRef, health.value)
    if (insights.isStale) await $.state.set(insightsRef, insights.value)
    if (queue.isStale) await $.state.set(queueRef, queue.value)
    if (marks.isStale) {
      await $.state.set(marksRef, marks.value?.marks ?? null)
      await $.state.set(doneAtRef, marks.value?.doneAt ?? '')
    }
    // report.html is only offered when a stat of it succeeds.
    const report = await $.fs.stat(reportPath(dir)).then(
      (stat: any) => (stat.kind === 'file' ? reportPath(dir) : ''),
      () => '',
    )
    if (report !== stamps.report) {
      stamps.report = report
      await $.state.set(reportPathRef, report)
    }
  } catch {
    // a refresh never breaks the session
  }
}

// The prompt text comes only from investigateText: fixed template, fixed titles, allowlisted codes.
function investigate($: any, cards: readonly Card[]): void {
  const text = investigateText(cards)
  if (text === null) return
  void $.prompt.submit({ text, consent: 'Pressed Investigate' }).catch(() => undefined)
}

const UNREADABLE = 'marks file unreadable: run kb-learn review apply-marks'

// The marks file is the only path the mod writes. A version miss re-reads and retries once.
// edit gets the validated current file (empty when absent) and returns the file to write,
// a message to show, or null to write nothing.
async function editMarks(
  $: any,
  stamps: Stamps,
  edit: (current: MarksFile, hasFile: boolean) => MarksFile | string | null,
): Promise<string> {
  const dir = await directory($)
  if (!dir) return 'Could not find the monitor folder.'

  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const stat = await $.fs.stat(marksPath(dir)).catch(() => null)
      if (stat && (stat.kind !== 'file' || typeof stat.version !== 'number')) return 'Could not save the mark: the marks file is not writable.'
      let current: MarksFile = { marks: [], doneAt: null }
      if (stat) {
        if (stat.size > MARKS_MAX_BYTES) return UNREADABLE
        const text: string = await $.fs.read(marksPath(dir), { length: MARKS_MAX_BYTES + 1 })
        if (new TextEncoder().encode(text).length > MARKS_MAX_BYTES) return UNREADABLE
        const parsed = parseMarksFile(text)
        if (parsed === null) return UNREADABLE
        current = parsed
      }
      const next = edit(current, stat !== null)
      if (next === null) return ''
      if (typeof next === 'string') return next
      const body = buildMarks(next.marks, next.doneAt)
      const result = await $.fs.write(marksPath(dir), body, { ifVersion: stat ? stat.version : 0 })
      if (!result.isSet) continue
      stamps.marks = null
      const written = parseMarksFile(body)
      await $.state.set(marksRef, written?.marks ?? [])
      await $.state.set(doneAtRef, written?.doneAt ?? '')

      return ''
    } catch {
      return 'Could not save the mark.'
    }
  }

  return 'Could not save the mark: the marks file changed twice. Try again.'
}

// A mark or an Undo keeps an existing done_at.
async function writeMark($: any, stamps: Stamps, item: QueueItem, decision: Decision | null): Promise<string> {
  if (!isId(item.id)) return 'Could not find the monitor folder.'
  if (decision !== null && !canMark(item)) return 'This item cannot be marked here.'
  const now = stampOf(await $.clock.now())
  const mark: Mark | null = decision === null ? null : { id: item.id, decision, hash: item.hash, marked_at: now }

  return editMarks($, stamps, (current, hasFile) => {
    if (mark !== null && current.marks.length >= MAX_MARKS && !current.marks.some(other => other.id === item.id)) {
      return `Could not save the mark: ${MAX_MARKS} marks already. Run kb-learn review apply-marks.`
    }
    if (mark === null && !hasFile) return null

    return { marks: withMark(current.marks, item.id, mark), doneAt: current.doneAt }
  })
}

// Done reviewing: stamps done_at on the marks as they are now. Nothing is written without a mark.
async function writeDone($: any, stamps: Stamps): Promise<string> {
  const now = stampOf(await $.clock.now())

  return editMarks($, stamps, current => (current.marks.length === 0 ? null : { marks: current.marks, doneAt: now }))
}

export const register: Register = on => {
  let isTicking = false
  const stamps: Stamps = { health: null, insights: null, queue: null, marks: null, report: null }

  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'mnemosyne', description: 'Open the mnemosyne health pane' }).catch(() => undefined)
    if (!isTicking) {
      isTicking = true
      $.clock.every(REFRESH_MS, () => refresh($, stamps, false))
    }
    await refresh($, stamps, true)

    return next(e)
  })

  on('command.run', { command: 'mnemosyne' }, async $ => {
    if (!isTicking) {
      isTicking = true
      $.clock.every(REFRESH_MS, () => refresh($, stamps, false))
    }
    await refresh($, stamps, true)
    await $.ui.open({ id: PANE, title: 'Mnemosyne' })

    return { text: 'Mnemosyne pane opened.', isTextDisplayOnly: true }
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.props.hasSurvey) return next(e)

    try {
      const { value } = await $.state.get(snapshotRef)
      const ui = $.ui.resolve(e)
      const row = aboveRow(ui, (value ?? null) as Snapshot | null, e.props.bodyColumns, () => {
        void $.ui.open({ id: PANE, title: 'Mnemosyne' })
      }, cards => investigate($, cards))

      return row ?? next(e)
    } catch {
      return next(e)
    }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const ui = $.ui.resolve(e)
    const snapshot = ((await $.state.get(snapshotRef)).value ?? null) as Snapshot | null
    const insights = ((await $.state.get(insightsRef)).value ?? null) as Insights | null
    const tab: Tab = (await $.state.get(tabRef)).value ?? 'health'
    const showNever = (await $.state.get(showNeverRef)).value ?? false
    const queue = ((await $.state.get(queueRef)).value ?? null) as Queue | null
    const marks = ((await $.state.get(marksRef)).value ?? []) as Mark[]
    const doneAt: string = (await $.state.get(doneAtRef)).value ?? ''
    const reportFile: string = (await $.state.get(reportPathRef)).value ?? ''
    const selected: string | null = (await $.state.get(queueSelRef)).value ?? null
    const filter: QueueFilter = (await $.state.get(queueFilterRef)).value ?? 'all'
    const error: string = (await $.state.get(markErrorRef)).value ?? ''
    const nowMs = await $.clock.now()

    return pane(ui, snapshot, insights, tab, next => void update($, tabRef, () => next), nowMs, {
      showNever,
      onToggleNever: () => void update($, showNeverRef, shown => !shown),
      onInvestigate: cards => investigate($, cards),
      reportPath: reportFile,
      onCopyReport: press => {
        if (reportFile === '') return
        void $.ui.copy({ text: reportFile, surface: press?.surface })
      },
      proposals: {
        queue,
        marks,
        selected,
        filter,
        error,
        doneAt,
        onDone: () => void writeDone($, stamps).then(message => $.state.set(markErrorRef, message)),
        onSelect: id => {
          void $.state.set(markErrorRef, '')
          void update($, queueSelRef, () => id)
        },
        onFilter: next => {
          void $.state.set(markErrorRef, '')
          void update($, queueFilterRef, () => next)
        },
        onMark: (item, decision) =>
          void writeMark($, stamps, item, decision).then(message => $.state.set(markErrorRef, message)),
        onCopy: (item, decision, press) => {
          if (!isId(item.id)) return
          void $.ui.copy({ text: copyCommand(item.id, decision), surface: press?.surface })
        },
      },
    })
  })
}
