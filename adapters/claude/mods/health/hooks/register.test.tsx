import { expect, mock, test } from 'claude-code/testing'

const NOW = 1_800_000_000_000
const HEALTH = '/fake/home/.local/state/mnemosyne/monitor/health.json'
const INSIGHTS = '/fake/home/.local/state/mnemosyne/monitor/insights.json'

const BAND = {
  plugin: 'mnemosyne-health',
  component: 'AbovePrompt',
  requestId: 'above-prompt',
  surface: 'terminal',
  props: { hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 6, bodyColumns: 120 },
} as const

const PANE = {
  plugin: 'mnemosyne-health',
  component: 'Pane',
  requestId: 'mnemosyne-health',
  surface: 'terminal',
  props: { title: 'Mnemosyne', isFocused: false, bodyColumns: 100, placement: 'dock', scroll: { offset: 0, bodyRows: 30 }, view: {} },
} as const

const card = (id: string, title: string, level: string, reasons: string[] = []) => ({ id, title, level, reasons, figures: {} })

const snapshot = (level: string) => ({
  version: 1,
  generated: '2026-01-02T03:04:05Z',
  level,
  cards: [card('hooks', 'Hooks', level === 'ok' ? 'ok' : 'warn', level === 'ok' ? [] : ['push-late'])],
  reason_text: { 'push-late': 'more than 20% of session pushes were late' },
})

const readLengths: unknown[] = []

type Files = Record<string, { size: number; mtimeMs: number; text: string } | undefined>

function stub(on: any, files: Files, opened: unknown[] = []) {
  const reads: string[] = []
  mock.env(on, { HOME: '/fake/home' })
  on('fs.stat', (_: any, e: any) => {
    const file = files[e.path]
    if (!file) throw new Error('ENOENT')

    return { value: { kind: 'file', size: file.size, mtimeMs: file.mtimeMs, isLink: false } }
  })
  on('fs.read', (_: any, e: any) => {
    reads.push(e.path)
    const file = files[e.path]
    if (!file) throw new Error('ENOENT')

    readLengths.push(e.length)

    return { value: typeof e.length === 'number' ? file.text.slice(0, e.length) : file.text }
  })
  on('command.register', () => ({ value: { command: 'mnemosyne' } }))
  on('ui.open', (_: any, e: any) => {
    opened.push(e)

    return { value: { isPlaced: true } }
  })

  return reads
}

const file = (body: unknown, mtimeMs = 1) => {
  const text = typeof body === 'string' ? body : JSON.stringify(body)

  return { size: text.length, mtimeMs, text }
}

const start = ($: any) => $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })

test('a warn snapshot draws the row with a Details button', async ($, on) => {
  // Given
  mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  stub(on, { [HEALTH]: file(snapshot('warn')) })
  await start($)

  // When
  const ui = await $.ui.mount(BAND)

  // Then
  expect(await ui.find({ type: 'Button', key: 'details' })).toBeDefined()
  expect((await ui.find({ type: 'Text', text: /Hooks/ }))?.text).toContain('Hooks')
  await ui.unmount()
})

test('an ok snapshot draws nothing of its own', async ($, on) => {
  // Given
  mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  stub(on, { [HEALTH]: file(snapshot('ok')) })
  await start($)

  // When
  const ui = await $.ui.mount(BAND)

  // Then
  expect(await ui.find({ type: 'Button' })).toBeUndefined()
  await ui.unmount()
})

test('a survey on screen draws no health row', async ($, on) => {
  // Given
  mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  stub(on, { [HEALTH]: file(snapshot('warn')) })
  await start($)

  // When
  const ui = await $.ui.mount({ ...BAND, props: { ...BAND.props, hasSurvey: true } })

  // Then
  expect(await ui.find({ type: 'Button', key: 'details' })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /Hooks/ })).toBeUndefined()
  await ui.unmount()
})

for (const [name, files] of [
  ['a missing file', {}],
  ['an invalid file', { [HEALTH]: file('{not json') }],
  ['a wrong version', { [HEALTH]: file({ ...snapshot('warn'), version: 2 }) }],
  ['an oversize file', { [HEALTH]: { size: 70_000, mtimeMs: 1, text: JSON.stringify(snapshot('warn')) } }],
] as const) {
  test(`${name} draws nothing and does not throw`, async ($, on) => {
    // Given
    mock.clock(on, { now: NOW })
    on('session.start', (_, e) => ({ cwd: e.cwd }))
    const reads = stub(on, files as Files)
    await start($)

    // When
    const ui = await $.ui.mount(BAND)

    // Then
    expect(await ui.find({ type: 'Button' })).toBeUndefined()
    expect(reads.includes(HEALTH) && name === 'an oversize file').toBe(false)
    await ui.unmount()
  })
}

