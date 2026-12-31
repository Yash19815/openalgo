import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AutoMode } from './AutoMode'
import type { AutoModeState } from './api'

const client = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('@/api/client', () => ({ webClient: client }))

type Today = AutoModeState['status']

function answer(
  status: Partial<Today> & Pick<Today, 'code'>,
  enabled = status.code !== 'OFF',
  revision = 4
) {
  return {
    data: {
      status: 'success',
      data: { enabled, revision, status: { reason: null, at: null, ...status } },
    },
  }
}

function show() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <AutoMode />
    </QueryClientProvider>
  )
}

const line = () => screen.findByRole('status', { name: 'Auto mode today' })
const toggle = () => screen.findByRole('switch', { name: 'Auto mode' })

describe('Auto mode', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it.each<[string, Partial<Today> & Pick<Today, 'code'>, string]>([
    ['off', { code: 'OFF' }, 'Off.'],
    [
      'off after a version change',
      { code: 'OFF', reason: 'STRATEGY_VERSION_CHANGED' },
      'Off: The strategy version changed, so Auto mode was turned off.',
    ],
    ['waiting for the open', { code: 'WAITING_OPEN' }, 'Waiting for 09:15.'],
    [
      'waiting for a check',
      { code: 'WAITING_CHECKS', reason: 'WARMUP_REQUIRED' },
      'Waiting for checks: Not enough completed candles yet.',
    ],
    [
      'waiting for a rule',
      { code: 'WAITING_CHECKS', reason: 'R-PCR: PCR_FIRST_READING_PENDING' },
      'Waiting for checks: Put-call ratio: The first reading of the day is taken at 09:30. New entries wait for it.',
    ],
    [
      'waiting for a reason the page has no words for',
      { code: 'WAITING_CHECKS', reason: 'SOME_NEW_CHECK' },
      'Waiting for checks: Some new check.',
    ],
    [
      'started',
      { code: 'STARTED', at: '2026-11-19T04:01:00+00:00' },
      'Started at 19 Nov 2026, 09:31.',
    ],
    [
      'stopped',
      { code: 'STOPPED', at: '2026-11-19T09:15:00+00:00' },
      'Stopped at 19 Nov 2026, 14:45.',
    ],
    [
      'paused by the user',
      { code: 'NOT_TODAY', reason: 'USER_PAUSED' },
      'Not starting today: You paused entries.',
    ],
    [
      'stopped by the user',
      { code: 'NOT_TODAY', reason: 'USER_STOPPED' },
      'Not starting today: You stopped the strategy.',
    ],
    [
      'saved settings',
      { code: 'NOT_TODAY', reason: 'SETTINGS_SAVED' },
      'Not starting today: You saved settings.',
    ],
    [
      'an incident',
      { code: 'NOT_TODAY', reason: 'SAFETY_INCIDENT_TODAY' },
      'Not starting today: A safety incident paused entries.',
    ],
    [
      'the kill switch',
      { code: 'NOT_TODAY', reason: 'KILL_SWITCH' },
      'Not starting today: Kill switch activated.',
    ],
    [
      'the daily lock',
      { code: 'NOT_TODAY', reason: 'DAILY_LOCKOUT' },
      'Not starting today: New entries locked for the day.',
    ],
    [
      'a weekend',
      { code: 'NOT_TODAY', reason: 'WEEKEND' },
      'Not starting today: The market is closed for the weekend.',
    ],
    [
      'a holiday',
      { code: 'NOT_TODAY', reason: 'HOLIDAY' },
      'Not starting today: The market is closed for a holiday.',
    ],
    [
      'an unapproved calendar',
      { code: 'NOT_TODAY', reason: 'CALENDAR_UNAPPROVED' },
      'Not starting today: No approved holiday calendar for this year.',
    ],
    [
      'the last entry time',
      { code: 'NOT_TODAY', reason: 'ENTRY_CUTOFF' },
      'Not starting today: Past the last entry time.',
    ],
    [
      'another trading mode',
      { code: 'NOT_TODAY', reason: 'PAPER_MODE_REQUIRED' },
      'Not starting today: Auto mode works only in sandbox mode.',
    ],
  ])('says in one line that it is %s', async (_case, status, text) => {
    client.get.mockResolvedValue(answer(status))
    show()
    expect(await line()).toHaveTextContent(text, { normalizeWhitespace: true })
    expect((await line()).textContent).toBe(text)
    expect(client.get).toHaveBeenCalledWith('/api/nifty-algo/auto-mode')
  })

  it('says what it needs and what turning it off leaves alone', async () => {
    client.get.mockResolvedValue(answer({ code: 'OFF' }))
    show()
    await line()
    expect(
      screen.getByText(/OpenAlgo must be running and your broker must be logged in/)
    ).toBeInTheDocument()
    expect(
      screen.getByText(/Turning it off does not pause a running strategy or touch a position/)
    ).toBeInTheDocument()
  })

  it.each([
    [false, { code: 'OFF' }],
    [true, { code: 'WAITING_OPEN' }],
  ] as const)('sends the revision it was shown when it was %s', async (enabled, status) => {
    client.get.mockResolvedValue(answer(status))
    client.post.mockResolvedValue(answer({ code: enabled ? 'OFF' : 'WAITING_OPEN' }, !enabled, 5))
    show()
    const control = await toggle()
    expect(control).toHaveAttribute('aria-checked', String(enabled))
    client.get.mockResolvedValue(answer({ code: enabled ? 'OFF' : 'WAITING_OPEN' }, !enabled, 5))
    fireEvent.click(control)
    await waitFor(() =>
      expect(client.post).toHaveBeenCalledWith('/api/nifty-algo/auto-mode', {
        enabled: !enabled,
        revision: 4,
      })
    )
    await waitFor(() => expect(control).toHaveAttribute('aria-checked', String(!enabled)))
  })

  it('shows a conflict, keeps the saved position and reads the new revision', async () => {
    client.get.mockResolvedValue(answer({ code: 'OFF' }))
    show()
    const control = await toggle()
    client.post.mockRejectedValue({
      response: {
        data: {
          code: 'REVISION_CONFLICT',
          message: 'Information changed. Reload the page and try again.',
        },
      },
    })
    client.get.mockResolvedValue(answer({ code: 'WAITING_OPEN' }, true, 5))
    fireEvent.click(control)
    expect(await screen.findByRole('alert')).toHaveTextContent('Information changed.')
    await waitFor(() => expect(control).toHaveAttribute('aria-checked', 'true'))
  })

  it('offers no switch until the saved position is known', async () => {
    client.get.mockRejectedValue(new Error('Request failed with status code 500'))
    show()
    expect(await screen.findByRole('alert')).toHaveTextContent('OpenAlgo did not answer')
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
  })
})
