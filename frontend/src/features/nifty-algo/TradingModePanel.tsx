import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Lock } from 'lucide-react'
import { useState } from 'react'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { niftyKeys, readNifty, requestMode, type TradingMode } from './api'
import { describeError, type NiftyApiError } from './errors'
import { dateTime, quantity } from './format'
import { codeLabel } from './labels'
import {
  Actions,
  Check,
  DetailList,
  Empty,
  Failure,
  Loading,
  Note,
  Reasons,
  Section,
  Status,
  Subsection,
} from './parts'

const modeKey = [...niftyKeys.all, 'mode'] as const

const KEY_SOURCES: Record<string, string> = {
  env: 'Settings file on the server',
  saved: 'Broker Configuration page',
}

/** Only these masked fields are rendered; anything else in the payload is ignored. */
function BrokerStatusView({ broker }: { broker: TradingMode['broker'] }) {
  if (!broker.available)
    return (
      <Empty>{`Broker status is unavailable${broker.code ? `: ${codeLabel(broker.code)}` : ''}.`}</Empty>
    )
  const saved = (value: boolean) => (value ? 'Saved' : 'Not saved')
  return (
    <DetailList
      rows={[
        ['Broker', broker.broker_name ?? broker.broker ?? 'Not configured'],
        [
          'Broker session',
          broker.revoked ? 'Signed out' : broker.session_current ? 'Current' : 'Expired',
        ],
        ['Broker sign-in', broker.auth_token_present ? 'Signed in' : 'Not signed in'],
        ['Market feed sign-in', broker.feed_token_present ? 'Signed in' : 'Not signed in'],
        ['Broker API key', saved(broker.api_key_configured)],
        ['Broker API secret', saved(broker.api_secret_configured)],
        [
          'Broker keys kept in',
          broker.key_source
            ? (KEY_SOURCES[broker.key_source] ?? codeLabel(broker.key_source))
            : 'Not saved yet',
        ],
        ['OpenAlgo API key', broker.openalgo_api_key_configured ? 'Created' : 'Not created'],
      ]}
    />
  )
}

export function TradingModePanel() {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: modeKey,
    queryFn: () => readNifty<TradingMode>('mode'),
    refetchInterval: 30_000,
  })
  const [acknowledged, setAcknowledged] = useState(false)
  const [failure, setFailure] = useState<NiftyApiError | null>(null)
  const [notice, setNotice] = useState('')
  const change = useMutation({
    mutationFn: requestMode,
    onMutate: () => {
      setFailure(null)
      setNotice('')
    },
    onSuccess: (data) => {
      setAcknowledged(false)
      setNotice(
        (data as TradingMode & { changed?: boolean }).changed
          ? `Mode is now ${codeLabel(data.mode)}.`
          : `Mode is still ${codeLabel(data.mode)}.`
      )
      queryClient.invalidateQueries({ queryKey: niftyKeys.all })
    },
    onError: (error) => {
      const detail = describeError(error)
      setFailure(detail)
      if (detail.code === 'REVISION_CONFLICT') {
        setAcknowledged(false)
        queryClient.invalidateQueries({ queryKey: modeKey })
      }
    },
  })
  const data = query.data
  const last = data?.history?.at(-1)
  return (
    <Section
      title="Trading mode"
      description={data?.broker ? `Current mode: ${codeLabel(data.mode)}.` : undefined}
    >
      {query.isPending ? (
        <Loading label="Loading trading mode" />
      ) : query.error ? (
        <Failure error={query.error} onRetry={() => query.refetch()} />
      ) : !data?.broker ? (
        <Empty>Trading mode is not available yet.</Empty>
      ) : (
        <>
          <Alert>
            <Lock className="h-4 w-4" aria-hidden />
            <AlertDescription>
              Live trading is not available in this release. Every Live request is refused and
              entries stay in the sandbox.
            </AlertDescription>
          </Alert>
          <Subsection title="Broker status">
            <BrokerStatusView broker={data.broker} />
          </Subsection>
          <Subsection
            title="What Live still needs"
            note={`${quantity(data.exposure.positions)} open positions and ${quantity(data.exposure.pending_orders)} pending orders now.`}
          >
            <Reasons
              codes={data.readiness}
              label="Live requirements not met"
              empty="Nothing is outstanding."
            />
          </Subsection>
          <Check
            id="nifty-live-ack"
            label="I understand Live mode would place real broker orders with real money."
            checked={acknowledged}
            onChange={setAcknowledged}
          />
          <Actions>
            <Button
              variant="outline"
              disabled={change.isPending || !acknowledged || data.mode === 'LIVE'}
              onClick={() => change.mutate({ mode: 'LIVE', revision: data.revision, acknowledged })}
            >
              Request Live
            </Button>
            {data.mode !== 'PAPER' && (
              <Button
                disabled={change.isPending}
                onClick={() => change.mutate({ mode: 'PAPER', revision: data.revision })}
              >
                Switch to Sandbox
              </Button>
            )}
          </Actions>
          {failure &&
            (failure.code === 'REVISION_CONFLICT' ? (
              <Failure>
                The trading mode changed elsewhere. The latest state is shown now. Review it and try
                again.
              </Failure>
            ) : (
              <Failure>
                <p>{failure.message}</p>
                {failure.reasons.length > 0 && (
                  <Reasons codes={failure.reasons} label="Refusal reasons" empty="" />
                )}
              </Failure>
            ))}
          {notice && <Status>{notice}</Status>}
          {last && (
            <Note>
              Last changed from {codeLabel(last.previous)} to {codeLabel(last.new)} on{' '}
              {dateTime(last.at)} IST.
            </Note>
          )}
        </>
      )}
    </Section>
  )
}
