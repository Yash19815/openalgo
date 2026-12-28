import { expect, it } from 'vitest'
import { codeLabel, reasonLabel, statusLabel } from './labels'

it('writes known codes as sentences and unknown ones as words, never as codes', () => {
  expect(codeLabel('STALE_DATA')).toBe('Market data stopped updating')
  expect(codeLabel('SOME_NEW_PCR_CODE')).toBe('Some new PCR code')
  expect(reasonLabel('SOME_NEW_REASON')).toBe('Some new reason')
  expect(codeLabel('PAPER')).toBe('Sandbox')
})

it('names a missing status instead of leaving a blank', () => {
  expect(statusLabel(null)).toBe('Unavailable')
  expect(statusLabel(undefined, 'Not recorded')).toBe('Not recorded')
})
