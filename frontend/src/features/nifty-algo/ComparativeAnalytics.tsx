import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { niftyKeys, readComparativePdf, readNifty } from './api'
import { type ReplayResult, ReplayResults } from './ExecutionComparison'
import { amount, quantity } from './format'
import { codeLabel } from './labels'
import {
  Actions,
  Choice,
  DataTable,
  DetailList,
  Empty,
  Failure,
  Field,
  Fields,
  Loading,
  Note,
  Pnl,
  Section,
  Subsection,
} from './parts'

interface Metrics {
  trades: number
  total_gross: string
  costs: string
  total_net: string
  maximum_drawdown: string
}
interface FillQuality {
  available: number
  total: number
  quantity_weighted_adverse_slippage: string | null
  quantity_weighted_spread: string | null
}
interface Comparison {
  paper: {
    metrics: Metrics
    quality: {
      entry?: FillQuality
      exit?: FillQuality
      protection?: {
        trades: number
        recorded_profit_locks: number
        missing_observation_series: number
        gapped_series: number
        unavailable_gap_series: number
      }
      suggestions: { code: string; evidence_count: number; message: string }[]
    }
  }
  independent_shadow: { metrics: Metrics | null; unavailable_outcomes: number }
  mirrors: { total: number; additive: false; items: { id: number; net: string | null }[] }
  replay_comparisons: { experiment_id: string; result: ReplayResult }[]
}

/** Every reason the strategy closes a position for. */
const EXIT_REASONS = [
  'TARGET_HIT',
  'INITIAL_STOP',
  'TRAILING_STOP',
  'PROFIT_LOCK_STOP',
  'PROFIT_FLOOR_GAP',
  'EARLY_PROFIT_BOOKING',
  'TECHNICAL_INVALIDATION',
  'MAX_HOLD',
  'SESSION_EXIT',
  'LIQUIDITY_LOST',
  'OPERATOR_CLOSE',
]

function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  try {
    link.href = url
    link.download = name
    document.body.append(link)
    link.click()
  } finally {
    link.remove()
    URL.revokeObjectURL(url)
  }
}

function Quality({ quality }: { quality: Comparison['paper']['quality'] }) {
  const { entry, exit, protection } = quality
  const fills = [
    { name: 'Entry', data: entry },
    { name: 'Exit', data: exit },
  ].filter((row) => row.data)
  return (
    <>
      {fills.length > 0 && (
        <Subsection
          title="Sandbox fill quality"
          note="Averages are weighted by quantity and use only fills with a verified quote."
        >
          <DataTable
            label="Sandbox fill quality"
            empty=""
            rows={fills}
            rowKey={(row) => row.name}
            columns={[
              { header: 'Fill', cell: (row) => row.name },
              {
                header: 'Fills with a quote',
                numeric: true,
                cell: (row) => `${quantity(row.data?.available)} of ${quantity(row.data?.total)}`,
              },
              {
                header: 'Average spread (points)',
                numeric: true,
                cell: (row) => amount(row.data?.quantity_weighted_spread),
              },
              {
                header: 'Average slippage (points)',
                numeric: true,
                cell: (row) => amount(row.data?.quantity_weighted_adverse_slippage),
              },
            ]}
          />
        </Subsection>
      )}
      {protection && (
        <Subsection
          title="Price tracking while positions were open"
          note="Bids are recorded at intervals. Prices between them are not known."
        >
          <DetailList
            rows={[
              ['Trades', quantity(protection.trades)],
              ['Profit locks reached', quantity(protection.recorded_profit_locks)],
              ['Trades with no bids recorded', quantity(protection.missing_observation_series)],
              ['Trades with gaps in the bids', quantity(protection.gapped_series)],
              [
                'Trades whose gaps could not be measured',
                quantity(protection.unavailable_gap_series),
              ],
            ]}
          />
        </Subsection>
      )}
    </>
  )
}

