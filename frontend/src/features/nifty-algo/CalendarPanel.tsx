import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CalendarX2, Pencil, Plus, Trash2, Upload } from 'lucide-react'
import { type ChangeEvent, useState } from 'react'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import {
  approveCalendar,
  type CalendarEntry,
  type CalendarEntryEdit,
  type CalendarVersion,
  MAX_CALENDAR_BYTES,
  niftyKeys,
  readNifty,
  rejectCalendar,
  updateCalendarEntries,
  uploadCalendar,
} from './api'
import { calendarDate, istDay, quantity } from './format'
import { codeLabel, humanise } from './labels'
import {
  Actions,
  Check,
  DataTable,
  Empty,
  Failure,
  Field,
  Fields,
  Loading,
  Note,
  Reasons,
  Section,
  Status,
  StatusBadge,
  Subsection,
} from './parts'
import { useRiskOverview } from './RiskLocksPanel'

const calendarKey = [...niftyKeys.all, 'calendar/versions'] as const

/** Prominent block banner when the backend reports no approved calendar for this year. */
export function CalendarBanner() {
  const risk = useRiskOverview()
  const calendar = risk.data?.calendar
  if (calendar?.status !== 'CALENDAR_UNAPPROVED') return null
  return (
    <Alert variant="destructive">
      <CalendarX2 className="h-4 w-4" aria-hidden />
      <AlertTitle>Trading blocked: no approved calendar</AlertTitle>
      <AlertDescription>
        New entries are refused until you upload and approve the NSE F&amp;O holiday calendar for{' '}
        {calendar.year} in the Calendar section.
      </AlertDescription>
    </Alert>
  )
}

/** Mirrors the backend approval rule: NFO segment and no ambiguous entry. */
export function approvalBlocks(version: CalendarVersion): string[] {
  const blocks: string[] = []
  if (version.status !== 'DRAFT')
    blocks.push(`This calendar is ${codeLabel(version.status).toLowerCase()}, not a draft.`)
  if (version.segment !== 'NFO') blocks.push('The document is not confirmed as an F&O calendar.')
  const ambiguous = version.entries.filter((entry) => entry.ambiguous).length
  if (ambiguous) blocks.push(`${ambiguous} ambiguous entr${ambiguous === 1 ? 'y' : 'ies'}.`)
  if (!version.entries.length) blocks.push('No holidays were found in the document.')
  return blocks
}

/** An entry can carry several issues, comma-separated. */
const issueText = (issue: string) => issue.split(',').map(codeLabel).join('. ')

interface EditRow {
  key: number
  date: string
  name: string
  weekday: string | null
  raw: string
  originalDate: string | null
  flagged: boolean
  issue: string | null
  confirmed: boolean
  isNew: boolean
}

function toRows(entries: CalendarEntry[]): EditRow[] {
  return entries.map((entry, index) => ({
    key: index,
    date: entry.date ?? '',
    name: entry.name,
    weekday: entry.weekday,
    raw: entry.raw,
    originalDate: entry.date,
    flagged: entry.ambiguous,
    issue: entry.issue,
    confirmed: false,
    isNew: false,
  }))
}

/** The operator has looked at this row's date: typed it, changed it, or confirmed it. */
function reviewed(row: EditRow) {
  return row.isNew || row.confirmed || row.date !== (row.originalDate ?? '')
}

/**
 * The backend recomputes `ambiguous` from the date, weekday, year and duplicates.
 * A reviewed row sends weekday null so the backend derives it from the date; an
 * untouched row keeps the document's stated weekday so a mismatch stays visible.
 */
function entriesPayload(rows: EditRow[]): CalendarEntryEdit[] {
  return rows.map((row) => ({
    date: row.date || null,
    weekday: reviewed(row) ? null : row.weekday,
    name: row.name.trim(),
    raw: row.raw,
  }))
}

