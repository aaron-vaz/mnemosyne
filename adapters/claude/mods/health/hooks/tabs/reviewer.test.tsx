import { expect, test } from 'claude-code/testing'

import { parseSnapshot } from '../data'
import type { Snapshot } from '../data'
import type { Ui } from '../ui'
import { durationText, gaugePercent, reviewerTab, runColor, runResult, startedText } from './reviewer'

const PANE = { plugin: 'mnemosyne-health', surface: 'terminal', component: 'Pane', requestId: 'reviewer-test', props: { title: 'Mnemosyne', isFocused: true, bodyColumns: 100, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} } } as const

type Node = { text: string; props: Record<string, unknown> }
type Found = { findAll: (q: object) => Promise<Node[]>; unmount: () => Promise<void> }

const run = (started: string, status: string, extra: object = {}) => ({ started, duration_s: 12, sessions: 2, proposals: 1, failed: 0, status, ...extra })

const snapOf = (extra: object = {}, daysLeft: number | null = 27): Snapshot => {
  const parsed = parseSnapshot(
    JSON.stringify({
      version: 1,
      generated: '2026-01-02T03:04:05Z',
      level: 'ok',
      cards: [{ id: 'reviewer-token', title: 'Reviewer token', level: 'ok', reasons: [], figures: daysLeft === null ? {} : { days_left: daysLeft } }],
      reason_text: {},
      reviewer_repeat_failures: 1,
      ...extra,
    }),
  )
  if (!parsed) throw new Error('fixture')

  return parsed
}

const forSurface = (ui: Ui, surface: string): Ui => (surface === 'terminal' ? { Box: ui.Box, Text: ui.Text, Button: ui.Button } : ui)

async function draw($: never, on: never, snap: Snapshot, waiting?: number | null, surface: string = 'desktop') {
  ;(on as (event: string, fn: never) => void)('ui.render', (($: { ui: { resolve: (e: never) => unknown } }, e: unknown) => reviewerTab(forSurface($.ui.resolve(e as never) as Ui, surface), snap, waiting)) as never)
  const mounted = (await ($ as { ui: { mount: (e: unknown) => Promise<Found> } }).ui.mount({ ...PANE, surface })) as Found
  const nodes = await mounted.findAll({ type: 'Text' })

  return { mounted, nodes, text: nodes.map(item => item.text).join('\n') }
}

test('the gauge keeps the share of token life inside 0 to 100', async () => {
  // Given
  // pure function, no setup

  // When
  const shares = [gaugePercent(27), gaugePercent(0), gaugePercent(-5), gaugePercent(9999), gaugePercent(null), gaugePercent(Number.NaN)]

  // Then
  expect(shares).toEqual([90, 0, 0, 100, 0, 0])
})

test('result colour, text and times follow the run', async () => {
  // Given
  const base = { started: '2026-01-01T09:30:00Z', duration_s: 4, sessions: 0, proposals: 0, failed: 0, status: 'ok' }

  // When
  const colors = [runColor(base), runColor({ ...base, failed: 2 }), runColor({ ...base, status: 'failed' }), runColor({ ...base, status: 'time-cap' }), runColor({ ...base, status: 'running' })]

  // Then
  expect(colors).toEqual(['success', 'warning', 'error', 'warning', undefined])
  expect(runResult({ ...base, failed: 1 })).toBe('1 session failed')
  expect(runResult({ ...base, failed: 2 })).toBe('2 sessions failed')
  expect(runResult({ ...base, status: 'auth-failed' })).toBe('auth-failed')
  expect(startedText(base.started)).toBe('01-01 09:30')
  expect([durationText(null), durationText(52), durationText(600), durationText(4500 + 1800)]).toEqual(['n/a', '52 s', '10 m', '1 h 45 m'])
})

test('the tiles show the last run with its age, the token gauge and the proposals waiting', async ($, on) => {
  // Given
  const snap = snapOf({ reviewer_runs: [run('2026-01-02T02:59:05Z', 'ok'), run('2026-01-01T00:00:00Z', 'failed')] })

  // When
  const { mounted, text } = await draw($ as never, on as never, snap, 21, 'desktop')
  const boxes = await mounted.findAll({ type: 'Box' })

  // Then
  expect(text).toContain('last run · 5 min ago')
  expect(text).toContain('27 d')
  expect(text).toContain('token left')
  expect(text).toContain('21')
  expect(text).toContain('proposals waiting')
  expect(boxes.some(box => box.props.width === '90%')).toBe(true)
  await mounted.unmount()
})

