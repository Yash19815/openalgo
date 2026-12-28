import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  type ExperimentSummary,
  inspectExperiment,
  niftyKeys,
  type RecordingList,
  readNifty,
} from './api'
import { ExecutionComparison } from './ExecutionComparison'
import { experimentName } from './ExperimentsPanel'
import { amount, istInstant, quantity } from './format'
import { codeLabel } from './labels'
import {
  Actions,
  Choice,
  DataTable,
  DetailList,
  Failure,
  Field,
  Fields,
  Loading,
  Note,
  Reasons,
  Section,
  Status,
  Subsection,
  When,
} from './parts'
import { ResearchOperations } from './ResearchOperations'

interface Inspection {
  sha256: string
  result: {
    fidelity: string
    samples: number
    split_counts: Record<string, number>
    full_execution_refused: string[]
    variants: { name: string; status: string }[]
  }
}
interface ReplayPage {
  execution_eligible: false
  next_after: number
  items: {
    sequence: number
    available_at: string
    source_time: string
    kind?: 'QUOTE' | 'FRAME' | 'LEDGER'
    payload: { token: string; bid: string | null; ask: string | null }
  }[]
}

const isQuote = (item: ReplayPage['items'][number]) => !item.kind || item.kind === 'QUOTE'

export function ReplayPanel() {
  const [id, setId] = useState('')
  const [clock, setClock] = useState('')
  const [request, setRequest] = useState<{ id: string; clock: string; after: number } | null>(null)
  const experiments = useQuery({
    queryKey: [...niftyKeys.all, 'research/experiments'],
    queryFn: () => readNifty<{ items: ExperimentSummary[] }>('research/experiments'),
    retry: false,
  })
  const inspection = useQuery({
    queryKey: [...niftyKeys.all, 'inspection', id],
    queryFn: () => readNifty<Inspection | null>(`research/experiments/${id}/inspection`),
    enabled: !!id,
    retry: false,
  })
  const create = useMutation({
    mutationFn: () => inspectExperiment(id),
    retry: false,
    onSuccess: () => inspection.refetch(),
  })
  const page = useQuery({
    queryKey: [...niftyKeys.all, 'replay', request],
    enabled: request !== null,
    queryFn: () =>
      readNifty<ReplayPage>(
        `research/experiments/${request?.id}/replay?${new URLSearchParams({ as_of: request?.clock ?? '', after: String(request?.after ?? 0) })}`
      ),
    retry: false,
  })
  // The strategy's own recordings name each instrument; a quote carries only its token.
  const recordings = useQuery({
    queryKey: [...niftyKeys.all, 'research/recordings'],
    queryFn: () => readNifty<RecordingList>('research/recordings'),
    enabled: request !== null,
    retry: false,
  })
  const symbols = new Map(
    (recordings.data?.items ?? []).flatMap((row) =>
      (row.capture?.scope?.instruments ?? []).map((item) => [item.token, item.symbol] as const)
    )
  )
  const at = istInstant(clock)
  const current =
    request?.id === id && request?.clock === at && !page.isError ? page.data : undefined
  const bundle = experiments.data?.items.find((item) => item.id === id)?.execution_bundle === true
  return (
    <>
      <ResearchOperations />
      <Section
        title="Replay a recording"
        description="Shows recorded data in the order it arrived. Profit and loss appear only when a recording holds everything the strategy needs."
      >
        <Fields>
          <Field id="nifty-replay-experiment" label="Experiment">
            <Choice
              id="nifty-replay-experiment"
              value={id}
              placeholder="Choose an experiment"
              disabled={experiments.isError || experiments.isPending}
              options={
                experiments.isError
                  ? []
                  : (experiments.data?.items ?? []).map((item) => [item.id, experimentName(item)])
              }
              onChange={(next) => {
                setId(next)
                setRequest(null)
                create.reset()
              }}
            />
          </Field>
        </Fields>
        {experiments.isPending && <Loading label="Loading experiments" rows={1} />}
        {experiments.isError && (
          <Failure onRetry={() => experiments.refetch()}>Experiment list unavailable.</Failure>
        )}
        {id && <ExecutionComparison key={id} id={id} />}
        {id && bundle && (
          <Note>
            This experiment covers several recordings. To step through quotes, choose an experiment
            made from a single recording.
          </Note>
        )}
        {id && !bundle && (
          <>
            <Subsection
              title="What the recording holds"
              actions={
                <Button
                  variant="outline"
                  size="sm"
                  disabled={create.isPending || create.isError || experiments.isError}
                  onClick={() => create.mutate()}
                >
                  Check recorded data
                </Button>
              }
            >
              {create.isError && (
                <Failure>
                  The check may or may not have finished. Choose the experiment again to see any
                  saved result.
                </Failure>
              )}
              {inspection.isError && (
                <Failure>The saved check is unavailable or did not pass its data check.</Failure>
              )}
              {!inspection.isError && inspection.data && (
                <>
                  <DetailList
                    rows={[
                      ['Quotes recorded', quantity(inspection.data.result.samples)],
                      ...Object.entries(inspection.data.result.split_counts).map(
                        ([split, count]): [string, string] => [
                          `Quotes in ${codeLabel(split).toLowerCase()} period`,
                          quantity(count),
                        ]
                      ),
                    ]}
                  />
                  <Note>
                    Profit and loss cannot be worked out from this recording. It is missing:
                  </Note>
                  <Reasons
                    codes={inspection.data.result.full_execution_refused}
                    label="Missing from the recording"
                    empty="Nothing is missing."
                  />
                </>
              )}
            </Subsection>
            <Subsection
              title="Step through quotes"
              note="Quotes only. Nothing here is an order, a fill or a return."
            >
              <Fields>
                <Field id="nifty-replay-clock" label="Show data received up to (IST)">
                  <Input
                    id="nifty-replay-clock"
                    type="datetime-local"
                    step={1}
                    value={clock}
                    onChange={(event) => {
                      setClock(event.target.value)
                      setRequest(null)
                    }}
                  />
                </Field>
              </Fields>
              <Actions>
                <Button
                  variant="outline"
                  disabled={!at || page.isFetching || experiments.isError}
                  onClick={() => at && setRequest({ id, clock: at, after: 0 })}
                >
                  Show quotes
                </Button>
                {current && (
                  <Button
                    variant="outline"
                    disabled={!current.items.length || page.isFetching}
                    onClick={() => at && setRequest({ id, clock: at, after: current.next_after })}
                  >
                    Next quotes
                  </Button>
                )}
              </Actions>
              {page.isFetching && <Status>Reading recorded data...</Status>}
              {page.isError && (
                <Failure>
                  The recorded data could not be shown. Choose a time inside the recording.
                </Failure>
              )}
              {current && (
                <DataTable
                  label="Recorded quotes"
                  empty="Nothing more was recorded by this time."
                  rows={current.items}
                  rowKey={(item) => item.sequence}
                  columns={[
                    {
                      header: 'Received (IST)',
                      cell: (item) => <When at={item.available_at} seconds />,
                    },
                    {
                      header: 'Exchange time (IST)',
                      cell: (item) => <When at={item.source_time} seconds />,
                    },
                    { header: 'Record', cell: (item) => codeLabel(item.kind ?? 'QUOTE') },
                    {
                      header: 'Instrument',
                      cell: (item) =>
                        isQuote(item)
                          ? (symbols.get(item.payload.token) ?? `Token ${item.payload.token}`)
                          : 'Not applicable',
                    },
                    {
                      header: 'Bid (₹)',
                      numeric: true,
                      cell: (item) =>
                        isQuote(item) ? amount(item.payload.bid, 'No bid') : 'Not applicable',
                    },
                    {
                      header: 'Ask (₹)',
                      numeric: true,
                      cell: (item) =>
                        isQuote(item) ? amount(item.payload.ask, 'No ask') : 'Not applicable',
                    },
                  ]}
                />
              )}
            </Subsection>
          </>
        )}
      </Section>
    </>
  )
}
