import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { codeLabel } from './labels'
import { PcrPanel } from './PcrPanel'

const read = vi.hoisted(() => vi.fn())
vi.mock('./api', () => ({ niftyKeys: { all: ['nifty-algo'] }, readNifty: read }))

const REASONS = [
  'PCR_FIRST_READING_PENDING',
  'PCR_READING_DUE',
  'PCR_ENTRY_WINDOW_CLOSED',
  'PCR_MARKET_CLOSED',
  'PCR_CALENDAR_UNCONFIRMED',
  'PCR_MONITOR_DISCONNECTED',
  'PCR_STRATEGY_UPDATE_PENDING',
  'PCR_QUOTES_UNAVAILABLE',
  'PCR_CONTRACT_MISSING',
  'PCR_CONTRACT_ERROR',
  'PCR_CALL_TOTAL_ZERO',
  'PCR_EXPIRY_UNAVAILABLE',
  'MARKET_DATA_AUTH_UNAVAILABLE',
  'MASTER_FRESHNESS_UNVERIFIED',
  'MASTER_UNIVERSE_INVALID',
  'INSTRUMENT_MASTER_BROKER_MISMATCH',
]

function renderPanel() {
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <PcrPanel />
    </QueryClientProvider>
  )
}

describe('scheduled PCR reading', () => {
  beforeEach(() => vi.resetAllMocks())

  it('shows the value, the time it was taken and the next reading in IST', async () => {
    read.mockResolvedValue({
      value: 1.234,
      taken_at: '2026-11-19T05:00:04+00:00',
      next_reading_at: '2026-11-19T11:30:00+05:30',
      reason: null,
    })
    renderPanel()
    expect(await screen.findByText('1.23')).toBeInTheDocument()
    expect(screen.getByText(/every 10 minutes/)).toBeInTheDocument()
    expect(read).toHaveBeenCalledWith('pcr')
    expect(screen.getByText(/19 Nov.*10:30.*IST/)).toBeInTheDocument()
    expect(screen.getByText(/19 Nov.*11:30.*IST/)).toBeInTheDocument()
  })

  it.each(REASONS)('explains %s in plain words with a next step', async (reason) => {
    read.mockResolvedValue({ value: null, taken_at: null, next_reading_at: null, reason })
    renderPanel()
    const text = codeLabel(reason)
    // At least two sentences: the cause, then what to do or what happens next.
    expect(text).toMatch(/[.] .+[.]$/)
    expect(await screen.findByText(text)).toBeInTheDocument()
    expect(document.body.textContent).not.toMatch(/[A-Z]{3,}_[A-Z]/)
  })

  it('never displays a rounded value on the other side of a level', async () => {
    read.mockResolvedValue({ value: 0.998, taken_at: null, next_reading_at: null, reason: null })
    renderPanel()
    expect(await screen.findByText('0.99')).toBeInTheDocument()
  })
})