function CalendarEntryEditor({
  version,
  onDone,
}: {
  version: CalendarVersion
  onDone: (saved: CalendarVersion | null) => void
}) {
  const queryClient = useQueryClient()
  const [rows, setRows] = useState(() => toRows(version.entries))
  const [nextKey, setNextKey] = useState(version.entries.length)
  const save = useMutation({
    mutationFn: updateCalendarEntries,
    onSuccess: (saved) => {
      queryClient.setQueryData<CalendarVersion[]>(calendarKey, (old) =>
        old?.map((row) => (row.id === saved.id ? saved : row))
      )
      queryClient.invalidateQueries({ queryKey: niftyKeys.all })
      onDone(saved)
    },
  })
  const update = (key: number, change: Partial<EditRow>) =>
    setRows((current) => current.map((row) => (row.key === key ? { ...row, ...change } : row)))
  const unreviewed = rows.filter((row) => row.flagged && !reviewed(row)).length
  return (
    <div className="space-y-4">
      <Note>
        Check each flagged row against the NSE circular. Change its date, tick Date confirmed when
        the date shown is right, or remove the row. Every row is checked again when you save.
      </Note>
      {rows.length > 0 && (
        <Table aria-label="Edit holidays">
          <TableHeader>
            <TableRow>
              <TableHead scope="col">Date</TableHead>
              <TableHead scope="col">Holiday</TableHead>
              <TableHead scope="col">Issue</TableHead>
              <TableHead scope="col">Date confirmed</TableHead>
              <TableHead scope="col">
                <span className="sr-only">Remove</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row, index) => {
              const label = `row ${index + 1}`
              return (
                <TableRow key={row.key} data-ambiguous={row.flagged && !reviewed(row)}>
                  <TableCell>
                    <Input
                      type="date"
                      className="w-40"
                      aria-label={`Date for ${label}`}
                      value={row.date}
                      onChange={(event) => update(row.key, { date: event.target.value })}
                    />
                  </TableCell>
                  <TableCell>
                    <Input
                      className="min-w-48"
                      aria-label={`Name for ${label}`}
                      value={row.name}
                      onChange={(event) => update(row.key, { name: event.target.value })}
                    />
                  </TableCell>
                  <TableCell className="min-w-48 whitespace-normal">
                    {row.issue ? issueText(row.issue) : row.isNew ? 'New row' : 'None'}
                  </TableCell>
                  <TableCell>
                    {row.flagged && (
                      <Checkbox
                        aria-label={`Date confirmed for ${label}`}
                        checked={row.confirmed}
                        onCheckedChange={(value) => update(row.key, { confirmed: value === true })}
                      />
                    )}
                  </TableCell>
                  <TableCell className="text-right">
                    <Button
                      size="icon"
                      variant="ghost"
                      aria-label={`Remove ${label}`}
                      onClick={() =>
                        setRows((current) => current.filter((item) => item.key !== row.key))
                      }
                    >
                      <Trash2 className="h-4 w-4" aria-hidden />
                    </Button>
                  </TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      )}
      {!rows.length && <Empty>No rows. Add the holidays from the circular.</Empty>}
      {unreviewed > 0 && (
        <Note>
          {unreviewed} flagged {unreviewed === 1 ? 'row needs' : 'rows need'} review before you can
          save.
        </Note>
      )}
      <Actions>
        <Button
          variant="outline"
          onClick={() => {
            setRows((current) => [
              ...current,
              {
                key: nextKey,
                date: '',
                name: '',
                weekday: null,
                raw: '',
                originalDate: null,
                flagged: false,
                issue: null,
                confirmed: false,
                isNew: true,
              },
            ])
            setNextKey((key) => key + 1)
          }}
        >
          <Plus className="h-4 w-4" aria-hidden />
          Add row
        </Button>
        <Button
          disabled={save.isPending || unreviewed > 0}
          onClick={() => save.mutate({ id: version.id, entries: entriesPayload(rows) })}
        >
          {save.isPending ? 'Saving...' : 'Save entries'}
        </Button>
        <Button variant="ghost" disabled={save.isPending} onClick={() => onDone(null)}>
          Cancel editing
        </Button>
      </Actions>
      {save.error && <Failure error={save.error}>The entries were not saved.</Failure>}
    </div>
  )
}

function VersionDetail({ version }: { version: CalendarVersion }) {
  const queryClient = useQueryClient()
  const [confirmed, setConfirmed] = useState(false)
  const [editing, setEditing] = useState(false)
  const [savedNotice, setSavedNotice] = useState('')
  const refresh = () => queryClient.invalidateQueries({ queryKey: niftyKeys.all })
  const approve = useMutation({ mutationFn: approveCalendar, onSuccess: refresh })
  const reject = useMutation({ mutationFn: rejectCalendar, onSuccess: refresh })
  const blocks = [...approvalBlocks(version), ...(editing ? ['Entry edits are not saved.'] : [])]
  const busy = approve.isPending || reject.isPending
  const failure = approve.error || reject.error
  const diff = version.preview_diff
  return (
    <div className="space-y-6 border-t pt-6">
      <Subsection
        title={`${version.year} F&O holiday calendar`}
        note={`From ${version.source_filename}, uploaded ${istDay(version.created_at)}${
          version.approved_at ? `, approved ${istDay(version.approved_at)}` : ''
        }.`}
        actions={<StatusBadge status={version.status} />}
      >
        <Reasons codes={version.issues} label="Calendar issues" empty="No issues found." />
        {savedNotice && <Status>{savedNotice}</Status>}
      </Subsection>
      <Subsection
        title="Holidays"
        actions={
          version.status === 'DRAFT' &&
          !editing && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                setSavedNotice('')
                setConfirmed(false)
                setEditing(true)
              }}
            >
              <Pencil className="h-4 w-4" aria-hidden />
              Edit entries
            </Button>
          )
        }
      >
        {editing && version.status === 'DRAFT' ? (
          <CalendarEntryEditor
            version={version}
            onDone={(saved) => {
              setEditing(false)
              if (saved)
                setSavedNotice(
                  saved.issues.length
                    ? `Entries saved. ${saved.issues.length} ${saved.issues.length === 1 ? 'issue remains' : 'issues remain'}.`
                    : 'Entries saved. No issues remain.'
                )
            }}
          />
        ) : (
          <DataTable
            label="Holidays in this calendar"
            empty="No holidays were found in the document."
            rows={version.entries}
            rowKey={(entry, index) => `${entry.date ?? 'undated'}-${index}`}
            columns={[
              { header: 'Date', cell: (entry) => calendarDate(entry.date, 'Could not be read') },
              {
                header: 'Day',
                cell: (entry) => (entry.weekday ? humanise(entry.weekday) : 'Not stated'),
              },
              { header: 'Holiday', wrap: true, cell: (entry) => entry.name },
              {
                header: 'Issue',
                wrap: true,
                cell: (entry) => (entry.issue ? issueText(entry.issue) : 'None'),
              },
            ]}
          />
        )}
      </Subsection>
      {diff && (diff.legacy_only.length > 0 || diff.calendar_only.length > 0) && (
        <Note>
          This differs from the holiday list built in to OpenAlgo. Only in the built-in list:{' '}
          {diff.legacy_only.map((day) => calendarDate(day)).join(', ') || 'none'}. Only in this
          calendar: {diff.calendar_only.map((day) => calendarDate(day)).join(', ') || 'none'}.
        </Note>
      )}
      {version.status === 'DRAFT' && (
        <>
          {blocks.length > 0 && (
            <Alert variant="warning">
              <AlertTitle>Approval blocked</AlertTitle>
              <AlertDescription>
                <ul className="list-disc space-y-1 pl-5">
                  {blocks.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </AlertDescription>
            </Alert>
          )}
          <Check
            id={`calendar-confirm-${version.id}`}
            label={`I confirm this is the ${version.year} ${version.segment} trading holiday calendar.`}
            checked={confirmed}
            disabled={blocks.length > 0}
            onChange={setConfirmed}
          />
          <Actions>
            <Button
              disabled={busy || blocks.length > 0 || !confirmed}
              onClick={() => approve.mutate(version)}
            >
              Approve calendar
            </Button>
            <Button variant="outline" disabled={busy} onClick={() => reject.mutate(version.id)}>
              Reject calendar
            </Button>
          </Actions>
        </>
      )}
      {failure && <Failure error={failure} />}
      {approve.isSuccess && <Status>Calendar approved.</Status>}
      {reject.isSuccess && <Status>Calendar rejected.</Status>}
    </div>
  )
}

