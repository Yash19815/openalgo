import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  acknowledgeSafetyIncident,
  niftyKeys,
  readNifty,
  resolveSafetyIncident,
  type SafetyStatus,
} from './api'
import { codeLabel } from './labels'
import {
  Empty,
  Failure,
  Loading,
  Note,
  Reasons,
  Section,
  Status,
  StatusBadge,
  Subsection,
  When,
} from './parts'

export function SafetyCenterPanel() {
  const client = useQueryClient()
  const reviewControl = useRef<HTMLButtonElement | null>(null)
  const introduction = useRef<HTMLParagraphElement | null>(null)
  const [confirmation, setConfirmation] = useState<{
    id: number
    revision: number
    state_revision: number
  } | null>(null)
  const query = useQuery({
    queryKey: [...niftyKeys.all, 'safety'],
    queryFn: () => readNifty<SafetyStatus>('safety'),
    refetchInterval: 15_000,
  })
  const acknowledge = useMutation({
    mutationFn: acknowledgeSafetyIncident,
    onSettled: () => client.invalidateQueries({ queryKey: niftyKeys.all }),
  })
  const resolution = useMutation({
    mutationFn: resolveSafetyIncident,
    onSuccess: () => setConfirmation(null),
    onSettled: () => client.invalidateQueries({ queryKey: niftyKeys.all }),
  })
  const busy = acknowledge.isPending || resolution.isPending
  return (
    <Section
      title="Safety incidents"
      description="A critical incident blocks new entries. Protective exits keep running."
      actions={
        query.data && Array.isArray(query.data.incidents) ? (
          <StatusBadge
            status={query.data.entry_blocked ? 'New entries blocked' : 'Entries not blocked'}
            tone={query.data.entry_blocked ? 'destructive' : 'secondary'}
          />
        ) : undefined
      }
    >
      <p
        ref={introduction}
        tabIndex={-1}
        className="max-w-prose text-sm text-muted-foreground outline-none"
      >
        Acknowledging an incident does not resolve it or start entries again. After it is resolved,
        entries stay paused until you start them.
      </p>
      {query.isPending ? (
        <Loading label="Loading safety incidents" />
      ) : query.error ? (
        <Failure error={query.error} onRetry={() => query.refetch()} />
      ) : !query.data || !Array.isArray(query.data.incidents) ? (
        <Failure onRetry={() => query.refetch()} retrying={query.isFetching}>
          Safety state unavailable. Reload it before you take any action.
        </Failure>
      ) : (
        <>
          {query.data.reasons.length > 0 && (
            <Subsection title="Why entries are blocked">
              <Reasons codes={query.data.reasons} label="Safety hold reasons" empty="" />
            </Subsection>
          )}
          {acknowledge.isPending && <Status>Saving acknowledgement...</Status>}
          {acknowledge.error && <Failure error={acknowledge.error} />}
          {resolution.isPending && !confirmation && <Status>Checking recovery...</Status>}
          {resolution.error && !confirmation && <Failure error={resolution.error} />}
          {query.data.incidents.length === 0 ? (
            <Empty>No safety incidents recorded.</Empty>
          ) : (
            <ul aria-label="Safety incidents" className="divide-y rounded-md border">
              {query.data.incidents.map((incident) => (
                <li
                  key={incident.id}
                  className="flex flex-wrap items-center justify-between gap-3 p-3"
                >
                  <div className="min-w-0 space-y-1">
                    <h3 className="text-sm font-medium">{codeLabel(incident.code)}</h3>
                    <Note>
                      {codeLabel(incident.severity)} in {codeLabel(incident.mode)}, raised{' '}
                      <When at={incident.created_at} /> IST. Incident {incident.id}.
                    </Note>
                  </div>
                  <div className="flex items-center gap-3">
                    <StatusBadge
                      status={incident.status}
                      tone={incident.status === 'OPEN' ? 'destructive' : 'secondary'}
                    />
                    {incident.status === 'OPEN' && (
                      <Button
                        variant="outline"
                        size="sm"
                        aria-label={`Acknowledge incident ${incident.id}`}
                        disabled={busy || query.isFetching}
                        onClick={() =>
                          acknowledge.mutate({ id: incident.id, revision: incident.revision })
                        }
                      >
                        Acknowledge
                      </Button>
                    )}
                    {incident.status === 'ACKNOWLEDGED' &&
                      incident.mode === 'PAPER' &&
                      ['STALE_DATA', 'MARKET_DATA_DISCONNECTED', 'RECONCILIATION_BLOCKED'].includes(
                        incident.code
                      ) &&
                      query.data.recovery_available &&
                      typeof query.data.state_revision === 'number' && (
                        <Button
                          variant="outline"
                          size="sm"
                          aria-label={`Review resolution for incident ${incident.id}`}
                          disabled={busy || query.isFetching}
                          onClick={(event) => {
                            reviewControl.current = event.currentTarget
                            resolution.reset()
                            setConfirmation({
                              id: incident.id,
                              revision: incident.revision,
                              state_revision: query.data.state_revision as number,
                            })
                          }}
                        >
                          Review resolution
                        </Button>
                      )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      <Dialog
        open={confirmation !== null}
        onOpenChange={(open) => {
          if (!open && !resolution.isPending) setConfirmation(null)
        }}
      >
        <DialogContent
          showCloseButton={!resolution.isPending}
          onCloseAutoFocus={(event) => {
            event.preventDefault()
            const target =
              !resolution.isSuccess && reviewControl.current?.isConnected
                ? reviewControl.current
                : introduction.current
            target?.focus()
          }}
        >
          <DialogHeader>
            <DialogTitle>Resolve incident {confirmation?.id}?</DialogTitle>
            <DialogDescription>
              Trading stays paused. OpenAlgo first checks that market data, the sandbox account and
              position protection are healthy again. The kill switch and other incidents are not
              changed.
            </DialogDescription>
          </DialogHeader>
          {resolution.error && <Failure error={resolution.error} />}
          {resolution.isPending && <Status>Checking recovery. Trading stays paused.</Status>}
          <DialogFooter>
            <Button
              variant="outline"
              disabled={resolution.isPending}
              onClick={() => setConfirmation(null)}
            >
              Cancel
            </Button>
            <Button
              disabled={busy || query.isFetching || !!query.error || !confirmation}
              onClick={() => {
                if (confirmation) resolution.mutate(confirmation)
              }}
            >
              Resolve incident
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Section>
  )
}
