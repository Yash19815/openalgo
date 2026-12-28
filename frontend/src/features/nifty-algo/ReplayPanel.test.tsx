import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { ReplayPanel } from './ReplayPanel'
import { choose } from './testing'

const api = vi.hoisted(() => ({ read: vi.fn(), inspect: vi.fn() }))
vi.mock('./api', async (original) => ({
  ...(await original<typeof import('./api')>()),
  readNifty: api.read,
  inspectExperiment: api.inspect,
}))
const id = 'a'.repeat(32)
function view() {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: 3 } } })
      }
    >
      <ReplayPanel />
    </QueryClientProvider>
  )
}
beforeEach(() => {
  vi.resetAllMocks()
  api.read.mockImplementation(async (resource: string) =>
    resource === 'research/experiments'
      ? { items: [{ id }] }
      : /\/(inspection|execution)$/.test(resource)
        ? null
        : { execution_eligible: false, next_after: 0, items: [] }
  )
  api.inspect.mockResolvedValue({})
})

it('requires explicit source and clock, then sends only causal playback controls', async () => {
  view()
  await choose('Experiment', 'Experiment aaaaaaaaaaaaa')
  expect(screen.getByRole('button', { name: 'Show quotes' })).toBeDisabled()
  fireEvent.change(screen.getByLabelText('Show data received up to (IST)'), {
    target: { value: '2026-11-23T09:40' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Show quotes' }))
  await waitFor(() =>
    expect(api.read).toHaveBeenCalledWith(
      `research/experiments/${id}/replay?as_of=2026-11-23T04%3A10%3A00.000Z&after=0`
    )
  )
  expect(await screen.findByText('Nothing more was recorded by this time.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Next quotes' })).toBeDisabled()
})

it('inspection failure does not retry or show fabricated returns', async () => {
  api.inspect.mockRejectedValue(new Error('503'))
  view()
  await choose('Experiment', 'Experiment aaaaaaaaaaaaa')
  fireEvent.click(screen.getByRole('button', { name: 'Check recorded data' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('may or may not have finished')
  expect(api.inspect).toHaveBeenCalledTimes(1)
  expect(screen.getByRole('button', { name: 'Check recorded data' })).toBeDisabled()
  expect(screen.queryByText('Profit:')).not.toBeInTheDocument()
})