export function ComparativeAnalytics({ start, end }: { start: string; end: string }) {
  const [side, setSide] = useState('')
  const [reason, setReason] = useState('')
  const params = new URLSearchParams({
    ...(start ? { start } : {}),
    ...(end ? { end } : {}),
    ...(side ? { side } : {}),
    ...(reason ? { reason } : {}),
  }).toString()
  const query = useQuery({
    queryKey: [...niftyKeys.all, 'analytics-comparison', params],
    queryFn: () => readNifty<Comparison>(`analytics/comparison?${params}`),
    retry: false,
  })
  const data = query.isError ? undefined : query.data
  const pdf = useMutation({
    mutationFn: async () =>
      download(await readComparativePdf(params), 'nifty-comparative-analytics.pdf'),
    retry: false,
  })
  const ready = Boolean(data?.paper?.metrics)
  return (
    <Section
      title="Sandbox and shadow comparison"
      description="Shadow trades are hypothetical. A mirror repeats a sandbox trade, so it is never added to the sandbox total."
      actions={
        ready && (
          <Actions>
            <Button
              variant="outline"
              size="sm"
              disabled={pdf.isPending || query.isFetching}
              onClick={() => pdf.mutate()}
            >
              {pdf.isPending ? 'Generating PDF...' : 'Download comparison PDF'}
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={query.isFetching}
              onClick={() =>
                download(
                  new Blob([JSON.stringify(data)], { type: 'application/json' }),
                  'nifty-comparative-analytics.json'
                )
              }
            >
              Download data (JSON)
            </Button>
          </Actions>
        )
      }
    >
      <Fields>
        <Field id="comparison-side" label="Option type">
          <Choice
            id="comparison-side"
            value={side}
            options={[
              ['', 'All option types'],
              ['CE', 'Call (CE)'],
              ['PE', 'Put (PE)'],
            ]}
            onChange={setSide}
          />
        </Field>
        <Field id="comparison-reason" label="Exit reason">
          <Choice
            id="comparison-reason"
            value={reason}
            options={[
              ['', 'All exit reasons'],
              ...EXIT_REASONS.map((code) => [code, codeLabel(code)] as const),
            ]}
            onChange={setReason}
          />
        </Field>
      </Fields>
      {query.isPending && <Loading label="Loading comparison" />}
      {query.isError && (
        <Failure onRetry={() => query.refetch()} retrying={query.isFetching}>
          Comparison unavailable. Change the period or the filters, then try again.
        </Failure>
      )}
      {pdf.isError && <Failure>The comparison PDF could not be made. Try again.</Failure>}
      {data && ready && (
        <>
          <DataTable
            label="Sandbox and shadow results"
            empty=""
            rows={[
              { name: 'Sandbox', metrics: data.paper.metrics },
              {
                name: 'Independent shadow (hypothetical)',
                metrics: data.independent_shadow.metrics,
              },
            ]}
            rowKey={(row) => row.name}
            columns={[
              { header: 'Mode', cell: (row) => row.name },
              { header: 'Trades', numeric: true, cell: (row) => quantity(row.metrics?.trades) },
              {
                header: 'Gross P&L (₹)',
                numeric: true,
                cell: (row) => <Pnl value={row.metrics?.total_gross} />,
              },
              { header: 'Charges (₹)', numeric: true, cell: (row) => amount(row.metrics?.costs) },
              {
                header: 'Net P&L (₹)',
                numeric: true,
                cell: (row) => <Pnl value={row.metrics?.total_net} />,
              },
              {
                header: 'Maximum drawdown (₹)',
                numeric: true,
                cell: (row) => amount(row.metrics?.maximum_drawdown),
              },
            ]}
          />
          <DetailList
            rows={[
              ['Mirrors, never added to sandbox', quantity(data.mirrors.total)],
              [
                'Shadow trades with no usable result',
                quantity(data.independent_shadow.unavailable_outcomes),
              ],
            ]}
          />
          {data.mirrors.items.length > 0 && (
            <details className="text-sm">
              <summary className="cursor-pointer font-medium">Mirror trades</summary>
              <div className="mt-3">
                <DataTable
                  label="Mirror trades"
                  empty=""
                  rows={data.mirrors.items}
                  rowKey={(row) => row.id}
                  columns={[
                    { header: 'Mirror', cell: (row) => `Mirror ${row.id}` },
                    {
                      header: 'Net P&L, not added to totals (₹)',
                      numeric: true,
                      cell: (row) => <Pnl value={row.net} />,
                    },
                  ]}
                />
              </div>
            </details>
          )}
          <Quality quality={data.paper.quality} />
          <Subsection
            title="Suggestions for research"
            note="Nothing here changes your settings. Explicit approval required for any settings change."
          >
            {data.paper.quality.suggestions.length ? (
              <ul className="list-disc space-y-1 pl-5 text-sm">
                {data.paper.quality.suggestions.map((row) => (
                  <li key={row.code}>
                    <span className="font-medium">{codeLabel(row.code)}</span> (
                    {quantity(row.evidence_count)} {row.evidence_count === 1 ? 'case' : 'cases'}):{' '}
                    {codeLabel(`${row.code}_ADVICE`)}
                  </li>
                ))}
              </ul>
            ) : (
              <Empty>No suggestion is supported by these trades.</Empty>
            )}
          </Subsection>
          <Subsection title="Saved rule comparisons for this period">
            {!data.replay_comparisons.length && (
              <Empty>No saved comparison covers the whole of this period.</Empty>
            )}
            {data.replay_comparisons.map((row, index) => (
              <div key={row.experiment_id} className="space-y-3">
                {data.replay_comparisons.length > 1 && <Note>Comparison {index + 1}</Note>}
                <ReplayResults result={row.result} />
              </div>
            ))}
          </Subsection>
        </>
      )}
    </Section>
  )
}
