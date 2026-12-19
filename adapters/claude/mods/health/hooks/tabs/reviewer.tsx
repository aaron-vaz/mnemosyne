// The Reviewer tab: three tiles, a timeline of the last runs and a striped table.
import type { ReviewerRun, Snapshot } from '../data'
import { LEVEL_COLOR, age, cut, line, missing, NOT_YET } from '../ui'
import type { Ui } from '../ui'

const TIMELINE_RUNS = 20
const TOKEN_LIFE_DAYS = 365
const STAMP = /^[0-9]{4}-([0-9]{2}-[0-9]{2})T([0-9]{2}:[0-9]{2})/

const FAILED_RESULTS = ['failed', 'auth-failed', 'interrupted']
const CAPPED_RESULTS = ['time-cap', 'spend-cap', 'busy']

// A run that finished but lost sessions reads as a warning, not as ok.
export function runColor(run: ReviewerRun): string | undefined {
  if (FAILED_RESULTS.includes(run.status)) return 'error'
  if (CAPPED_RESULTS.includes(run.status)) return 'warning'
  if (run.status === 'ok') return run.failed > 0 ? 'warning' : 'success'

  return undefined
}

export function runResult(run: ReviewerRun): string {
  if (run.status === 'ok' && run.failed > 0) return `${run.failed} ${run.failed === 1 ? 'session' : 'sessions'} failed`

  return run.status
}

export function startedText(started: string): string {
  const found = STAMP.exec(started)

  return found ? `${found[1]} ${found[2]}` : cut(started, 16)
}

export function durationText(seconds: number | null): string {
  if (seconds === null) return 'n/a'
  if (seconds < 90) return `${seconds} s`
  if (seconds < 5400) return `${Math.round(seconds / 60)} m`

  return `${Math.floor(seconds / 3600)} h ${Math.round((seconds % 3600) / 60)} m`
}

// Whole percent of the token's life that is left, kept inside 0 to 100.
export function gaugePercent(daysLeft: number | null): number {
  if (daysLeft === null || !Number.isFinite(daysLeft)) return 0

  return Math.min(100, Math.max(0, Math.round((daysLeft / TOKEN_LIFE_DAYS) * 100)))
}

function tokenDays(snap: Snapshot): { days: number | null; color: string | undefined } {
  const found = snap.cards.find(item => item.id === 'reviewer-token')
  const days = found?.figures.days_left

  return { days: typeof days === 'number' ? days : null, color: found ? LEVEL_COLOR[found.level] : undefined }
}

function snapshotAge(snap: Snapshot, run: ReviewerRun): string {
  const now = snap.generated ? Date.parse(snap.generated) : Number.NaN
  const then = Date.parse(run.started)
  if (Number.isNaN(now) || Number.isNaN(then)) return ''

  return age(Math.max(0, (now - then) / 1000))
}

function tile(ui: Ui, key: string, color: string | undefined, big: string, label: string, extra?: unknown) {
  const { Box } = ui

  return (
    <Box key={key} flexDirection="column" flexGrow={1} width="33%" borderStyle="round" borderColor={color ?? 'promptBorder'} paddingX={1}>
      {line(ui, big, { weight: 'bold', color })}
      {line(ui, label, { dimColor: true })}
      {extra}
    </Box>
  )
}

function gauge(ui: Ui, percentLeft: number, color: string | undefined) {
  const { Box } = ui

  return (
    <Box key="gauge" backgroundColor="inactive" height={1}>
      <Box width={`${percentLeft}%`} height={1} backgroundColor={color ?? 'success'} />
    </Box>
  )
}

function tiles(ui: Ui, snap: Snapshot, runs: readonly ReviewerRun[], waiting: number | null | undefined) {
  const { Box } = ui
  const last = runs[0]
  const token = tokenDays(snap)
  const lastAge = last ? snapshotAge(snap, last) : ''
  const proposed = runs.reduce((sum, run) => sum + run.proposals, 0)

  return (
    <Box gap="sm">
      {tile(
        ui,
        'tile-run',
        last ? runColor(last) : undefined,
        last ? runResult(last) : 'no runs',
        lastAge === '' ? 'last run' : `last run · ${lastAge}`,
      )}
      {tile(
        ui,
        'tile-token',
        token.color,
        token.days === null ? 'n/a' : `${token.days} d`,
        'token left',
        token.days === null ? undefined : gauge(ui, gaugePercent(token.days), token.color),
      )}
      {typeof waiting === 'number'
        ? tile(ui, 'tile-waiting', undefined, String(waiting), 'proposals waiting')
        : tile(ui, 'tile-waiting', undefined, String(proposed), `proposed in the last ${runs.length} ${runs.length === 1 ? 'run' : 'runs'}`)}
    </Box>
  )
}

function timeline(ui: Ui, runs: readonly ReviewerRun[]) {
  const { Box } = ui
  const shown = runs.slice(0, TIMELINE_RUNS).reverse()

  return (
    <Box flexDirection="column" borderStyle="round" borderColor="promptBorder" paddingX={1}>
      <Box>
        {line(ui, `Last ${shown.length} ${shown.length === 1 ? 'run' : 'runs'}`, { weight: 'bold' })}
        <Box flexGrow={1} />
        {line(ui, 'oldest → newest', { dimColor: true })}
      </Box>
      <Box>
        {shown.map((run, index) => (
          <Box key={`block-${index}`} flexGrow={1} height={1} marginRight={1} backgroundColor={runColor(run) ?? 'inactive'} />
        ))}
      </Box>
    </Box>
  )
}

const COLUMNS = ['26%', '14%', '14%', '14%', '32%'] as const

function row(ui: Ui, key: string, cells: readonly unknown[], background: string | undefined) {
  const { Box } = ui

  return (
    <Box key={key} backgroundColor={background} paddingX={1}>
      {cells.map((cell, index) => (
        <Box key={`${key}-${index}`} width={COLUMNS[index]}>
          {cell}
        </Box>
      ))}
    </Box>
  )
}

function table(ui: Ui, runs: readonly ReviewerRun[]) {
  const { Box } = ui
  const head = ['Started', 'Time', 'Sessions', 'Proposals', 'Result'].map(text => line(ui, text, { weight: 'bold', dimColor: true }))

  return (
    <Box flexDirection="column">
      {row(ui, 'head', head, undefined)}
      {runs.map((run, index) =>
        row(
          ui,
          `run-${index}`,
          [
            line(ui, startedText(run.started)),
            line(ui, durationText(run.duration_s)),
            line(ui, String(run.sessions)),
            line(ui, String(run.proposals)),
            line(ui, `● ${runResult(run)}`, { color: runColor(run), weight: 'bold' }),
          ],
          index % 2 === 1 ? 'userMessageBackground' : undefined,
        ),
      )}
    </Box>
  )
}

export function reviewerTab(ui: Ui, snap: Snapshot, waiting?: number | null) {
  const { Box } = ui
  const runs = snap.reviewer_runs

  return (
    <Box flexDirection="column" gap="sm">
      {runs === undefined ? (
        missing(ui, 'Reviewer runs')
      ) : runs.length === 0 ? (
        line(ui, 'No reviewer runs recorded.', { dimColor: true })
      ) : (
        <Box flexDirection="column" gap="sm">
          {tiles(ui, snap, runs, waiting)}
          {timeline(ui, runs)}
          {table(ui, runs)}
        </Box>
      )}
      {line(ui, `Sessions that failed repeatedly: ${snap.reviewer_repeat_failures ?? NOT_YET}`, { dimColor: true })}
    </Box>
  )
}
