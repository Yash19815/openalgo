import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  type DiscordCenter,
  type DiscordConfiguration,
  discordChannels,
  discordSetupAction,
  niftyKeys,
  readNifty,
  replayDeadNotification,
  saveDiscordSettings,
} from './api'
import { quantity } from './format'
import { codeLabel } from './labels'
import {
  Actions,
  Check,
  DataTable,
  DetailList,
  Empty,
  Failure,
  Field,
  Fields,
  Loading,
  Note,
  Section,
  Status,
  StatusBadge,
  Subsection,
  When,
} from './parts'

const APPLICATION = [
  ['application_id', 'Application ID'],
  ['guild_id', 'Discord server ID'],
  ['public_key', 'Application public key'],
] as const

const CHANNELS: Record<(typeof discordChannels)[number], string> = {
  'critical-alerts': 'Critical alerts',
  'system-warnings': 'System warnings',
  'bot-status': 'Strategy status',
  'live-trades': 'Live trades',
  'paper-trades': 'Sandbox trades',
  'shadow-trades': 'Shadow trades',
  'risk-management': 'Risk limits',
  'daily-summary': 'Daily summary',
  'monthly-summary': 'Monthly summary',
  'research-insights': 'Research',
}

const CATEGORIES = [
  ['WARNING', 'Warnings'],
  ['TRADE', 'Trades'],
  ['RISK', 'Risk limits'],
  ['STATUS', 'Strategy status'],
  ['REPORT', 'Reports'],
  ['RESEARCH', 'Research'],
] as const

/** What is wrong and what to do about it. */
const PROBLEMS: Record<string, string> = {
  TOKEN_REFUSED:
    'Discord refused the bot token. Copy the token again from the Discord developer page and save it here.',
  TOKEN_UNREADABLE:
    'OpenAlgo cannot read the saved bot token any more. Enter the bot token again and save.',
  BOT_NOT_IN_SERVER:
    'The bot is not in this Discord server. Check the server ID, and invite the bot to the server.',
  INVALID_CHANNEL:
    'This is not a text channel of your Discord server. Check the channel ID and save it again.',
  MISSING_PERMISSIONS:
    'The bot may not post here. In Discord, allow the bot to view the channel, send messages, embed links and attach files, then verify again.',
  CRITICAL_ROLE_UNMENTIONABLE:
    'The bot may not mention the critical alert role. Allow anyone to mention that role in Discord, or choose another role, then verify again.',
}

/** Why the sending service sends nothing to Discord: a short status and what to do. */
const NOT_SENDING: Record<string, [string, string]> = {
  NOT_CONFIGURED: ['Not running', 'Discord is not set up yet. Save your Discord settings first.'],
  DISCORD_OFF: [
    'Not running',
    'Discord is turned off in the settings, so no messages are sent. Turn it on to start the sending service.',
  ],
  EMAILS_ONLY: [
    'Running for emails only',
    'Discord is turned off, so no Discord message is sent. The sending service only finishes the critical alert emails that are still waiting.',
  ],
  AUTOMATIC_START_OFF: [
    'Not running',
    'Automatic start is turned off in the .env file, so the sending service must be started separately. Messages wait until it runs.',
  ],
  STARTING: ['Starting', 'The sending service is starting. This takes a few seconds.'],
  RESTARTING: [
    'Not running',
    'The sending service stopped unexpectedly. OpenAlgo starts it again by itself within a few minutes. Messages wait until then.',
  ],
  NOT_RESPONDING: [
    'Not responding',
    'The sending service has not reported for a while. Messages wait. Restart OpenAlgo if this does not clear within a few minutes.',
  ],
  COULD_NOT_START: [
    'Not running',
    'OpenAlgo could not start the sending service. Restart OpenAlgo to try again. Messages wait until it runs.',
  ],
  LAST_CYCLE_FAILED: [
    'Running with errors',
    'The sending service had a problem in its last round and tries again by itself.',
  ],
}

/** A check that got no result for this long is not shown as running any more. */
const CHECK_LIMIT_MS = 120_000

