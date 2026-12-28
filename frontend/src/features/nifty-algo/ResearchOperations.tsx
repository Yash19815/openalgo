import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  type DataRecord,
  defineExecutionComparison,
  niftyKeys,
  type RecordingList,
  type ResearchRecording,
  readNifty,
  recordingRetention,
} from './api'
import { istInstant, madeAt, quantity } from './format'
import { ResearchSettings, researchSettingsValid } from './KeySettings'
import {
  Actions,
  Check,
  DataTable,
  Empty,
  Failure,
  Field,
  Fields,
  Section,
  Status,
  StatusBadge,
  Subsection,
} from './parts'

const name = (row: ResearchRecording) => madeAt('Recording', row.id, row.starts_at)

export function ResearchOperations() {
  const cache = useQueryClient()
  const [pinned, setPinned] = useState<ResearchRecording[]>([])
  const [train, setTrain] = useState('')
  const [validation, setValidation] = useState('')
  const [configuration, setConfiguration] = useState<DataRecord | null>(null)
  const [approve, setApprove] = useState(false)
  const recordings = useQuery({
    queryKey: [...niftyKeys.all, 'research/recordings'],
    queryFn: () => readNifty<RecordingList>('research/recordings'),
    retry: false,
  })
  const archives = useQuery({
    queryKey: [...niftyKeys.all, 'research/recordings/archives'],
    queryFn: () => readNifty<{ items: ResearchRecording[] }>('research/recordings/archives'),
    retry: false,
  })
  const choices =
    !recordings.isError && Array.isArray(recordings.data?.items)
      ? recordings.data.items.filter((r) => r.status === 'SEALED')
      : []
  const archived = Array.isArray(archives.data?.items) ? archives.data.items : []
  const refresh = async () => {
    const results = await Promise.all([recordings.refetch(), archives.refetch()])
    return results.every((r) => !r.isError)
  }
  const retention = useMutation({
    mutationFn: ({ id, action }: { id: string; action: 'archive' | 'restore' }) =>
      recordingRetention(id, action),
    retry: false,
    onSuccess: async () => {
      await refresh()
    },
  })
  const changed = pinned.some(
    (p) =>
      !choices.some(
        (c) => c.id === p.id && c.count === p.count && c.content_sha256 === p.content_sha256
      )
  )
  const trainEnd = istInstant(train)
  const validationEnd = istInstant(validation)
  const creation = useMutation({
    mutationFn: () =>
      defineExecutionComparison({
        sources: pinned.map((p) => ({
          id: p.id,
          count: p.count,
          content_sha256: p.content_sha256,
        })),
        configuration,
        train_end: trainEnd,
        validation_end: validationEnd,
      }),
    retry: false,
    onSuccess: async () => {
      setApprove(false)
      await cache.invalidateQueries({ queryKey: [...niftyKeys.all, 'research/experiments'] })
    },
  })
  const canDefine =
    pinned.length > 0 &&
    pinned.length <= 20 &&
    !!configuration &&
    researchSettingsValid(configuration) &&
    approve &&
    !changed &&
    !!trainEnd &&
    !!validationEnd &&
    trainEnd < validationEnd &&
    !creation.isPending &&
    !creation.isError &&
    !recordings.isError

  /** The first recording's settings are the starting point for the experimental ones. */
  function pin(next: ResearchRecording[]) {
    if (next[0]?.id !== pinned[0]?.id)
      setConfiguration(
        next[0]?.configuration ? (structuredClone(next[0].configuration) as DataRecord) : null
      )
    setPinned(next)
    setApprove(false)
  }

  const unavailable = recordings.isError || archives.isError
  const held = retention.isPending || retention.isError
  return (
    <>
      <Section
        title="New rule comparison"
        description="Replays several recordings with three sets of rules. It is research only and never changes the settings the strategy trades with."
        actions={
          <Button
            variant="outline"
            size="sm"
            disabled={creation.isPending || retention.isPending}
            onClick={async () => {
              if (await refresh()) {
                creation.reset()
                retention.reset()
                pin([])
              }
            }}
          >
            Refresh recordings
          </Button>
        }
      >
        <Subsection
          title="Recordings"
          note="Choose up to 20 sealed recordings that were made with the same settings."
        >
          {choices.length ? (
            <div className="grid gap-3 sm:grid-cols-2">
              {choices.map((r) => (
                <Check
                  key={r.id}
                  id={`comparison-source-${r.id}`}
                  label={`${name(r)}, ${quantity(r.count)} observations`}
                  checked={pinned.some((p) => p.id === r.id)}
                  disabled={creation.isPending}
                  onChange={(checked) =>
                    pin(
                      checked
                        ? [...pinned, structuredClone(r)]
                        : pinned.filter((p) => p.id !== r.id)
                    )
                  }
                />
              ))}
            </div>
          ) : (
            <Empty>No sealed recordings yet. Make a recording and seal it first.</Empty>
          )}
          {changed && (
            <Failure>
              A chosen recording changed. Refresh the recordings and choose them again.
            </Failure>
          )}
        </Subsection>
        {pinned.length > 0 && (
          <>
            <Subsection
              title="Periods"
              note="Training runs from the first recording to the training end, then validation, then test to the end of the last recording."
            >
              <Fields>
                <Field id="comparison-train" label="Training end (IST)">
                  <Input
                    id="comparison-train"
                    type="datetime-local"
                    value={train}
                    onChange={(e) => setTrain(e.target.value)}
                  />
                </Field>
                <Field id="comparison-validation" label="Validation end (IST)">
                  <Input
                    id="comparison-validation"
                    type="datetime-local"
                    value={validation}
                    onChange={(e) => setValidation(e.target.value)}
                  />
                </Field>
              </Fields>
            </Subsection>
            {configuration && (
              <Subsection
                title="Experimental settings"
                note="They start at the settings the recording was made with. Risk limits and charges stay the same in all three."
              >
                <ResearchSettings
                  key={pinned[0].id}
                  value={configuration}
                  onChange={(next) => {
                    setConfiguration(next)
                    setApprove(false)
                  }}
                />
              </Subsection>
            )}
            <Check
              id="comparison-approve"
              label="I approve this for research only. The settings the strategy trades with stay the same."
              checked={approve}
              onChange={setApprove}
            />
            <Button disabled={!canDefine} onClick={() => creation.mutate()}>
              Save comparison
            </Button>
          </>
        )}
        {creation.isSuccess && (
          <Status>Comparison saved. Choose it under Replay a recording to run it.</Status>
        )}
        {creation.isError && (
          <Failure>
            The comparison may or may not be saved. Check the list of experiments, then refresh the
            recordings before you try again.
          </Failure>
        )}
      </Section>
      <Section
        title="Archive recordings"
        description="Archiving moves a sealed recording to a file on your server and makes room for new ones. Trades and safety history are not touched. Keep the archive files with your database backups."
      >
        {retention.isError && (
          <Failure>
            The result of the last request is not known. Refresh the recordings before you try
            again.
          </Failure>
        )}
        {unavailable ? (
          <Failure>The list of recordings is unavailable, so nothing can be archived.</Failure>
        ) : (
          <DataTable
            label="Sealed and archived recordings"
            empty="No sealed or archived recordings."
            rows={[
              ...choices.map((row) => ({ row, archived: false })),
              ...archived.map((row) => ({ row, archived: true })),
            ]}
            rowKey={({ row }) => row.id}
            columns={[
              { header: 'Recording', cell: ({ row }) => name(row) },
              {
                header: 'Observations',
                numeric: true,
                cell: ({ row }) => quantity(row.count),
              },
              {
                header: 'Status',
                cell: (item) => <StatusBadge status={item.archived ? 'Archived' : 'SEALED'} />,
              },
              {
                header: 'Actions',
                hideHeader: true,
                cell: (item) => (
                  <div className="flex justify-end">
                    <Actions>
                      <Button
                        variant="outline"
                        size="sm"
                        aria-label={`${item.archived ? 'Restore' : 'Archive'} ${name(item.row)}`}
                        disabled={held}
                        onClick={() =>
                          retention.mutate({
                            id: item.row.id,
                            action: item.archived ? 'restore' : 'archive',
                          })
                        }
                      >
                        {item.archived ? 'Restore' : 'Archive'}
                      </Button>
                      {item.archived && (
                        <Button variant="outline" size="sm" asChild>
                          <a
                            href={`/api/nifty-algo/research/recordings/${encodeURIComponent(item.row.id)}/archive`}
                            download
                            aria-label={`Download ${name(item.row)}`}
                          >
                            Download
                          </a>
                        </Button>
                      )}
                    </Actions>
                  </div>
                ),
              },
            ]}
          />
        )}
      </Section>
    </>
  )
}
