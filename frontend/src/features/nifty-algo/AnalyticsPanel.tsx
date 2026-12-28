import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { niftyKeys, readAnalyticsPdf, readNifty } from './api'
import { ComparativeAnalytics } from './ComparativeAnalytics'
import {
  amount,
  calendarDate,
  decimal,
  duration,
  istDay,
  istIsoDate,
  percent,
  quantity,
} from './format'
import { statusLabel } from './labels'
import {
  Actions,
  DataTable,
  DetailList,
  Failure,
  Field,
  Loading,
  Note,
  Pnl,
  Section,
  Stats,
  Status,
  When,
} from './parts'
import { RealizedCurve } from './RealizedCurve'
import { TradeDetail } from './TradeDetail'

const PAGE = 25

interface AnalyticsSnapshot {
  opening_realized_equity: string
  period: { start: string; end: string }
  metrics: {
    trades: number
    fills: number
    wins: number
    losses: number
    breakeven: number
    total_gross: string
    best: string | null
    worst: string | null
    total_net: string
    costs: string
    win_rate: number | null
    maximum_drawdown: string
    average_realized_r: string | null
    profit_factor: number | null
    average_duration_seconds: number | null
    risk_coverage: { available: number; total: number }
    equity_curve: { timestamp: string; equity: string }[]
    drawdown_curve: { timestamp: string; drawdown: string }[]
    groups: { daily: Record<string, { trades: number; net: string }> }
  }
  details: {
    total: number
    items: {
      id: number
      symbol: string
      quantity: number
      opened_at: string
      closed_at: string
      entry_price: string
      exit_price: string
      fees: string
      net: string
      reason: string
    }[]
  }
}

/** The period in words. Its end is the first instant after the last day included. */
function periodText({ start, end }: { start: string; end: string }) {
  const last = new Date(Date.parse(end) - 1)
  return `${istDay(start)} to ${Number.isNaN(last.getTime()) ? istDay(end) : istDay(last.toISOString())}`
}

