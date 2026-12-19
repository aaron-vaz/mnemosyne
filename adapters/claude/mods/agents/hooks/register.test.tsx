import { expect, mock, test } from 'claude-code/testing'

const NOW = 1_000_000_000
const ESC = String.fromCharCode(27)

const strip = (text: string) => text.split(ESC).join('').replace(/\[[0-9;]*m/g, '')

const ROW = {
  plugin: 'mnemosyne-agents',
  component: 'AgentRow',
  requestId: 'row:agent-abc123',
  surface: 'terminal',
} as const

const task = {
  id: 'agent-abc123',
  description: 'ignored when a label exists',
  type: 'impl-orchestrator',
  status: 'running',
  kind: 'local_agent',
  label: 'Refactor the payment retry loop and add backoff tests for every provider',
  startTime: NOW - 95_000,
  model: 'claude-haiku-4-5-20251001',
  effort: 'high',
  contextWindowSize: 200000,
  tokenCount: 34259,
  tokenSamples: [0, 31925, 34079, 34259],
}

async function bodyOf(
  $: any,
  on: any,
  props: Record<string, unknown>,
): Promise<{ body: unknown; props: any }> {
  let seen: any
  on('ui.render', ($$: any, e: any) => {
    seen = e.props
    const { Text } = $$.ui.resolve(e)

    return <Text>row</Text>
  })
  const ui = await $.ui.mount({ ...ROW, props: { rowIds: [], isHidden: false, ...props } })
  await ui.unmount()
  return { body: seen?.body, props: seen }
}

test('the row shows type, tier, elapsed, context percent and effort', async ($, on) => {
  // Given
  mock.clock(on, { now: NOW })

  // When
  const { body } = await bodyOf($, on, { ...task, columns: 200 })

  // Then
  const plain = strip(String(body))
  expect(plain).toContain('impl-orchestrator')
  expect(plain).toContain('haiku-4-5')
  expect(plain).toContain('1m 35s')
  expect(plain).toContain('17%')
  expect(plain).toContain('34k')
  expect(plain).toContain('⚡high')
  expect(plain).toContain('Refactor the payment')
})

test('the row is cut to the columns the site gives', async ($, on) => {
  // Given
  mock.clock(on, { now: NOW })

  // When
  const { body } = await bodyOf($, on, { ...task, columns: 60 })

  // Then
  const plain = strip(String(body))
  expect(Array.from(plain).length <= 59).toBe(true)
  expect(plain.endsWith('…')).toBe(true)
})

test('a finished row shows its status with the missing fields left out', async ($, on) => {
  // Given
  mock.clock(on, { now: NOW })

  // When
  const { body } = await bodyOf($, on, {
    id: 'agent-done',
    description: 'finished thing',
    type: 'Explore',
    status: 'completed',
    kind: 'local_agent',
    label: 'finished thing',
    startTime: NOW,
    tokenCount: 0,
    tokenSamples: [],
  })

  // Then
  const plain = strip(String(body))
  expect(plain).toContain('✓')
  expect(plain).toContain('completed')
  expect(plain).toContain('finished thing')
  expect(plain).not.toContain('%')
  expect(plain).not.toContain('⚡')
})

test('a hostile id with no columns or model does not break the row', async ($, on) => {
  // Given
  mock.clock(on, { now: NOW })

  // When
  const { body } = await bodyOf($, on, {
    id: '../../x',
    description: '',
    type: '',
    status: 'running',
    kind: 'local_agent',
    label: 'a',
    startTime: NOW,
    tokenCount: 0,
    tokenSamples: [],
  })

  // Then
  expect(strip(String(body))).toContain('a')
})

test('escape and control bytes in the label never reach the row', async ($, on) => {
  // Given
  mock.clock(on, { now: NOW })
  const hostile = `evil${ESC}]0;title\u0007${ESC}[2Jtext\u009b31m\u0000\n\tend`

  // When
  const { body } = await bodyOf($, on, { ...task, label: hostile, type: `ty${ESC}pe`, columns: 300 })

  // Then
  const raw = String(body)
  const withoutOwnCodes = raw.replace(/\x1b\[[0-9;]*m/g, '')
  expect(withoutOwnCodes).not.toContain(ESC)
  expect(/[\u0000-\u0008\u000a-\u001f\u007f-\u009f]/.test(withoutOwnCodes)).toBe(false)
  expect(withoutOwnCodes).toContain('evil]0;title[2Jtext31m end')
})

test('a failing clock leaves the default row', async ($, on) => {
  // Given
  on('clock.now', () => {
    throw new Error('no clock')
  })

  // When
  const { body } = await bodyOf($, on, { ...task, columns: 100 })

  // Then
  expect(body).toBeUndefined()
})
