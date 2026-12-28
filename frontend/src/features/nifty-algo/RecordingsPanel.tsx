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
import { Input } from '@/components/ui/input'
import {
  createRecording,
  niftyKeys,
  type RecordingList,
  type ResearchRecording,
  readNifty,
  sealRecording,
} from './api'
import { dateTime, madeAt, quantity } from './format'
import { Check, DataTable, Failure, Field, Fields, Loading, Section, Status, When } from './parts'

const recordingKey = [...niftyKeys.all, 'research/recordings']

const name = (row: ResearchRecording) => madeAt('Recording', row.id, row.starts_at)

function windowLabel(row: ResearchRecording) {
  if (row.status === 'SEALED') return 'Sealed'
  if (row.count >= row.max_observations) return 'Full'
  return Date.parse(row.ends_at) <= Date.now() ? 'Time is up' : 'Open'
}

function captureLabel({ capture }: ResearchRecording) {
  if (!capture) return 'Off'
  return capture.scope ? `${quantity(capture.scope.instruments.length)} instruments` : 'Not begun'
}

export function RecordingsPanel() {
  const client = useQueryClient()
  const introduction = useRef<HTMLParagraphElement>(null)
  const reviewControl = useRef<HTMLButtonElement>(null)
  const [duration, setDuration] = useState(60)
  const [maximum, setMaximum] = useState(500)
  const [native, setNative] = useState(false)
  const [consent, setConsent] = useState(false)
  const [confirmation, setConfirmation] = useState<{ id: string; expected_count: number } | null>(
    null
  )
  const query = useQuery({
    queryKey: recordingKey,
    queryFn: () => readNifty<RecordingList>('research/recordings'),
    refetchInterval: 15_000,
  })
  const refresh = () => client.invalidateQueries({ queryKey: recordingKey })
  const creation = useMutation({
    mutationFn: createRecording,
    retry: false,
    onSuccess: () => setConsent(false),
    onSettled: refresh,
  })
  const sealing = useMutation({
    mutationFn: sealRecording,
    retry: false,
    onSuccess: () => setConfirmation(null),
    onSettled: refresh,
  })
  const busy = creation.isPending || sealing.isPending
  const valid =
    Number.isInteger(duration) &&
    duration >= 1 &&
    duration <= 1440 &&
    Number.isInteger(maximum) &&
    maximum >= 1 &&
    maximum <= 10000
  const items = Array.isArray(query.data?.items) ? query.data.items : null
  const selected = items?.find((item) => item.id === confirmation?.id)
  const changed =
    !selected || selected.status !== 'RECORDING' || selected.count !== confirmation?.expected_count
  const unavailable = query.isError || !items
  return (
    <Section
      title="Recordings"
      description="A recording saves market quotes for later research. It never places orders, changes the strategy or opens a market data connection."
      actions={
        <Button
          variant="outline"
          size="sm"
          disabled={busy || query.isFetching}
          onClick={async () => {
            const result = await query.refetch()
            if (!result.isError) creation.reset()
          }}
        >
          Refresh recordings
        </Button>
      }
    >
      <p ref={introduction} tabIndex={-1} className="sr-only">
        Recordings
      </p>
      <form
        className="space-y-4 rounded-md border p-4"
        aria-label="New research recording"
        aria-busy={creation.isPending}
        onSubmit={(event) => {
          event.preventDefault()
          if (busy || creation.isError || unavailable || !valid || !consent) return
          creation.mutate({
            duration_minutes: duration,
            max_observations: maximum,
            native_capture: native,
          })
        }}
      >
        <Fields>
          <Field id="nifty-recording-duration" label="Length in minutes" help="From 1 to 1,440.">
            <Input
              id="nifty-recording-duration"
              type="number"
              min={1}
              max={1440}
              step={1}
              required
              value={Number.isNaN(duration) ? '' : duration}
              disabled={busy}
              onChange={(event) => setDuration(event.target.valueAsNumber)}
            />
          </Field>
          <Field
            id="nifty-recording-maximum"
            label="Most observations to save"
            help="From 1 to 10,000."
          >
            <Input
              id="nifty-recording-maximum"
              type="number"
              min={1}
              max={10000}
              step={1}
              required
              value={Number.isNaN(maximum) ? '' : maximum}
              disabled={busy}
              onChange={(event) => setMaximum(event.target.valueAsNumber)}
            />
          </Field>
        </Fields>
        <div className="space-y-1">
          <Check
            id="nifty-recording-native"
            label="Save quotes from the running strategy"
            checked={native}
            disabled={busy}
            describedBy="nifty-capture-help"
            onChange={setNative}
          />
          <p id="nifty-capture-help" className="pl-6 text-xs text-muted-foreground">
            Needs the strategy monitor to be running with a healthy feed. Missed quotes leave gaps.
          </p>
        </div>
        <Check
          id="nifty-recording-consent"
          label="I confirm this recording is for research only."
          checked={consent}
          disabled={busy}
          onChange={setConsent}
        />
        <Button
          type="submit"
          disabled={busy || creation.isError || unavailable || !consent || !valid}
        >
          {creation.isPending ? 'Creating...' : 'Create recording'}
        </Button>
        {creation.isSuccess && <Status>Recording created.</Status>}
        {creation.error && (
          <Failure error={creation.error}>
            The recording may or may not exist. Refresh recordings before you try again.
          </Failure>
        )}
      </form>
      {query.isPending ? (
        <Loading label="Loading recordings" />
      ) : unavailable ? (
        <Failure>Recordings unavailable. Refresh them before you do anything else.</Failure>
      ) : (
        <DataTable<ResearchRecording>
          label="Recordings"
          empty="No recordings yet."
          rows={items}
          rowKey={(row) => row.id}
          columns={[
            { header: 'Recording (IST)', cell: name },
            { header: 'Ends (IST)', cell: (row) => dateTime(row.ends_at) },
            { header: 'Status', cell: windowLabel },
            {
              header: 'Observations',
              numeric: true,
              cell: (row) => `${quantity(row.count)} / ${quantity(row.max_observations)}`,
            },
            {
              header: 'Last saved (IST)',
              cell: (row) => (
                <When at={row.last_available_at} missing="Nothing saved yet" seconds />
              ),
            },
            { header: 'Strategy quotes', cell: captureLabel },
            {
              header: 'Seal',
              hideHeader: true,
              cell: (row) =>
                row.status === 'RECORDING' ? (
                  <Button
                    variant="outline"
                    size="sm"
                    aria-label={`Seal ${name(row)}`}
                    disabled={busy || query.isFetching}
                    onClick={(event) => {
                      reviewControl.current = event.currentTarget
                      sealing.reset()
                      setConfirmation({ id: row.id, expected_count: row.count })
                    }}
                  >
                    Seal
                  </Button>
                ) : (
                  ''
                ),
            },
          ]}
        />
      )}
      <Dialog
        open={confirmation !== null}
        onOpenChange={(open) => {
          if (!open && !sealing.isPending) setConfirmation(null)
        }}
      >
        <DialogContent
          showCloseButton={!sealing.isPending}
          onCloseAutoFocus={(event) => {
            event.preventDefault()
            const target =
              !sealing.isSuccess && reviewControl.current?.isConnected
                ? reviewControl.current
                : introduction.current
            target?.focus()
          }}
        >
          <DialogHeader>
            <DialogTitle>Seal this recording?</DialogTitle>
            <DialogDescription>
              {selected ? name(selected) : 'This recording'} holds{' '}
              {quantity(confirmation?.expected_count)} observations. Sealing it stops new ones for
              good, so it can be used in research. It does not check the data or place orders.
            </DialogDescription>
          </DialogHeader>
          {changed && <Failure>Recording changed. Close this and check the new count.</Failure>}
          {sealing.error && (
            <Failure error={sealing.error}>Close this, refresh recordings and try again.</Failure>
          )}
          {sealing.isPending && <Status>Sealing the recording...</Status>}
          <DialogFooter>
            <Button
              variant="outline"
              disabled={sealing.isPending}
              onClick={() => setConfirmation(null)}
            >
              Cancel
            </Button>
            <Button
              disabled={busy || unavailable || query.isFetching || changed || sealing.isError}
              onClick={() => {
                if (confirmation && !changed) sealing.mutate(confirmation)
              }}
            >
              Seal recording
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Section>
  )
}
