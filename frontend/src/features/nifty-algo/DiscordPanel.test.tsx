import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { DiscordPanel } from './DiscordPanel'

const api = vi.hoisted(() => ({ read: vi.fn(), save: vi.fn(), action: vi.fn(), replay: vi.fn() }))
vi.mock('./api', async (original) => ({
  ...(await original<typeof import('./api')>()),
  readNifty: api.read,
  saveDiscordSettings: api.save,
  discordSetupAction: api.action,
  replayDeadNotification: api.replay,
}))

const channels = [
  'critical-alerts',
  'system-warnings',
  'bot-status',
  'live-trades',
  'paper-trades',
  'shadow-trades',
  'risk-management',
  'daily-summary',
  'monthly-summary',
  'research-insights',
]
const channelLabels = [
  'Critical alerts',
  'System warnings',
  'Strategy status',
  'Live trades',
  'Sandbox trades',
  'Shadow trades',
  'Risk limits',
  'Daily summary',
  'Monthly summary',
  'Research',
]
const center = () => ({
  settings: {
    revision: 3,
    token_configured: true,
    verified: true,
    verification: { errors: [] },
    updated_at: '2026-11-23T04:00:00Z',
    rate_limit_until: null,
    configuration: {
      enabled: true,
      application_id: '100000000000000001',
      guild_id: '100000000000000002',
      public_key: 'a'.repeat(64),
      channels: Object.fromEntries(
        channels.map((name, index) => [name, String(200000000000000000n + BigInt(index))])
      ),
      authorized_users: ['100000000000000003'],
      authorized_roles: [],
      critical_role: null,
      preferences: {},
      reminder_interval_seconds: 900,
    },
  },
  health: { counts: { PENDING: 2 }, attempts: [] },
  incidents: [{ id: 1, severity: 'CRITICAL', status: 'OPEN', mode: 'PAPER', code: 'STALE_DATA' }],
  deliveries: [],
})
function view() {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: 3 } } })
      }
    >
      <DiscordPanel />
    </QueryClientProvider>
  )
}
beforeEach(() => {
  vi.resetAllMocks()
  api.read.mockImplementation(async (path: string) =>
    path.startsWith('discord/failures') ? { items: [], next_before: null } : center()
  )
  api.save.mockResolvedValue({ status: 'success' })
  api.action.mockResolvedValue({ status: 'success' })
})

it('shows worker outage, holds ambiguous deliveries and prevents uncertain replay retries', async () => {
  const failures = [
    { id: 11, destination: 'critical-alerts', status: 'DEAD', attempts: 3 },
    { id: 12, destination: 'critical-alerts', status: 'AMBIGUOUS', attempts: 1 },
  ]
  api.read.mockImplementation(async (path: string) =>
    path === 'discord/failures'
      ? { items: failures, next_before: null }
      : {
          ...center(),
          health: {
            counts: { DEAD: 1, AMBIGUOUS: 1 },
            attempts: [],
            worker: { status: 'OUTAGE', operational: false, heartbeat_at: '2026-11-23T04:00:00Z' },
          },
          deliveries: [
            { id: 11, destination: 'critical-alerts', status: 'DEAD', attempts: 3 },
            { id: 12, destination: 'critical-alerts', status: 'AMBIGUOUS', attempts: 1 },
          ],
        }
  )
  api.replay.mockRejectedValue(new Error('response lost'))
  view()
  expect(await screen.findByText('Not responding')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Send message 12 again' })).not.toBeInTheDocument()
  const button = await screen.findByRole('button', { name: 'Send message 11 again' })
  await waitFor(() => expect(button).toBeEnabled())
  fireEvent.click(button)
  expect(await screen.findByRole('alert')).toHaveTextContent('Write outcome unavailable')
  expect(api.replay).toHaveBeenCalledExactlyOnceWith(11, 3)
  expect(button).toBeDisabled()
})

it('says why a critical alert email failed and offers no Discord replay for it', async () => {
  const failures = [
    {
      id: 21,
      destination: 'email_fallback',
      status: 'DEAD',
      attempts: 5,
      last_result: { outcome: 'RETRY', code: 'SMTP_SIGN_IN_REFUSED' },
    },
    {
      id: 22,
      destination: 'email_fallback',
      status: 'AMBIGUOUS',
      attempts: 1,
      last_result: { outcome: 'AMBIGUOUS', code: 'SMTP_UNKNOWN' },
    },
  ]
  const at = '2026-11-23T04:00:00Z'
  const attempts = [
    { delivery_id: 23, attempt: 1, at, result: { outcome: 'RETRY', code: 'SMTP_UNREACHABLE' } },
    { delivery_id: 24, attempt: 1, at, result: { outcome: 'DELIVERED', code: 'SMTP_ACCEPTED' } },
  ]
  api.read.mockImplementation(async (path: string) =>
    path === 'discord/failures'
      ? { items: failures, next_before: null }
      : { ...center(), health: { counts: { DEAD: 1, AMBIGUOUS: 1, RETRY: 1 }, attempts } }
  )
  view()
  const failed = within(await screen.findByRole('row', { name: /Message 21/ }))
  expect(failed.getByText('Critical alert email')).toBeInTheDocument()
  expect(failed.getByText(/refused the sign-in.*Profile/)).toBeInTheDocument()
  const held = within(screen.getByRole('row', { name: /Message 22/ }))
  expect(held.getByText(/Check your inbox/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Send message/ })).not.toBeInTheDocument()
  expect(screen.getByRole('row', { name: /Will retry.*could not be reached/ })).toBeInTheDocument()
  expect(
    screen.getByRole('row', { name: /mail server.*does not confirm that you received it/ })
  ).toBeInTheDocument()
  expect(document.body).not.toHaveTextContent(/SMTP_|email_fallback/)
})

