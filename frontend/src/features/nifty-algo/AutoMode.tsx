import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { type AutoModeState, niftyKeys, readNifty, saveAutoMode } from './api'
import { dateTime } from './format'
import { reasonLabel } from './labels'
import { Failure, Loading, Note } from './parts'

const autoModeKey = [...niftyKeys.all, 'auto-mode'] as const

/** Some wordings are whole sentences and some are phrases; the line ends in one full stop. */
const because = (lead: string, reason: string) =>
  `${lead}: ${reasonLabel(reason).replace(/\.$/, '')}.`

function today({ code, reason, at }: AutoModeState['status']): string {
  switch (code) {
    case 'OFF':
      return reason ? because('Off', reason) : 'Off.'
    case 'WAITING_OPEN':
      return 'Waiting for 09:15.'
    case 'WAITING_CHECKS':
      return reason ? because('Waiting for checks', reason) : 'Waiting for checks.'
    case 'STARTED':
      return `Started at ${dateTime(at)}.`
    case 'STOPPED':
      return `Stopped at ${dateTime(at)}.`
    case 'NOT_TODAY':
      return reason ? because('Not starting today', reason) : 'Not starting today.'
  }
}

/** Lets the server start and stop the strategy by itself. The page only shows and sets it. */
export function AutoMode() {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: autoModeKey,
    queryFn: () => readNifty<AutoModeState>('auto-mode'),
    refetchInterval: 5_000,
  })
  const change = useMutation({
    mutationFn: saveAutoMode,
    // After a refusal too: the switch must show what is saved, not what was asked.
    onSettled: () => queryClient.invalidateQueries({ queryKey: niftyKeys.all }),
  })
  const data = query.data
  return (
    <div className="space-y-2 rounded-md border p-3 lg:max-w-md">
      {data?.status ? (
        <>
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="nifty-auto-mode">Auto mode</Label>
            <Switch
              id="nifty-auto-mode"
              checked={data.enabled}
              disabled={change.isPending}
              onCheckedChange={(enabled) => change.mutate({ enabled, revision: data.revision })}
            />
          </div>
          <output aria-label="Auto mode today" className="block text-sm">
            {today(data.status)}
          </output>
        </>
      ) : query.isPending ? (
        <Loading label="Loading Auto mode" rows={1} />
      ) : null}
      {query.error && <Failure error={query.error} onRetry={() => query.refetch()} />}
      {change.error && <Failure error={change.error} />}
      <Note className="text-xs">
        Starts entries by itself on each trading day and stops the strategy when the day's trading
        is over. OpenAlgo must be running and your broker must be logged in. Turning it off does not
        pause a running strategy or touch a position. It only stops future automatic starts and
        stops.
      </Note>
    </div>
  )
}