/** Whether the sending service is about to check the saved settings, by the server's own clock. */
function isChecking(data: DiscordCenter | undefined) {
  const { settings, health } = data ?? {}
  const worker = health?.worker
  if (settings?.check !== 'WAITING' || !worker) return false
  if (worker.reason === 'STARTING') return true
  const waited = Date.parse(worker.heartbeat_at ?? '') - Date.parse(settings.updated_at)
  return worker.operational && waited < CHECK_LIMIT_MS
}

/** A setup check names the channel ahead of what is wrong with it. */
function setupProblem(error: string) {
  const [channel, code] = error.split(':')
  const say = (value: string) => PROBLEMS[value] ?? codeLabel(value)
  return code ? `${destinationLabel(channel)}: ${say(code)}` : say(error)
}

const destinationLabel = (name: string) =>
  (CHANNELS as Record<string, string>)[name] ?? codeLabel(name)

const blank = (): DiscordConfiguration => ({
  enabled: false,
  application_id: '',
  guild_id: '',
  public_key: '',
  channels: Object.fromEntries(discordChannels.map((name) => [name, ''])),
  authorized_users: [],
  authorized_roles: [],
  critical_role: null,
  preferences: {},
  reminder_interval_seconds: 900,
})

export function DiscordPanel() {
  const [draft, setDraft] = useState<DiscordConfiguration | null>(null)
  const [revision, setRevision] = useState<number | null>(null)
  const [token, setToken] = useState('')
  const [uncertain, setUncertain] = useState(false)
  const [failureBefore, setFailureBefore] = useState<number | null>(null)
  const query = useQuery({
    queryKey: [...niftyKeys.all, 'discord'],
    queryFn: () => readNifty<DiscordCenter>('discord'),
    retry: false,
    refetchInterval: (current) => (isChecking(current.state.data) ? 3_000 : 30_000),
  })
  const settings = !query.isError ? query.data?.settings : undefined
  const save = useMutation({
    mutationFn: () => {
      if (!draft || revision === null) throw new Error('Reload configuration before saving')
      const secret = token
      setToken('')
      return saveDiscordSettings(revision, draft, secret)
    },
    retry: false,
    onSuccess: async () => {
      setDraft(null)
      setRevision(null)
      await query.refetch()
    },
    onError: () => setUncertain(true),
  })
  const action = useMutation({
    mutationFn: (name: 'validate' | 'register-commands' | 'test') =>
      discordSetupAction(name, settings?.revision ?? 0),
    retry: false,
    onSuccess: () => query.refetch(),
    onError: () => setUncertain(true),
  })
  const replay = useMutation({
    mutationFn: ({ id, attempts }: { id: number; attempts: number }) =>
      replayDeadNotification(id, attempts),
    retry: false,
    onSuccess: async () => {
      await Promise.all([query.refetch(), failures.refetch()])
    },
    onError: () => setUncertain(true),
  })
  const busy = save.isPending || action.isPending || replay.isPending
  const available = !query.isError && !query.isPending && !!query.data
  const failures = useQuery({
    queryKey: [...niftyKeys.all, 'discord-failures', failureBefore],
    queryFn: () =>
      readNifty<{
        items: (DiscordCenter['deliveries'][number] & {
          last_result?: { outcome: string; code: string } | null
        })[]
        next_before: number | null
      }>(`discord/failures${failureBefore ? `?before=${failureBefore}` : ''}`),
    enabled: available,
    retry: false,
    refetchInterval: 30_000,
  })
  const stale = revision !== null && revision !== (settings?.revision ?? 0)
  const edit = () => {
    setDraft(settings ? structuredClone(settings.configuration) : blank())
    setRevision(settings?.revision ?? 0)
    setToken('')
  }
  const ids = (value: string) =>
    value
      .split(',')
      .map((v) => v.trim())
      .filter(Boolean)
  const counts = Object.entries(query.data?.health?.counts ?? {})
  const reportCounts = Object.entries(query.data?.health?.private_report_counts ?? {})
  const worker = query.data?.health?.worker
  const [workerStatus, workerAdvice] =
    worker?.operational && worker.reason !== 'EMAILS_ONLY'
      ? [
          worker.started_by === 'OPENALGO'
            ? 'Running, started by OpenAlgo'
            : 'Running, started separately',
          null,
        ]
      : (NOT_SENDING[worker?.reason ?? ''] ?? [
          worker ? codeLabel(worker.status) : 'Not started',
          null,
        ])
  const checking = isChecking(query.data)
  const incidents = (query.data?.incidents ?? []).filter(
    (row) => row.severity === 'CRITICAL' && row.status !== 'RESOLVED'
  )
  return (
    <Section
      title="Discord notifications"
      description="Sends updates to your Discord server and lets you acknowledge incidents there. Discord cannot place orders, start entries, or change stops or limits."
      actions={
        <Button
          variant="outline"
          size="sm"
          disabled={busy || query.isFetching}
          onClick={async () => {
            const [fresh, held] = await Promise.all([query.refetch(), failures.refetch()])
            if (!fresh.isError && !held.isError) {
              setUncertain(false)
              setDraft(null)
              setRevision(null)
              setToken('')
              save.reset()
              action.reset()
            }
          }}
        >
          Refresh Discord status
        </Button>
      }
    >
      {query.isPending && <Loading label="Loading Discord settings" />}
      {query.isError && (
        <Failure>
          Discord configuration unavailable. Refresh the status before you change anything.
        </Failure>
      )}
      {(save.isError || action.isError || uncertain) && (
        <Failure>
          Write outcome unavailable. Refresh Discord status and check it before you do anything
          else. No automatic retry was made.
        </Failure>
      )}
      {available && (
        <>
          <DetailList
            rows={[
              ['Delivery', settings?.configuration.enabled ? 'On' : 'Off'],
              ['Bot token', settings?.token_configured ? 'Saved on the server' : 'Not saved'],
              ['Discord server ID', settings?.configuration.guild_id || 'Not set'],
              [
                'Bot permissions',
                checking
                  ? 'Checking permissions'
                  : settings?.verified
                    ? 'Verified'
                    : settings?.check === 'PROBLEMS'
                      ? 'Problems found'
                      : 'Not verified',
              ],
              ['Sending service', workerStatus],
              [
                'Sending service last seen (IST)',
                <When key="seen" at={worker?.heartbeat_at} missing="Never" />,
              ],
              [
                'Settings saved (IST)',
                <When key="saved" at={settings?.updated_at} missing="Never" />,
              ],
              [
                'Sending paused until (IST)',
                <When key="limit" at={settings?.rate_limit_until} missing="Not paused" />,
              ],
            ]}
          />
          {workerAdvice && <Note>{workerAdvice}</Note>}
          {settings?.check === 'UNREACHABLE' && (
            <Note>
              Discord could not be reached, so the permissions are not verified and no message is
              sent.{' '}
              {worker?.operational
                ? 'OpenAlgo tries again by itself.'
                : 'Press Verify bot permissions to try again.'}
            </Note>
          )}
          {settings?.check === 'WAITING' && !checking && (
            <Note>
              The permissions are not checked yet, so no message is sent. Press Verify bot
              permissions to check them now.
            </Note>
          )}
          {settings?.verification?.errors && settings.verification.errors.length > 0 && (
            <Failure>
              <ul className="list-disc space-y-1 pl-5" aria-label="Discord setup problems">
                {settings.verification.errors.map((error) => (
                  <li key={error}>{setupProblem(error)}</li>
                ))}
              </ul>
            </Failure>
          )}
          <Actions>
            <Button variant="outline" disabled={busy || uncertain} onClick={edit}>
              Edit Discord settings
            </Button>
            <Button
              variant="outline"
              disabled={busy || uncertain || !settings || !!draft}
              onClick={() => action.mutate('validate')}
            >
              Verify bot permissions
            </Button>
            <Button
              variant="outline"
              disabled={busy || uncertain || !settings?.verified || !!draft}
              onClick={() => action.mutate('register-commands')}
            >
              Register commands
            </Button>
            <Button
              variant="outline"
              disabled={
                busy ||
                uncertain ||
                !settings?.verified ||
                !settings?.configuration.enabled ||
                !!draft
              }
              onClick={() => action.mutate('test')}
            >
              Queue test message
            </Button>
          </Actions>
          {action.isSuccess && (
            <Status>Request accepted. Refresh the status to see the result.</Status>
          )}
          {draft && (
            <form
              className="space-y-6 rounded-md border p-4"
              onSubmit={(event) => {
                event.preventDefault()
                save.mutate()
              }}
            >
              <Check
                id="discord-enabled"
                label="Send notifications to Discord"
                checked={draft.enabled}
                onChange={(enabled) => setDraft({ ...draft, enabled })}
              />
              <Subsection title="Discord application">
                <Fields>
                  {APPLICATION.map(([key, label]) => (
                    <Field key={key} id={`discord-${key}`} label={label}>
                      <Input
                        id={`discord-${key}`}
                        required
                        value={draft[key]}
                        onChange={(event) =>
                          setDraft({ ...draft, [key]: event.target.value.trim() })
                        }
                      />
                    </Field>
                  ))}
                  <Field
                    id="discord-token"
                    label="Bot token"
                    help={
                      settings?.token_configured
                        ? 'Leave empty to keep the saved token.'
                        : 'It is stored on the server and never shown again.'
                    }
                  >
                    <Input
                      id="discord-token"
                      type="password"
                      autoComplete="new-password"
                      maxLength={256}
                      value={token}
                      onChange={(event) => setToken(event.target.value)}
                      required={!settings?.token_configured}
                    />
                  </Field>
                </Fields>
              </Subsection>
              <Subsection title="Channels" note="The channel ID that each kind of message goes to.">
                <Fields>
                  {discordChannels.map((name) => (
                    <Field key={name} id={`discord-${name}`} label={CHANNELS[name]}>
                      <Input
                        id={`discord-${name}`}
                        required
                        inputMode="numeric"
                        value={draft.channels[name] ?? ''}
                        onChange={(event) =>
                          setDraft({
                            ...draft,
                            channels: { ...draft.channels, [name]: event.target.value.trim() },
                          })
                        }
                      />
                    </Field>
                  ))}
                </Fields>
              </Subsection>
              <Subsection title="Who can use the commands">
                <Fields>
                  <Field id="discord-users" label="User IDs" help="Separate with commas.">
                    <Input
                      id="discord-users"
                      value={draft.authorized_users.join(',')}
                      onChange={(event) =>
                        setDraft({ ...draft, authorized_users: ids(event.target.value) })
                      }
                    />
                  </Field>
                  <Field id="discord-roles" label="Role IDs" help="Separate with commas.">
                    <Input
                      id="discord-roles"
                      value={draft.authorized_roles.join(',')}
                      onChange={(event) =>
                        setDraft({ ...draft, authorized_roles: ids(event.target.value) })
                      }
                    />
                  </Field>
                  <Field
                    id="discord-critical-role"
                    label="Role to mention for critical alerts (optional)"
                  >
                    <Input
                      id="discord-critical-role"
                      value={draft.critical_role ?? ''}
                      onChange={(event) =>
                        setDraft({ ...draft, critical_role: event.target.value.trim() || null })
                      }
                    />
                  </Field>
                </Fields>
              </Subsection>
              <Subsection
                title="What to send"
                note="Critical alerts are always sent and cannot be turned off."
              >
                <div className="grid gap-3 sm:grid-cols-3">
                  {CATEGORIES.map(([category, label]) => (
                    <Check
                      key={category}
                      id={`discord-send-${category}`}
                      label={label}
                      checked={draft.preferences[category] !== false}
                      onChange={(checked) =>
                        setDraft({
                          ...draft,
                          preferences: { ...draft.preferences, [category]: checked },
                        })
                      }
                    />
                  ))}
                </div>
              </Subsection>
              <Note>
                After you save with Discord turned on, OpenAlgo checks the bot permissions by
                itself. No message is sent until they are verified.
              </Note>
              {stale && <Failure>Settings changed elsewhere. Refresh before you save.</Failure>}
              <Actions>
                <Button type="submit" disabled={busy || uncertain || stale || !available}>
                  Save Discord settings
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  disabled={busy}
                  onClick={() => {
                    setDraft(null)
                    setRevision(null)
                    setToken('')
                  }}
                >
                  Cancel
                </Button>
              </Actions>
            </form>
          )}

          <Subsection title="Messages">
            {counts.length ? (
              <DetailList rows={counts.map(([key, value]) => [codeLabel(key), quantity(value)])} />
            ) : (
              <Empty>No messages have been queued.</Empty>
            )}
            <DataTable
              label="Recent notification attempts"
              empty="No recent attempts."
              rows={query.data?.health?.attempts ?? []}
              rowKey={(row) => `${row.delivery_id}:${row.attempt}`}
              columns={[
                { header: 'Time (IST)', cell: (row) => <When at={row.at} seconds /> },
                { header: 'Result', cell: (row) => codeLabel(row.result.outcome) },
                { header: 'Detail', wrap: true, cell: (row) => codeLabel(row.result.code) },
                { header: 'Attempt', numeric: true, cell: (row) => quantity(row.attempt) },
              ]}
            />
          </Subsection>
          {reportCounts.length > 0 && (
            <Subsection title="Reports sent privately">
              <DetailList
                rows={reportCounts.map(([key, value]) => [codeLabel(key), quantity(value)])}
              />
            </Subsection>
          )}

          <Subsection
            title="Failed and unconfirmed messages"
            note="Only a Discord message that definitely failed can be sent again. An unconfirmed one is held so it is never sent twice."
            actions={
              <Actions>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={failures.isFetching || busy}
                  onClick={() => {
                    setFailureBefore(null)
                    void failures.refetch()
                  }}
                >
                  Newest
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={
                    !failures.data?.next_before || failures.isFetching || failures.isError || busy
                  }
                  onClick={() => setFailureBefore(failures.data?.next_before ?? null)}
                >
                  Older
                </Button>
              </Actions>
            }
          >
            {failures.isError ? (
              <Failure>
                Failed messages could not be loaded, so none can be sent again. Refresh Discord
                status.
              </Failure>
            ) : (
              <DataTable
                label="Failed and unconfirmed messages"
                empty="No failed messages."
                rows={failures.data?.items ?? []}
                rowKey={(row) => row.id}
                columns={[
                  { header: 'Message', cell: (row) => `Message ${row.id}` },
                  { header: 'Channel', cell: (row) => destinationLabel(row.destination) },
                  { header: 'Status', cell: (row) => <StatusBadge status={row.status} /> },
                  {
                    header: 'Reason',
                    wrap: true,
                    cell: (row) =>
                      row.last_result ? codeLabel(row.last_result.code) : 'Not recorded',
                  },
                  { header: 'Attempts', numeric: true, cell: (row) => quantity(row.attempts) },
                  {
                    header: 'Send again',
                    hideHeader: true,
                    cell: (row) =>
                      row.status === 'DEAD' && row.destination !== 'email_fallback' ? (
                        <Button
                          variant="outline"
                          size="sm"
                          aria-label={`Send message ${row.id} again`}
                          disabled={
                            busy ||
                            uncertain ||
                            failures.isFetching ||
                            !settings?.verified ||
                            !!draft
                          }
                          onClick={() => replay.mutate({ id: row.id, attempts: row.attempts })}
                        >
                          Send again
                        </Button>
                      ) : (
                        ''
                      ),
                  },
                ]}
              />
            )}
          </Subsection>
          <Subsection title="Critical incidents still open">
            {incidents.length ? (
              <ul className="list-disc space-y-1 pl-5 text-sm">
                {incidents.map((row) => (
                  <li key={row.id}>
                    {codeLabel(row.code)} in {codeLabel(row.mode)},{' '}
                    {codeLabel(row.status).toLowerCase()}
                  </li>
                ))}
              </ul>
            ) : (
              <Empty>No critical incident is open.</Empty>
            )}
          </Subsection>
        </>
      )}
    </Section>
  )
}
