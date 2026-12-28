import { useQuery } from '@tanstack/react-query'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { type DataRecord, niftyKeys, readNifty } from './api'
import {
  amount,
  calendarDate,
  decimal,
  duration,
  MISSING,
  type Numeric,
  percent,
  quantity,
  strike,
} from './format'
import { settingRows } from './KeySettings'
import { codeLabel, statusLabel } from './labels'
import {
  DataTable,
  DetailList,
  Empty,
  Failure,
  Loading,
  Note,
  Pnl,
  Reasons,
  Subsection,
  When,
} from './parts'

interface Quote {
  bid?: Numeric
  ask?: Numeric
  bid_size?: Numeric
  ask_size?: Numeric
  ltp?: Numeric
  volume?: Numeric
}

interface FillQuality {
  reason?: string
  spread_points?: Numeric
  spread_bps?: Numeric
  adverse_slippage_points?: Numeric
  modeled_slippage_points?: Numeric
  slippage_model_difference?: Numeric
  source_time?: string | null
}

/** GET /analytics/trades/<id>. Older trades hold less, so every part may be absent. */
interface Trade {
  instrument?: { symbol?: string; strike?: Numeric; expiry?: string; kind?: string }
  quantity?: number
  entry_price?: Numeric
  exit_price?: Numeric
  gross?: Numeric
  fees?: Numeric
  net?: Numeric
  planned_risk?: Numeric
  reason?: string | null
  opened_at?: string
  closed_at?: string
  configuration?: DataRecord | null
  entry_observation?: Quote | null
  exit_observation?: Quote | null
  execution_quality?: { entry?: FillQuality | null; exit?: FillQuality | null } | null
  exit_effectiveness?: {
    mfe_gross?: Numeric
    mae_gross?: Numeric
    gross_profit_capture?: Numeric
    coverage?: {
      observation_count?: number
      max_observation_gap_seconds?: Numeric
      highest_bid?: Numeric
      lowest_bid?: Numeric
    }
  } | null
  protection?: {
    initial_stop?: Numeric
    stop_price?: Numeric
    target_price?: Numeric
    target_fraction?: Numeric
    trailing_active?: boolean
    trailing_stop?: Numeric
    profit_lock_active?: boolean
    profit_floor_stop?: Numeric
  } | null
  signal?: {
    side?: string
    timestamp?: string
    confidence?: { score?: Numeric } | null
  } | null
  selection?: {
    lots?: Numeric
    cash_required?: Numeric
    planned_loss?: Numeric
    projected_net_reward?: Numeric
    rejections?: { lots: number; reason: string }[]
  } | null
  timeline?: { id: number; kind: string; at: string; code?: string | null }[]
  post_exit?: {
    status?: string
    reason?: string
    samples?: number
    lowest_bid?: Numeric
    highest_bid?: Numeric
    checkpoints?: Record<string, { bid?: Numeric; source_time?: string } | null>
  } | null
  limitations?: string[]
}