export function AnalyticsPanel() {
  const [selectedTrade, setSelectedTrade] = useState<number | null>(null)
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [period, setPeriod] = useState({ start: '', end: '' })
  const [offset, setOffset] = useState(0)
  const params = new URLSearchParams({ limit: String(PAGE), offset: String(offset) })
  if (period.start) params.set('start', period.start)
  if (period.end) params.set('end', period.end)
  const resource = `analytics?${params}`
  const query = useQuery({
    queryKey: [...niftyKeys.all, resource],
    queryFn: () => readNifty<AnalyticsSnapshot>(resource),
    retry: false,
  })
  const data = query.isError ? undefined : query.data
  const metrics = data?.metrics
  const pdf = useMutation({
    mutationFn: async () => {
      if (!data) return
      const exportParams = new URLSearchParams({
        limit: String(PAGE),
        offset: String(offset),
        start: istIsoDate(data.period.start),
        end: istIsoDate(data.period.end),
      })
      const blob = await readAnalyticsPdf(exportParams.toString())
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      try {
        link.href = url
        link.download = 'nifty-paper-analytics.pdf'
        document.body.append(link)
        link.click()
      } finally {
        link.remove()
        URL.revokeObjectURL(url)
      }
    },
  })
  const daily = Object.entries(metrics?.groups.daily ?? {}).sort(([a], [b]) => b.localeCompare(a))
  return (
    <>
      <Section
        title="Realized performance"
        description="Results of closed sandbox trades, not mark-to-market. Open positions are not counted."
        actions={
          data && (
            <Button
              variant="outline"
              size="sm"
              disabled={pdf.isPending || query.isFetching}
              onClick={() => pdf.mutate()}
            >
              {pdf.isPending ? 'Generating PDF...' : 'Download analytics PDF'}
            </Button>
          )
        }
      >
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(event) => {
            event.preventDefault()
            setOffset(0)
            setPeriod({ start, end })
          }}
        >
          <Field id="nifty-analytics-start" label="Start (IST)">
            <Input
              id="nifty-analytics-start"
              type="date"
              required
              value={start}
              onChange={(event) => setStart(event.target.value)}
            />
          </Field>
          <Field id="nifty-analytics-end" label="End (IST, not included)">
            <Input
              id="nifty-analytics-end"
              type="date"
              required
              value={end}
              onChange={(event) => setEnd(event.target.value)}
            />
          </Field>
          <Button type="submit" variant="outline" disabled={query.isFetching}>
            Apply period
          </Button>
        </form>
        {pdf.isError && (
          <Failure>PDF export failed. Try again, or check the selected period.</Failure>
        )}
        {pdf.isSuccess && <Status>Analytics PDF download requested.</Status>}
        {query.isError && (
          <Failure
            onRetry={() => query.refetch()}
            retrying={query.isFetching}
            retryLabel="Retry analytics"
          >
            Analytics unavailable. Check that the start date is before the end date, then try again.
          </Failure>
        )}
        {query.isPending && <Loading label="Loading analytics" rows={5} />}
        {data && metrics && (
          <>
            <Note>
              {periodText(data.period)}. Planned risk available for{' '}
              {quantity(metrics.risk_coverage.available)} of {quantity(metrics.risk_coverage.total)}{' '}
              trades.
            </Note>
            <Stats
              items={[
                {
                  label: 'Net P&L (₹)',
                  value: <Pnl value={metrics.total_net} />,
                  detail: (
                    <>
                      Gross <Pnl value={metrics.total_gross} />, charges {amount(metrics.costs)}
                    </>
                  ),
                },
                {
                  label: 'Win rate',
                  value: metrics.trades ? percent(metrics.win_rate) : 'No trades',
                  detail: `${metrics.wins} won, ${metrics.losses} lost, ${metrics.breakeven} breakeven`,
                },
                {
                  label: 'Maximum drawdown (₹)',
                  value: amount(metrics.maximum_drawdown),
                  detail: 'From realized results only',
                },
                {
                  label: 'Profit factor',
                  value: decimal(metrics.profit_factor),
                  detail: 'Net wins divided by net losses',
                },
              ]}
            />
            <DetailList
              rows={[
                ['Trades closed', quantity(metrics.trades)],
                ['Exit fills', quantity(metrics.fills)],
                ['Best trade (₹)', <Pnl key="best" value={metrics.best} />],
                ['Worst trade (₹)', <Pnl key="worst" value={metrics.worst} />],
                [
                  'Average result per unit of risk',
                  metrics.average_realized_r === null
                    ? 'Unavailable'
                    : `${amount(metrics.average_realized_r)} R`,
                ],
                ['Average holding time', duration(metrics.average_duration_seconds)],
                ['Capital at the start (₹)', amount(data.opening_realized_equity)],
              ]}
            />
            <div className="grid gap-4 lg:grid-cols-2">
              <RealizedCurve
                title="Realized equity"
                opening={data.opening_realized_equity}
                start={data.period.start}
                points={metrics.equity_curve.map((point) => ({
                  timestamp: point.timestamp,
                  value: point.equity,
                }))}
              />
              <RealizedCurve
                title="Realized drawdown"
                inverted
                opening="0"
                start={data.period.start}
                points={metrics.drawdown_curve.map((point) => ({
                  timestamp: point.timestamp,
                  value: point.drawdown,
                }))}
              />
            </div>
          </>
        )}
      </Section>

      {data && metrics && (
        <>
          <Section
            title="Daily results"
            description={
              daily.length > 9
                ? `Net P&L for ${daily.length} trading days (IST), newest first. Scroll for older days.`
                : 'Net P&L by trading day (IST), newest first.'
            }
          >
            <div className="max-h-96 overflow-y-auto">
              <DataTable
                label="Daily realized results (IST)"
                empty="No realized sessions in this period."
                rows={daily}
                rowKey={([day]) => day}
                columns={[
                  { header: 'Day', cell: ([day]) => calendarDate(day) },
                  { header: 'Trades', numeric: true, cell: ([, row]) => quantity(row.trades) },
                  {
                    header: 'Net P&L (₹)',
                    numeric: true,
                    cell: ([, row]) => <Pnl value={row.net} />,
                  },
                ]}
              />
            </div>
          </Section>

          <Section
            title="Closed fills"
            description="One row per exit fill. A position closed in parts has several."
          >
            <DataTable
              label="Closed fills"
              empty="No closed fills on this page."
              rows={data.details.items}
              rowKey={(row) => row.id}
              columns={[
                { header: 'Closed (IST)', cell: (row) => <When at={row.closed_at} /> },
                { header: 'Contract', cell: (row) => row.symbol },
                { header: 'Quantity', numeric: true, cell: (row) => quantity(row.quantity) },
                { header: 'Entry (₹)', numeric: true, cell: (row) => amount(row.entry_price) },
                { header: 'Exit (₹)', numeric: true, cell: (row) => amount(row.exit_price) },
                { header: 'Charges (₹)', numeric: true, cell: (row) => amount(row.fees) },
                { header: 'Net P&L (₹)', numeric: true, cell: (row) => <Pnl value={row.net} /> },
                { header: 'Exit reason', cell: (row) => statusLabel(row.reason, 'Not recorded') },
                { header: 'Opened (IST)', cell: (row) => <When at={row.opened_at} /> },
                {
                  header: 'Details',
                  hideHeader: true,
                  cell: (row) => (
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label={`Details of ${row.symbol} trade ${row.id}`}
                      onClick={() => setSelectedTrade(row.id)}
                    >
                      Details
                    </Button>
                  ),
                },
              ]}
            />
            <div className="flex flex-wrap items-center justify-between gap-3">
              <span className="text-sm text-muted-foreground tabular-nums">
                {data.details.total
                  ? `${offset + 1} to ${Math.min(offset + PAGE, data.details.total)} of ${quantity(data.details.total)}`
                  : 'No fills'}
              </span>
              <Actions>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={offset === 0 || query.isFetching}
                  onClick={() => setOffset(Math.max(0, offset - PAGE))}
                >
                  Previous fills
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={offset + PAGE >= data.details.total || query.isFetching}
                  onClick={() => setOffset(offset + PAGE)}
                >
                  Next fills
                </Button>
              </Actions>
            </div>
          </Section>
        </>
      )}

      <ComparativeAnalytics start={period.start} end={period.end} />
      <TradeDetail
        tradeId={selectedTrade}
        symbol={data?.details.items.find((row) => row.id === selectedTrade)?.symbol}
        onClose={() => setSelectedTrade(null)}
      />
    </>
  )
}