test('/mnemosyne opens the pane and the pane has the four tabs', async ($, on) => {
  // Given
  mock.clock(on, { now: NOW })
  const opened: any[] = []
  const reads = stub(on, { [HEALTH]: file(snapshot('warn')) }, opened)

  // When
  await $.command.run({ command: 'mnemosyne', args: '' })

  // Then
  expect(opened.map(one => one.id)).toEqual(['mnemosyne-health'])
  expect(opened[0].title).toBe('Mnemosyne')
  expect(reads).toContain(HEALTH)

  const ui = await $.ui.mount(PANE)
  for (const key of ['tab-health', 'tab-usage', 'tab-kb', 'tab-reviewer']) {
    expect(await ui.find({ type: 'Button', key })).toBeDefined()
  }
  await ui.unmount()
})

test('the pane is not opened by a refresh alone', async ($, on) => {
  // Given
  mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  const opened: unknown[] = []
  stub(on, { [HEALTH]: file(snapshot('warn')) }, opened)

  // When
  await start($)

  // Then
  expect(opened).toEqual([])
})

test('a tab press changes the tab', async ($, on) => {
  // Given
  mock.clock(on, { now: NOW })
  stub(on, { [HEALTH]: file(snapshot('warn')) })
  await $.command.run({ command: 'mnemosyne', args: '' })
  const ui = await $.ui.mount(PANE)

  // When
  await ui.press({ key: 'tab-reviewer' })

  // Then
  expect(await ui.find({ type: 'Text', text: /[Rr]eviewer/ })).toBeDefined()
  await ui.unmount()
})

test('the 60 s tick re-reads only when the stat changed', async ($, on) => {
  // Given
  const clock = mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  const files: Files = { [HEALTH]: file(snapshot('ok'), 1), [INSIGHTS]: file({ version: 1, generated: '2026-01-02T03:04:05Z', days: 30, top_queries: [], top_reads: [], never_surfaced_90d: [] }, 1) }
  const reads = stub(on, files)
  await start($)
  const first = reads.length

  // When
  await clock.advance(60_000)
  const afterUnchanged = reads.length
  files[HEALTH] = file(snapshot('warn'), 2)
  await clock.advance(60_000)

  // Then
  expect(first).toBe(2)
  expect(afterUnchanged).toBe(first)
  expect(reads.filter(path => path === HEALTH).length).toBe(2)
  expect(reads.filter(path => path === INSIGHTS).length).toBe(1)

  const ui = await $.ui.mount(BAND)
  expect(await ui.find({ type: 'Button', key: 'details' })).toBeDefined()
  await ui.unmount()
})

test('a second session start does not start a second clock', async ($, on) => {
  // Given
  const clock = mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  const files: Files = { [HEALTH]: file(snapshot('ok'), 1) }
  const reads = stub(on, files)
  await start($)
  await start($)
  const before = reads.length
  files[HEALTH] = file(snapshot('warn'), 2)

  // When
  await clock.advance(60_000)

  // Then
  expect(reads.length - before).toBe(1)
})

test('a file that grew after the stat is read with a cap and rejected', async ($, on) => {
  // Given
  mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  const grown = JSON.stringify({ ...snapshot('warn'), pad: 'x'.repeat(70_000) })
  stub(on, { [HEALTH]: { size: 100, mtimeMs: 1, text: grown } })
  readLengths.length = 0

  // When
  await start($)
  const ui = await $.ui.mount(BAND)

  // Then
  expect(readLengths.length).toBeGreaterThan(0)
  expect(readLengths.every(length => typeof length === 'number' && length <= 70_000)).toBe(true)
  expect(await ui.find({ type: 'Button' })).toBeUndefined()
  await ui.unmount()
})

test('the row is cut to the width the band offers', async ($, on) => {
  // Given
  mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  stub(on, { [HEALTH]: file(snapshot('warn')) })
  await start($)

  // When
  const ui = await $.ui.mount({ ...BAND, props: { ...BAND.props, bodyColumns: 50 } })

  // Then
  expect((await ui.find({ type: 'Text', text: /Hooks/ }))?.text).toContain('…')
  await ui.unmount()
})