test('without a queue the third tile counts what the last runs proposed, and a missing token says n/a', async ($, on) => {
  // Given
  const snap = snapOf({ reviewer_runs: [run('2026-01-02T02:59:05Z', 'ok', { proposals: 2 }), run('2026-01-01T00:00:00Z', 'ok', { proposals: 3 })] }, null)

  // When
  const { mounted, text } = await draw($ as never, on as never, snap)
  const boxes = await mounted.findAll({ type: 'Box' })

  // Then
  expect(text).toContain('proposed in the last 2 runs')
  expect(text).toContain('n/a')
  expect(boxes.some(box => typeof box.props.width === 'string' && /^\d+%$/.test(box.props.width) && !['33%', '26%', '14%', '32%'].includes(box.props.width))).toBe(false)
  await mounted.unmount()
})

test('the timeline has one block for each of the last 20 runs, oldest first, coloured by result', async ($, on) => {
  // Given
  const runs = Array.from({ length: 24 }, (_, index) => run(`2026-01-01T${String(index).padStart(2, '0')}:00:00Z`, index === 0 ? 'failed' : index === 1 ? 'time-cap' : 'ok'))
  const snap = snapOf({ reviewer_runs: runs })

  // When
  const { mounted, text } = await draw($ as never, on as never, snap, 0, 'desktop')
  const blocks = (await mounted.findAll({ type: 'Box' })).filter(box => box.props.height === 1 && box.props.marginRight === 1)

  // Then
  expect(text).toContain('Last 20 runs')
  expect(blocks.map(box => box.props.backgroundColor)).toEqual([...Array(18).fill('success'), 'warning', 'error'])
  await mounted.unmount()
})

test('on the terminal the timeline and the token gauge draw block characters, not background boxes', async ($, on) => {
  // Given
  const runs = [run('2026-01-02T01:00:00Z', 'ok'), run('2026-01-01T00:00:00Z', 'failed')]
  const snap = snapOf({ reviewer_runs: runs })

  // When
  const { mounted, nodes } = await draw($ as never, on as never, snap, 0, 'terminal')
  const boxes = await mounted.findAll({ type: 'Box' })

  // Then
  expect(nodes.filter(item => item.text === '██ ').map(item => item.props.color)).toEqual(['error', 'success'])
  expect(nodes.filter(item => /^[█░]{20}$/.test(item.text)).map(item => item.text)).toEqual(['█'.repeat(18) + '░'.repeat(2)])
  expect(boxes.filter(box => box.props.height === 1)).toEqual([])
  await mounted.unmount()
})

test('the table is striped and each row ends in a coloured result', async ($, on) => {
  // Given
  const snap = snapOf({ reviewer_runs: [run('2026-01-02T01:00:00Z', 'ok', { failed: 1 }), run('2026-01-01T00:00:00Z', 'ok'), run('2025-12-31T00:00:00Z', 'auth-failed')] })

  // When
  const { mounted, nodes, text } = await draw($ as never, on as never, snap, 0)
  const rows = (await mounted.findAll({ type: 'Box' })).filter(box => box.props.paddingX === 1 && typeof box.props.key === 'string' && String(box.props.key).startsWith('run-'))
  const results = nodes.filter(item => String(item.text).startsWith('● '))

  // Then
  expect(text).toContain('01-02 01:00')
  expect(rows.map(box => box.props.backgroundColor)).toEqual([undefined, 'userMessageBackground', undefined])
  expect(results.map(item => [item.text, item.props.color])).toEqual([
    ['● 1 session failed', 'warning'],
    ['● ok', 'success'],
    ['● auth-failed', 'error'],
  ])
  expect(text).toContain('Sessions that failed repeatedly: 1')
  await mounted.unmount()
})

test('no runs says so', async ($, on) => {
  // Given
  const empty = snapOf({ reviewer_runs: [] })

  // When
  const { mounted, text } = await draw($ as never, on as never, empty)

  // Then
  expect(text).toContain('No reviewer runs recorded.')
  await mounted.unmount()
})

test('an old snapshot without runs says not available yet', async ($, on) => {
  // Given
  const old = snapOf()

  // When
  const { mounted, text } = await draw($ as never, on as never, old)

  // Then
  expect(text).toContain('Reviewer runs: not available yet')
  await mounted.unmount()
})

test('a single run reads in the singular', async ($, on) => {
  // Given
  const one = snapOf({ reviewer_runs: [run('2026-01-02T02:59:05Z', 'ok')] })

  // When
  const { mounted, text } = await draw($ as never, on as never, one)

  // Then
  expect(text).toContain('Last 1 run')
  expect(text).not.toContain('Last 1 runs')
  expect(text).toContain('proposed in the last 1 run')
  await mounted.unmount()
})
