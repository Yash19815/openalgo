import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, MailWarning } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import {
  type NiftyReport,
  niftyKeys,
  type ReportList,
  readNifty,
  reportPdfUrl,
  resendReport,
} from './api'
import { describeError } from './errors'
import { calendarDate, calendarMonth } from './format'
import { codeLabel } from './labels'
import { DataTable, Failure, Loading, Section, Status, StatusBadge, When } from './parts'

const reportsKey = [...niftyKeys.all, 'reports'] as const

/** FAILED and SKIPPED_NO_SMTP can be queued again; the server re-checks with compare-and-set. */
function resendable(row: NiftyReport) {
  return (
    row.generation_status === 'GENERATED' &&
    (row.delivery_status === 'FAILED' || row.delivery_status === 'SKIPPED_NO_SMTP')
  )
}

/** The day or month a report covers. A milestone's key is its month, then what was reached. */
function periodLabel({ kind, period_key }: NiftyReport) {
  return kind === 'DAILY' ? calendarDate(period_key) : calendarMonth(period_key.slice(0, 7))
}

function kindLabel({ kind, variant, period_key }: NiftyReport) {
  if (kind === 'MILESTONE')
    return period_key.endsWith('LOSS_LOCK')
      ? 'Monthly loss limit reached'
      : 'Monthly profit target reached'
  if (kind === 'MONTH_END') return 'Month-end'
  return variant === 'ZERO_TRADE' ? 'Daily, no trades' : 'Daily'
}

const reportName = (row: NiftyReport) =>
  `${periodLabel(row)} ${kindLabel(row).toLowerCase()} report`

const isSmtpOff = (code: string) => code === 'SMTP_NOT_CONFIGURED'

export function ReportsPanel() {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: reportsKey,
    queryFn: () => readNifty<ReportList>('reports'),
    refetchInterval: 30_000,
  })
  const [notice, setNotice] = useState('')
  const resend = useMutation({
    mutationFn: resendReport,
    onMutate: () => setNotice(''),
    onSuccess: (row) => {
      setNotice(`The ${reportName(row)} is queued for email.`)
      queryClient.invalidateQueries({ queryKey: reportsKey })
    },
    onError: () => queryClient.invalidateQueries({ queryKey: reportsKey }),
  })
  const data = query.data
  const rows = Array.isArray(data?.reports) ? data.reports : []
  return (
    <Section
      title="Reports"
      description="PDF reports of the sandbox account, made after each trading day, when a monthly limit is reached and at month end."
    >
      {data?.smtp_configured === false && (
        <Alert>
          <MailWarning className="h-4 w-4" aria-hidden />
          <AlertDescription>
            <p>
              Email is not set up, so reports are not sent. You can still download them here. Add
              your mail server in{' '}
              <Link to="/profile" className="underline underline-offset-4">
                Profile
              </Link>
              , then send them again.
            </p>
          </AlertDescription>
        </Alert>
      )}
      {resend.error && (
        <Failure>The report was not queued. {describeError(resend.error).message}</Failure>
      )}
      {notice && <Status>{notice}</Status>}
      {query.isPending ? (
        <Loading label="Loading reports" />
      ) : query.error ? (
        <Failure error={query.error} onRetry={() => query.refetch()} />
      ) : (
        <DataTable
          label="Generated reports"
          empty="No reports generated yet."
          rows={rows}
          rowKey={(row) => row.id}
          columns={[
            {
              header: 'Report',
              cell: (row) => (
                <div>
                  <div className="font-medium">{periodLabel(row)}</div>
                  <div className="text-xs text-muted-foreground">{kindLabel(row)}</div>
                </div>
              ),
            },
            {
              header: 'Made (IST)',
              cell: (row) =>
                row.generation_status === 'FAILED' ? (
                  <StatusBadge status="FAILED" />
                ) : (
                  <When at={row.generated_at} missing="Pending" />
                ),
            },
            {
              header: 'Email',
              wrap: true,
              cell: (row) => (
                <div className="space-y-1">
                  <StatusBadge
                    status={row.delivery_status}
                    tone={row.delivery_status === 'SENT' ? 'secondary' : undefined}
                  />
                  {row.last_error_type && !isSmtpOff(row.last_error_type) && (
                    <div className="text-xs text-muted-foreground">
                      {codeLabel(row.last_error_type)}
                    </div>
                  )}
                </div>
              ),
            },
            {
              header: 'Attempts',
              numeric: true,
              cell: (row) =>
                data?.max_attempts
                  ? `${row.attempts} / ${data.max_attempts}`
                  : String(row.attempts),
            },
            {
              header: 'Sent or next attempt (IST)',
              cell: (row) =>
                row.sent_at ? (
                  <When at={row.sent_at} />
                ) : (
                  <When at={row.next_attempt_at} missing="None planned" />
                ),
            },
            {
              header: 'Why there were no trades',
              wrap: true,
              cell: (row) => {
                const reasons = row.summary?.zero_trade_reasons ?? []
                return reasons.length ? (
                  <ul className="space-y-1">
                    {reasons.map((code) => (
                      <li key={code}>{codeLabel(code)}</li>
                    ))}
                  </ul>
                ) : (
                  ''
                )
              },
            },
            {
              header: 'Actions',
              hideHeader: true,
              cell: (row) => (
                <div className="flex items-center justify-end gap-2">
                  {resendable(row) && (
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={`Resend the ${reportName(row)}`}
                      disabled={resend.isPending}
                      onClick={() => resend.mutate(row.id)}
                    >
                      Resend
                    </Button>
                  )}
                  {row.generation_status === 'GENERATED' && row.filename && (
                    <Button size="sm" variant="outline" asChild>
                      <a
                        href={reportPdfUrl(row.id)}
                        download={row.filename}
                        aria-label={`Download the ${reportName(row)}`}
                      >
                        <Download className="h-4 w-4" aria-hidden />
                        PDF
                      </a>
                    </Button>
                  )}
                </div>
              ),
            },
          ]}
        />
      )}
    </Section>
  )
}
