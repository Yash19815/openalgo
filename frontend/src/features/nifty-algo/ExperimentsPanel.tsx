import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  type DataRecord,
  defineExperiment,
  type ExperimentDefinition,
  type ExperimentRequest,
  type ExperimentSummary,
  niftyKeys,
  type RecordingList,
  type ResearchRecording,
  readNifty,
} from './api'
import { dateTimeSeconds, istInstant, madeAt, quantity } from './format'
import { settingRows } from './KeySettings'
import { codeLabel } from './labels'
import {
  Check,
  Choice,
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
  Subsection,
  When,
} from './parts'

const recordingKey = [...niftyKeys.all, 'research/recordings']
const experimentKey = [...niftyKeys.all, 'research/experiments']

const recordingName = (row: { id: string; starts_at?: string }) =>
  madeAt('Recording', row.id, row.starts_at)
export const experimentName = (row: { id: string; created_at?: string }) =>
  madeAt('Experiment', row.id, row.created_at)

interface Frozen {
  configuration?: DataRecord
  dataset?: { id?: string; starts_at?: string; count?: number; recordings?: Recorded[] }
  splits?: { kind: string; start: string; end: string }[]
}
interface Recorded {
  id: string
  starts_at?: string
  count?: number
}

/** What a saved experiment fixed: the recordings, the periods and the settings. */
function Definition({ definition }: { definition: ExperimentDefinition }) {
  const { configuration, dataset, splits = [] } = definition.snapshot as unknown as Frozen
  const recordings = dataset?.recordings ?? (dataset?.id ? [dataset as Recorded] : [])
  return (
    <Subsection
      title={experimentName(definition)}
      note="Saved, not run. No profit or loss was worked out and no active settings changed."
    >
      <DetailList
        rows={recordings.map((row) => [
          recordingName(row),
          row.count === undefined ? 'Unavailable' : `${quantity(row.count)} observations`,
        ])}
      />
      <DataTable
        label="Experiment periods"
        empty="No periods were recorded."
        rows={splits}
        rowKey={(row) => row.kind}
        columns={[
          { header: 'Period', cell: (row) => codeLabel(row.kind) },
          { header: 'From (IST)', cell: (row) => <When at={row.start} seconds /> },
          { header: 'To, not included (IST)', cell: (row) => <When at={row.end} seconds /> },
        ]}
      />
      {configuration && (
        <details className="text-sm">
          <summary className="cursor-pointer font-medium">Settings used</summary>
          <div className="mt-3">
            <DetailList rows={settingRows(configuration)} />
          </div>
        </details>
      )}
    </Subsection>
  )
}