it('shows server-side credential status, unresolved incidents and all channel ID controls', async () => {
  view()
  expect(await screen.findByText('Saved on the server')).toBeInTheDocument()
  expect(screen.getByText(/in Sandbox, open$/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Edit Discord settings' }))
  for (const [index, label] of channelLabels.entries())
    expect(screen.getByLabelText(label, { selector: 'input' })).toHaveValue(
      String(200000000000000000n + BigInt(index))
    )
  expect(screen.getByLabelText(/Bot token/)).toHaveValue('')
  expect(screen.getByRole('checkbox', { name: 'Warnings' })).toBeChecked()
  expect(screen.queryByRole('checkbox', { name: /critical/i })).not.toBeInTheDocument()
})

it('clears replacement credentials immediately and saves the reviewed revision', async () => {
  view()
  fireEvent.click(await screen.findByRole('button', { name: 'Edit Discord settings' }))
  fireEvent.change(screen.getByLabelText(/Bot token/), { target: { value: 'test-only-rotation' } })
  fireEvent.submit(
    screen.getByRole('button', { name: 'Save Discord settings' }).closest('form') as HTMLFormElement
  )
  await waitFor(() =>
    expect(api.save).toHaveBeenCalledWith(3, center().settings.configuration, 'test-only-rotation')
  )
  await waitFor(() => expect(screen.queryByLabelText(/Bot token/)).not.toBeInTheDocument())
})

it('never retries uncertain writes and requires successful manual refresh', async () => {
  api.save.mockRejectedValue(new Error('503'))
  view()
  fireEvent.click(await screen.findByRole('button', { name: 'Edit Discord settings' }))
  fireEvent.submit(
    screen.getByRole('button', { name: 'Save Discord settings' }).closest('form') as HTMLFormElement
  )
  expect(await screen.findByRole('alert')).toHaveTextContent('No automatic retry')
  expect(api.save).toHaveBeenCalledTimes(1)
  expect(screen.getByRole('button', { name: 'Queue test message' })).toBeDisabled()
  fireEvent.click(screen.getByRole('button', { name: 'Refresh Discord status' }))
  await waitFor(() =>
    expect(screen.getByRole('button', { name: 'Queue test message' })).toBeEnabled()
  )
})

it('unavailable settings block setup actions without invented readiness', async () => {
  api.read.mockRejectedValue(new Error('503'))
  view()
  expect(await screen.findByRole('alert')).toHaveTextContent('configuration unavailable')
  expect(screen.queryByRole('button', { name: 'Queue test message' })).not.toBeInTheDocument()
})

it('queues test intent once without claiming verified delivery', async () => {
  view()
  fireEvent.click(await screen.findByRole('button', { name: 'Queue test message' }))
  await waitFor(() => expect(api.action).toHaveBeenCalledWith('test', 3))
  expect(await screen.findByText(/Refresh the status to see the result/)).toBeInTheDocument()
})

type Worker = { operational: boolean; reason: string | null; started_by?: string }
const RUNNING: Worker = { operational: true, reason: null, started_by: 'OPENALGO' }
function state(check: string | null, worker: Worker, more: object = {}) {
  const now = new Date().toISOString()
  const data = center()
  return {
    ...data,
    settings: {
      ...data.settings,
      check,
      verified: check === 'VERIFIED',
      updated_at: now,
      ...more,
    },
    health: {
      ...data.health,
      worker: { status: worker.operational ? 'IDLE' : 'OUTAGE', heartbeat_at: now, ...worker },
    },
  }
}
function answer(...states: object[]) {
  api.read.mockImplementation(async (path: string) => {
    if (path.startsWith('discord/failures')) return { items: [], next_before: null }
    return states.length > 1 ? states.shift() : states[0]
  })
}

it.each([
  ['OPENALGO', 'Running, started by OpenAlgo'],
  ['SEPARATELY', 'Running, started separately'],
])('says who started the running service: %s', async (started_by, text) => {
  answer(state('VERIFIED', { ...RUNNING, started_by }))
  view()
  expect(await screen.findByText(text)).toBeInTheDocument()
})

it.each([
  ['DISCORD_OFF', 'Not running', /Discord is turned off/],
  ['AUTOMATIC_START_OFF', 'Not running', /Automatic start is turned off/],
  ['STARTING', 'Starting', /takes a few seconds/],
  ['RESTARTING', 'Not running', /stopped unexpectedly/],
  ['NOT_RESPONDING', 'Not responding', /has not reported for a while/],
  ['LAST_CYCLE_FAILED', 'Running with errors', /tries again by itself/],
  ['COULD_NOT_START', 'Not running', /Restart OpenAlgo/],
])('gives the reason the service is not running: %s', async (reason, short, sentence) => {
  answer(state('VERIFIED', { operational: false, reason }))
  view()
  expect(await screen.findByText(short)).toBeInTheDocument()
  expect(screen.getByText(sentence)).toBeInTheDocument()
  expect(document.body).not.toHaveTextContent(reason)
})

it.each([
  'OPENALGO',
  'SEPARATELY',
])('does not show a service that only finishes emails as sending to Discord: %s', async (started_by) => {
  const off = { configuration: { ...center().settings.configuration, enabled: false } }
  answer(state(null, { operational: true, reason: 'EMAILS_ONLY', started_by }, off))
  view()
  expect(await screen.findByText('Running for emails only')).toBeInTheDocument()
  expect(
    screen.getByText(/Discord is turned off, so no Discord message is sent/)
  ).toHaveTextContent('critical alert emails that are still waiting')
  expect(screen.queryByText(/Running, started/)).not.toBeInTheDocument()
  expect(document.body).not.toHaveTextContent('EMAILS_ONLY')
})

it('shows the check after a save and then its result without a refresh', async () => {
  answer(state('VERIFIED', RUNNING), state('WAITING', RUNNING), state('VERIFIED', RUNNING))
  view()
  fireEvent.click(await screen.findByRole('button', { name: 'Edit Discord settings' }))
  expect(screen.getByText(/OpenAlgo checks the bot permissions by itself/)).toBeInTheDocument()
  expect(screen.queryByText(/verify the bot permissions again/)).not.toBeInTheDocument()
  fireEvent.submit(
    screen.getByRole('button', { name: 'Save Discord settings' }).closest('form') as HTMLFormElement
  )
  expect(await screen.findByText('Checking permissions')).toBeInTheDocument()
  expect(api.action).not.toHaveBeenCalled()
  expect(await screen.findByText('Verified', {}, { timeout: 8000 })).toBeInTheDocument()
  expect(screen.queryByText('Checking permissions')).not.toBeInTheDocument()
}, 12_000)

it('lists each permission problem with what to do about it', async () => {
  const errors = [
    'bot-status:MISSING_PERMISSIONS',
    'live-trades:INVALID_CHANNEL',
    'TOKEN_REFUSED',
    'TOKEN_UNREADABLE',
  ]
  answer(state('PROBLEMS', RUNNING, { verification: { errors } }))
  view()
  expect(await screen.findByText('Problems found')).toBeInTheDocument()
  const list = screen.getByRole('list', { name: 'Discord setup problems' })
  expect(list).toHaveTextContent(/Strategy status: .*allow the bot to view the channel/)
  expect(list).toHaveTextContent(/Live trades: .*Check the channel ID/)
  expect(list).toHaveTextContent(/Copy the token again/)
  expect(list).toHaveTextContent(/Enter the bot token again and save/)
  expect(list).not.toHaveTextContent(/[A-Z]{3,}_[A-Z]/)
  expect(screen.getByRole('button', { name: 'Verify bot permissions' })).toBeEnabled()
})

it('says that Discord could not be reached and is asked again', async () => {
  answer(state('UNREACHABLE', RUNNING, { verification: { errors: [] } }))
  view()
  expect(await screen.findByText('Not verified')).toBeInTheDocument()
  expect(screen.getByText(/Discord could not be reached/)).toHaveTextContent(
    'tries again by itself'
  )
  expect(screen.getByRole('button', { name: 'Verify bot permissions' })).toBeEnabled()
})

it('never shows a check that nobody makes', async () => {
  answer(state('WAITING', { operational: false, reason: 'AUTOMATIC_START_OFF' }))
  view()
  expect(await screen.findByText('Not verified')).toBeInTheDocument()
  expect(screen.queryByText('Checking permissions')).not.toBeInTheDocument()
  expect(screen.getByText(/The permissions are not checked yet/)).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Verify bot permissions' })).toBeEnabled()
})

it('stops showing a check that got no result for minutes', async () => {
  answer(state('WAITING', RUNNING, { updated_at: '2026-11-23T04:00:00Z' }))
  view()
  expect(await screen.findByText('Not verified')).toBeInTheDocument()
  expect(screen.queryByText('Checking permissions')).not.toBeInTheDocument()
})

it('shows the check while the service is still starting after Discord is turned on', async () => {
  answer(state('WAITING', { operational: false, reason: 'STARTING' }))
  view()
  expect(await screen.findByText('Checking permissions')).toBeInTheDocument()
})

it('does not promise another try while no service runs', async () => {
  answer(state('UNREACHABLE', { operational: false, reason: 'AUTOMATIC_START_OFF' }))
  view()
  expect(await screen.findByText(/Discord could not be reached/)).toHaveTextContent(
    'Press Verify bot permissions'
  )
})
