import { expect, it } from 'vitest'
import { keyed } from './parts'

const keys = (rows: string[]) => keyed(rows, (row) => row).map(({ key }) => key)

it('keeps every row in order and gives a repeated row its own key', () => {
  expect(keyed(['a', 'b', 'a'], (row) => row)).toEqual([
    { key: 'a#0', row: 'a' },
    { key: 'b#0', row: 'b' },
    { key: 'a#1', row: 'a' },
  ])
})

it('keeps a row key when another row is added above it', () => {
  expect(keys(['new', 'a', 'b']).slice(1)).toEqual(keys(['a', 'b']))
})

it('never mixes up a repeated row with one whose data looks like a counter', () => {
  expect(new Set(keys(['a', 'a', 'a#0', 'a#1'])).size).toBe(4)
})