function Detail({ trade }: { trade: Trade }) {
  const { instrument, protection, signal, selection, post_exit: after } = trade
  const effect = trade.exit_effectiveness
  const seen = effect?.coverage?.observation_count
  const fills = [
    {
      name: 'Entry',
      price: trade.entry_price,
      quote: trade.entry_observation,
      quality: trade.execution_quality?.entry,
    },
    {
      name: 'Exit',
      price: trade.exit_price,
      quote: trade.exit_observation,
      quality: trade.execution_quality?.exit,
    },
  ]
  const checkpoints = Object.entries(after?.checkpoints ?? {}).sort(
    ([a], [b]) => Number(a) - Number(b)
  )
  return (
    <div className="space-y-6">
      <Subsection title="Result">
        <DetailList
          rows={[
            ['Net P&L (₹)', <Pnl key="net" value={trade.net} />],
            ['Exit reason', statusLabel(trade.reason, 'Not recorded')],
            ['Gross P&L (₹)', <Pnl key="gross" value={trade.gross} />],
            ['Charges (₹)', amount(trade.fees)],
            ['Entry price (₹)', amount(trade.entry_price)],
            ['Exit price (₹)', amount(trade.exit_price)],
            ['Quantity', quantity(trade.quantity)],
            ['Planned loss (₹)', amount(trade.planned_risk)],
            ['Opened (IST)', <When key="opened" at={trade.opened_at} seconds />],
            ['Closed (IST)', <When key="closed" at={trade.closed_at} seconds />],
            ['Strike', strike(instrument?.strike)],
            ['Expiry', calendarDate(instrument?.expiry)],
          ]}
        />
      </Subsection>

      <Subsection title="Signal and position size">
        <DetailList
          rows={[
            [
              'Side',
              signal?.side === 'CE' ? 'Call (CE)' : signal?.side === 'PE' ? 'Put (PE)' : MISSING,
            ],
            ['Signal candle (IST)', <When key="signal" at={signal?.timestamp} />],
            ['Signal strength', decimal(signal?.confidence?.score, 'Not scored')],
            ['Lots', quantity(selection?.lots)],
            ['Capital used (₹)', amount(selection?.cash_required)],
            ['Projected net reward (₹)', amount(selection?.projected_net_reward)],
          ]}
        />
        {selection?.rejections && selection.rejections.length > 0 && (
          <Reasons
            label="Larger quantities that were not allowed"
            empty=""
            codes={selection.rejections.map(
              (row) => `${row.lots} ${row.lots === 1 ? 'lot' : 'lots'}: ${codeLabel(row.reason)}`
            )}
          />
        )}
      </Subsection>

      <Subsection title="Stop, target and profit protection">
        <DetailList
          rows={[
            ['First stop (₹)', amount(protection?.initial_stop)],
            ['Last stop (₹)', amount(protection?.stop_price)],
            ['Target (₹)', amount(protection?.target_price)],
            ['Target above entry', percent(protection?.target_fraction)],
            [
              'Trailing stop (₹)',
              protection?.trailing_active ? amount(protection.trailing_stop) : 'Not started',
            ],
            [
              'Profit lock (₹)',
              protection?.profit_lock_active ? amount(protection.profit_floor_stop) : 'Not started',
            ],
          ]}
        />
      </Subsection>

      <Subsection
        title="Fill quality"
        note="Sandbox fills against the quote recorded at that moment. Not broker executions."
      >
        <DataTable
          label="Fill quality"
          empty=""
          rows={fills}
          rowKey={(row) => row.name}
          columns={[
            { header: 'Fill', cell: (row) => row.name },
            { header: 'Price (₹)', numeric: true, cell: (row) => amount(row.price) },
            { header: 'Bid (₹)', numeric: true, cell: (row) => amount(row.quote?.bid) },
            { header: 'Ask (₹)', numeric: true, cell: (row) => amount(row.quote?.ask) },
            {
              header: 'Bid / ask quantity',
              numeric: true,
              cell: (row) =>
                row.quote
                  ? `${quantity(row.quote.bid_size)} / ${quantity(row.quote.ask_size)}`
                  : MISSING,
            },
            {
              header: 'Spread (points)',
              numeric: true,
              cell: (row) => amount(row.quality?.spread_points),
            },
            {
              header: 'Spread (basis points)',
              numeric: true,
              cell: (row) => amount(row.quality?.spread_bps, MISSING, 1),
            },
            {
              header: 'Slippage (points)',
              numeric: true,
              cell: (row) => amount(row.quality?.adverse_slippage_points),
            },
            {
              header: 'Slippage expected (points)',
              numeric: true,
              cell: (row) => amount(row.quality?.modeled_slippage_points),
            },
            {
              header: 'Quote time (IST)',
              cell: (row) => <When at={row.quality?.source_time} seconds />,
            },
          ]}
        />
      </Subsection>

      <Subsection
        title="While the position was open"
        note={
          seen
            ? `From ${quantity(seen)} recorded bids, at most ${duration(effect?.coverage?.max_observation_gap_seconds)} apart. Prices between them are not known.`
            : 'No bids were recorded while this position was open.'
        }
      >
        {seen ? (
          <DetailList
            rows={[
              ['Best gross P&L seen (₹)', <Pnl key="mfe" value={effect?.mfe_gross} />],
              ['Worst gross P&L seen (₹)', <Pnl key="mae" value={effect?.mae_gross} />],
              ['Highest bid (₹)', amount(effect?.coverage?.highest_bid)],
              ['Lowest bid (₹)', amount(effect?.coverage?.lowest_bid)],
              ['Share of best profit kept', percent(effect?.gross_profit_capture)],
            ]}
          />
        ) : null}
      </Subsection>

      <Subsection
        title="After the exit"
        note={
          after?.reason
            ? `${codeLabel(after.reason)}.`
            : 'A better price later does not show that the exit was wrong.'
        }
      >
        {!after?.reason && after && (
          <>
            <DetailList
              rows={[
                ['Bids recorded', quantity(after.samples)],
                [
                  'Lowest / highest bid (₹)',
                  `${amount(after.lowest_bid)} / ${amount(after.highest_bid)}`,
                ],
              ]}
            />
            <DataTable
              label="Bids after the exit"
              empty="No timed bids were recorded after the exit."
              rows={checkpoints}
              rowKey={([seconds]) => seconds}
              columns={[
                { header: 'Time after exit', cell: ([seconds]) => duration(seconds) },
                { header: 'Bid (₹)', numeric: true, cell: ([, row]) => amount(row?.bid) },
                {
                  header: 'Quote time (IST)',
                  cell: ([, row]) => <When at={row?.source_time} seconds />,
                },
              ]}
            />
          </>
        )}
      </Subsection>

      <Subsection
        title="Timeline"
        note="Incidents are listed because they happened during the trade, not because they caused the result."
      >
        <DataTable
          label="Trade timeline"
          empty="No events were recorded for this trade."
          rows={trade.timeline ?? []}
          rowKey={(row) => row.id}
          columns={[
            { header: 'Time (IST)', cell: (row) => <When at={row.at} seconds /> },
            { header: 'Event', cell: (row) => codeLabel(row.kind) },
            {
              header: 'Detail',
              wrap: true,
              cell: (row) => (row.code ? codeLabel(row.code) : ''),
            },
          ]}
        />
      </Subsection>

      {trade.configuration && (
        <details className="text-sm">
          <summary className="cursor-pointer font-medium">Settings used for this trade</summary>
          <div className="mt-3">
            <DetailList rows={settingRows(trade.configuration)} />
          </div>
        </details>
      )}
      {trade.limitations?.map((line) => (
        <Note key={line}>{line}</Note>
      ))}
    </div>
  )
}

export function TradeDetail({
  tradeId,
  symbol,
  onClose,
}: {
  tradeId: number | null
  symbol?: string
  onClose: () => void
}) {
  const query = useQuery({
    queryKey: [...niftyKeys.all, 'trade-detail', tradeId],
    queryFn: () => readNifty<Trade>(`analytics/trades/${tradeId}`),
    enabled: tradeId !== null,
    retry: false,
  })
  return (
    <Dialog open={tradeId !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[85vh] grid-cols-[minmax(0,1fr)] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{symbol ?? 'Trade'}</DialogTitle>
          <DialogDescription>
            How this sandbox trade was chosen, filled and closed.
          </DialogDescription>
        </DialogHeader>
        {query.isPending ? (
          <Loading label="Loading trade details" rows={6} />
        ) : query.isError ? (
          <Failure onRetry={() => query.refetch()} retrying={query.isFetching}>
            Trade details unavailable. The stored fills could not be matched to this trade.
          </Failure>
        ) : query.data ? (
          <Detail trade={query.data} />
        ) : (
          <Empty>No details were recorded for this trade.</Empty>
        )}
      </DialogContent>
    </Dialog>
  )
}