export function CalendarPanel() {
  const queryClient = useQueryClient()
  const versions = useQuery({
    queryKey: calendarKey,
    queryFn: () => readNifty<CalendarVersion[]>('calendar/versions'),
  })
  const [selected, setSelected] = useState<number | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [year, setYear] = useState('')
  const [fileError, setFileError] = useState('')
  const upload = useMutation({
    mutationFn: uploadCalendar,
    onSuccess: (version) => {
      setSelected(version.id)
      setFile(null)
      queryClient.invalidateQueries({ queryKey: niftyKeys.all })
    },
  })
  const rows = Array.isArray(versions.data) ? versions.data : []
  const current =
    rows.find((row) => row.id === selected) ?? rows.find((row) => row.status === 'DRAFT') ?? rows[0]

  function choose(event: ChangeEvent<HTMLInputElement>) {
    const next = event.target.files?.[0] ?? null
    upload.reset()
    if (next && next.size > MAX_CALENDAR_BYTES) {
      setFile(null)
      setFileError('File exceeds the 2 MB limit.')
      return
    }
    setFileError('')
    setFile(next)
  }

  function submit() {
    if (!file) return
    const parsedYear = year ? Number(year) : undefined
    if (parsedYear !== undefined && !(Number.isInteger(parsedYear) && parsedYear >= 2000)) {
      setFileError('Year must be a four-digit year.')
      return
    }
    upload.mutate({ file, year: parsedYear })
  }

  return (
    <>
      <CalendarBanner />
      <Section
        title="Upload a holiday calendar"
        description="Use the NSE F&O holiday circular as a PDF, or a CSV file with date and name columns, up to 2 MB. Nothing is approved until you approve it."
      >
        <Fields>
          <Field id="nifty-calendar-file" label="Holiday circular (PDF or CSV)">
            <Input
              id="nifty-calendar-file"
              type="file"
              accept=".pdf,.csv,application/pdf,text/csv"
              onChange={choose}
            />
          </Field>
          <Field id="nifty-calendar-year" label="Calendar year (optional)">
            <Input
              id="nifty-calendar-year"
              inputMode="numeric"
              placeholder="Read from the document"
              value={year}
              onChange={(event) => setYear(event.target.value.trim())}
            />
          </Field>
        </Fields>
        <Button disabled={!file || upload.isPending} onClick={submit}>
          <Upload className="h-4 w-4" aria-hidden />
          {upload.isPending ? 'Uploading...' : 'Upload calendar'}
        </Button>
        {fileError && <Failure>{fileError}</Failure>}
        {upload.error && <Failure error={upload.error} />}
        {upload.isSuccess && <Status>Draft created. Review it below before you approve it.</Status>}
      </Section>
      <Section title="Calendars">
        {versions.isPending ? (
          <Loading label="Loading calendars" />
        ) : versions.error ? (
          <Failure error={versions.error} onRetry={() => versions.refetch()} />
        ) : (
          <>
            <DataTable
              label="Calendars"
              empty="No calendar uploaded yet."
              rows={rows}
              rowKey={(row) => row.id}
              selected={(row) => row.id === current?.id}
              columns={[
                { header: 'Year', cell: (row) => String(row.year) },
                { header: 'Status', cell: (row) => <StatusBadge status={row.status} /> },
                {
                  header: 'Holidays',
                  numeric: true,
                  cell: (row) => quantity(row.entries.length),
                },
                { header: 'Issues', numeric: true, cell: (row) => quantity(row.issues.length) },
                { header: 'Uploaded (IST)', cell: (row) => istDay(row.created_at) },
                { header: 'File', wrap: true, cell: (row) => row.source_filename },
                {
                  header: 'View',
                  hideHeader: true,
                  cell: (row) => (
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={`View ${row.year} calendar from ${row.source_filename}, ${codeLabel(row.status).toLowerCase()}`}
                      onClick={() => setSelected(row.id)}
                    >
                      View
                    </Button>
                  ),
                },
              ]}
            />
            {current && <VersionDetail key={current.id} version={current} />}
          </>
        )}
      </Section>
    </>
  )
}
