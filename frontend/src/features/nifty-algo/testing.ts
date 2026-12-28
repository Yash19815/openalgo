import { fireEvent, screen, waitFor } from '@testing-library/react'
import { expect } from 'vitest'

type Name = string | RegExp

/** Opens a shared Select by its label and returns the choices it offers. */
export async function openChoice(label: Name) {
  const trigger = await screen.findByRole('combobox', { name: label })
  await waitFor(() => expect(trigger.hasAttribute('disabled')).toBe(false))
  fireEvent.keyDown(trigger, { key: 'ArrowDown' })
  return screen.findAllByRole('option')
}

export async function choose(label: Name, option: Name) {
  await openChoice(label)
  fireEvent.click(screen.getByRole('option', { name: option }))
  await waitFor(() => expect(screen.queryByRole('option')).toBeNull())
}