export function ExperimentsPanel() {
  const client = useQueryClient()
  const [source, setSource] = useState<ResearchRecording | null>(null)
  const [train, setTrain] = useState('')
  const [validation, setValidation] = useState('')
  const [adx, setAdx] = useState('')
  const [atr, setAtr] = useState('')
  const [factor, setFactor] = useState('')
  const [consent, setConsent] = useState(false)
  const [detailId, setDetailId] = useState<string | null>(null)
  const sources = useQuery({
    queryKey: recordingKey,
    queryFn: () => readNifty<RecordingList>('research/recordings'),
    refetchInterval: 15_000,
    retry: false,
  })
  const listing = useQuery({
    queryKey: experimentKey,
    queryFn: () => readNifty<{ items: ExperimentSummary[] }>('research/experiments'),
    refetchInterval: 15_000,
    retry: false,
  })
  const detailPath = `research/experiments/${encodeURIComponent(detailId ?? '')}`
  const detail = useQuery({
    queryKey: [...niftyKeys.all, detailPath],
    queryFn: () => readNifty<ExperimentDefinition>(detailPath),
    enabled: detailId !== null,
    retry: false,
  })
  const creation = useMutation({
    mutationFn: defineExperiment,
    retry: false,
    onSuccess: async (result) => {
      setConsent(false)
      setDetailId(result.id)
      await client.invalidateQueries({ queryKey: experimentKey })
    },
  })
  const recordings =
    !sources.isError && Array.isArray(sources.data?.items) ? sources.data.items : null
  const experiments =
    !listing.isError && Array.isArray(listing.data?.items) ? listing.data.items : null
  const choices = recordings?.filter((item) => item.status === 'SEALED' && item.count > 0) ?? []
  const current = choices.find((item) => item.id === source?.id)
  const changed =
    source !== null &&
    (!current ||
      current.count !== source.count ||
      current.content_sha256 !== source.content_sha256 ||
      current.starts_at !== source.starts_at ||
      current.ends_at !== source.ends_at ||
      current.sealed_at !== source.sealed_at ||
      current.configuration_id !== source.configuration_id)
  const trainTime = Date.parse(istInstant(train) ?? '')
  const validationTime = Date.parse(istInstant(validation) ?? '')
  const end = Math.min(Date.parse(source?.ends_at ?? ''), Date.parse(source?.sealed_at ?? ''))
  const splitsValid =
    !!source &&
    Date.parse(source.starts_at) < trainTime &&
    trainTime < validationTime &&
    validationTime < end
  const settingsValid =
    (factor === '' ||
      (Number.isFinite(Number(factor)) && Number(factor) > 0 && Number(factor) <= 10)) &&
    (adx === '' || (Number.isFinite(Number(adx)) && Number(adx) >= 0 && Number(adx) <= 100)) &&
    (atr === '' || (Number.isInteger(Number(atr)) && Number(atr) >= 2 && Number(atr) <= 100))
  const refreshing =
    sources.isFetching || listing.isFetching || (detailId !== null && detail.isFetching)
  const busy = creation.isPending
  const canDefine =
    !!source &&
    !!recordings &&
    !!experiments &&
    experiments.length < 50 &&
    !changed &&
    splitsValid &&
    settingsValid &&
    consent &&
    !busy &&
    !creation.isError
  const inspected = !detail.isError && detail.data?.id === detailId ? detail.data : null

  async function refresh() {
    const results = await Promise.all([
      sources.refetch(),
      listing.refetch(),
      ...(detailId ? [detail.refetch()] : []),
    ])
    if (results.every((result) => !result.isError)) creation.reset()
  }

  return (
    <Section
      title="Experiments"
      description="An experiment fixes a sealed recording, its periods and the settings to test. Saving one does not run it or change the settings the strategy trades with."
      actions={
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={busy || refreshing}
          onClick={refresh}
        >
          Refresh experiments
        </Button>
      }
    >
      <form
        className="space-y-6 rounded-md border p-4"
        aria-label="New experiment definition"
        aria-busy={busy}
        onSubmit={(event) => {
          event.preventDefault()
          if (!canDefine || !source) return
          const configuration_overrides: ExperimentRequest['configuration_overrides'] = {}
          if (adx !== '') configuration_overrides.adx_min = Number(adx)
          if (atr !== '') configuration_overrides.atr_period = Number(atr)
          if (factor !== '') configuration_overrides.atr_multiplier = Number(factor)
          creation.mutate({
            recording_id: source.id,
            expected_count: source.count,
            expected_sha256: source.content_sha256,
            train_end: new Date(trainTime).toISOString(),
            validation_end: new Date(validationTime).toISOString(),
            configuration_overrides,
          })
        }}
      >
        <Fields>
          <Field id="nifty-experiment-source" label="Sealed recording">
            <Choice
              id="nifty-experiment-source"
              value={source?.id ?? ''}
              placeholder="Choose a recording"
              disabled={busy || !recordings || !choices.length}
              options={choices.map((item) => [
                item.id,
                `${recordingName(item)}, ${quantity(item.count)} observations`,
              ])}
              onChange={(id) => {
                setSource(choices.find((item) => item.id === id) ?? null)
                setConsent(false)
              }}
            />
          </Field>
        </Fields>
        {sources.isPending ? (
          <Loading label="Loading recordings" rows={1} />
        ) : !recordings ? (
          <Failure>Recordings unavailable. Refresh before you save an experiment.</Failure>
        ) : !choices.length ? (
          <Empty>No sealed recordings with saved observations. Seal a recording first.</Empty>
        ) : null}
        <Subsection
          title="Periods"
          note={
            source
              ? `Training begins at ${dateTimeSeconds(source.starts_at)} and the test period ends at ${
                  Number.isFinite(end)
                    ? dateTimeSeconds(new Date(end).toISOString())
                    : 'Unavailable'
                } (IST).`
              : 'Training begins with the recording. Validation follows it, and the test period runs to the end of the recording.'
          }
        >
          <Fields>
            {(
              [
                ['nifty-experiment-train', 'Training end (IST)', train, setTrain],
                ['nifty-experiment-validation', 'Validation end (IST)', validation, setValidation],
              ] as const
            ).map(([id, label, value, change]) => (
              <Field key={id} id={id} label={label}>
                <Input
                  id={id}
                  type="datetime-local"
                  step={1}
                  required
                  aria-invalid={train !== '' && validation !== '' && !splitsValid}
                  value={value}
                  disabled={busy}
                  onChange={(event) => change(event.target.value)}
                />
              </Field>
            ))}
          </Fields>
          {source && train !== '' && validation !== '' && !splitsValid && (
            <p className="text-xs text-destructive">
              The training end must come first, and both must fall inside the recording.
            </p>
          )}
        </Subsection>
        <Subsection
          title="Settings to test"
          note="Leave a box empty to use the value the recording was made with."
        >
          <Fields>
            {(
              [
                ['nifty-experiment-adx', 'Minimum ADX', 0, 100, 'any', adx, setAdx],
                ['nifty-experiment-atr', 'SuperTrend length', 2, 100, 1, atr, setAtr],
                ['nifty-experiment-factor', 'SuperTrend factor', 0, 10, 'any', factor, setFactor],
              ] as const
            ).map(([id, label, min, max, step, value, change]) => (
              <Field
                key={id}
                id={id}
                label={label}
                help={min === 0 && max === 10 ? 'Above 0, up to 10.' : `From ${min} to ${max}.`}
              >
                <Input
                  id={id}
                  type="number"
                  min={min}
                  max={max}
                  step={step}
                  placeholder="As recorded"
                  aria-describedby={`${id}-help`}
                  aria-invalid={!settingsValid}
                  value={value}
                  disabled={busy}
                  onChange={(event) => change(event.target.value)}
                />
              </Field>
            ))}
          </Fields>
        </Subsection>
        <Check
          id="nifty-experiment-consent"
          label="I understand this only saves the experiment. It does not run a backtest or place orders, and it cannot be edited later."
          checked={consent}
          disabled={busy}
          onChange={setConsent}
        />
        <Button type="submit" disabled={!canDefine}>
          {busy ? 'Saving...' : 'Save experiment'}
        </Button>
        {changed && <Failure>Selected recording changed. Choose it again before you save.</Failure>}
        {creation.isSuccess && <Status>Experiment saved. No active settings changed.</Status>}
        {creation.isError && (
          <Failure>
            The experiment may already be saved. Refresh experiments and check the list before you
            try again.
          </Failure>
        )}
      </form>
      <Subsection title="Saved experiments">
        {listing.isPending ? (
          <Loading label="Loading experiments" />
        ) : !experiments ? (
          <Failure>Experiment list unavailable. Refresh before you save an experiment.</Failure>
        ) : (
          <>
            {experiments.length >= 50 && (
              <Note>You have saved 50 experiments, which is the most allowed.</Note>
            )}
            <DataTable<ExperimentSummary>
              label="Saved experiments"
              empty="No experiments saved yet."
              rows={experiments}
              rowKey={(row) => row.id}
              selected={(row) => row.id === detailId}
              columns={[
                { header: 'Experiment (IST)', cell: experimentName },
                {
                  header: 'Type',
                  cell: (row) => (row.execution_bundle ? 'Rule comparison' : 'Single recording'),
                },
                {
                  header: 'View',
                  hideHeader: true,
                  cell: (row) => (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      disabled={busy}
                      aria-label={`View ${experimentName(row)}`}
                      onClick={() => setDetailId(row.id)}
                    >
                      View
                    </Button>
                  ),
                },
              ]}
            />
          </>
        )}
      </Subsection>
      {detailId &&
        (detail.isPending ? (
          <Loading label="Loading experiment" />
        ) : !inspected ? (
          <Failure>
            This experiment is unavailable or did not pass its data check. Refresh before you use
            it.
          </Failure>
        ) : (
          <Definition definition={inspected} />
        ))}
    </Section>
  )
}
