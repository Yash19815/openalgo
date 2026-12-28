import { expect, it } from 'vitest'
import {
  amount,
  calendarDate,
  calendarMonth,
  dateTime,
  duration,
  INVALID,
  istInstant,
  MISSING,
  percent,
  pnlClass,
  ratio,
  shiftDecimal,
  signed,
  signedRupees,
  strike,
} from './format'

it('never lets a missing or broken value look like a zero', () => {
  for (const format of [amount, signed, percent, duration, ratio]) {
    expect(format(null)).toBe(MISSING)
    expect(format('')).toBe(MISSING)
    expect(format('not a number')).toBe(INVALID)
  }
  expect(amount('0')).toBe('0.00')
  expect(signed(0)).toBe('0.00')
  expect(signed('-0.001')).toBe('0.00')
  expect(pnlClass('0')).toBe('')
  expect(pnlClass(null)).toBe('')
})

it('groups in lakh and signs profit and loss', () => {
  expect(amount('1234567.891')).toBe('12,34,567.89')
  expect(signed('1234.5')).toBe('+1,234.50')
  expect(signedRupees('-2150')).toBe('-₹2,150.00')
  expect(strike('22000')).toBe('22,000')
  expect(strike('292.5')).toBe('292.50')
})

it('rounds a put-call ratio down so it never claims a level it is below', () => {
  expect(ratio('0.998')).toBe('0.99')
  expect(ratio('1.2')).toBe('1.20')
})

it('shows instants in IST and leaves calendar dates alone', () => {
  expect(dateTime('2026-11-19T20:00:00+00:00')).toBe('20 Nov 2026, 01:30')
  expect(calendarDate('2026-11-19')).toBe('19 Nov 2026')
  expect(calendarDate('19/11/2026')).toBe(INVALID)
  expect(calendarMonth('2026-11')).toBe('Nov 2026')
  expect(istInstant('2026-11-20T05:30')).toBe('2026-11-20T00:00:00.000Z')
  expect(istInstant('')).toBeNull()
})

it('moves a decimal point without floating point error', () => {
  expect(shiftDecimal('0.000355299', 2)).toBe('0.0355299')
  expect(shiftDecimal('0.0355299', -2)).toBe('0.000355299')
  expect(shiftDecimal('8', -2)).toBe('0.08')
  expect(shiftDecimal('0.18', 2)).toBe('18')
})
