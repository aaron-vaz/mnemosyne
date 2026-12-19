import { expect, test } from 'claude-code/testing'

import { buildRow, sanitize, visibleLength } from './row'

const NOW = 5_000_000
const ESC = String.fromCharCode(27)

test('sanitize collapses whitespace and drops escape, C0 and C1 bytes', () => {
  // Given
  const dirty = `a${ESC}[31m  b\n\tc\u0000\u0007\u009bd\u202ee`

  // When
  const cleaned = sanitize(dirty)
  const empty = sanitize(undefined)

  // Then
  expect(cleaned).toBe('a[31m b cde')
  expect(empty).toBe('')
})

test('narrow columns still give one closed visible line', () => {
  // Given
  const task = { type: 'Explore', status: 'running', startTime: NOW - 3000, model: 'claude-opus-5-5', label: 'x'.repeat(50) }

  // When
  const row = buildRow(task, NOW, 8)

  // Then
  expect(visibleLength(row) <= 7).toBe(true)
  expect(row.endsWith(`…${ESC}[0m`)).toBe(true)
})

test('a cut never splits an escape sequence', () => {
  // Given
  const task = { type: 'Explore', status: 'running', startTime: NOW, model: 'claude-sonnet-4-5', tokenCount: 90000, contextWindowSize: 100000, label: 'label' }

  for (let columns = 1; columns < 40; columns++) {
    // When
    const row = buildRow(task, NOW, columns)
    const opens = row.split(ESC).length - 1
    const whole = (row.match(/\x1b\[[0-9;]*m/g) ?? []).length

    // Then
    expect(opens).toBe(whole)
  }
})

test('missing fields and bad numbers degrade without throwing', () => {
  // Given
  const task = { status: 'weird', tokenCount: 'x', tokenSamples: [1, 'a', null], startTime: 'nope' }

  // When
  const row = buildRow(task, NOW, undefined)

  // Then
  expect(visibleLength(row)).toBeGreaterThan(0)
})

test('context percent is clamped and coloured red past 80', () => {
  // Given
  const task = { status: 'running', tokenCount: 500, contextWindowSize: 100 }

  // When
  const row = buildRow(task, NOW, 200)

  // Then
  expect(row).toContain(`${ESC}[31m100%`)
})
