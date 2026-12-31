import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { type DataRecord, type NiftyStatus, niftyKeys, type RiskOverview, readNifty } from './api'
import {
  amount,
  calendarDate,
  dateTime,
  decimal,
  MISSING,
  type Numeric,
  percent,
  quantity,
  ratio,
  rupees,
} from './format'
import { codeLabel, indicatorLabel, statusLabel } from './labels'
import {
  DataTable,
  DetailList,
  Empty,
  Failure,
  Loading,
  Note,
  Pnl,
  Reasons,
  Section,
  type Stat,
  Stats,
  StatusBadge,
  Subsection,
  When,
  yesNo,
} from './parts'

/** A nested object from the API, or an empty one when it is absent. */
function record(value: unknown): DataRecord {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as DataRecord) : {}
}
const list = <T,>(value: unknown) => (Array.isArray(value) ? (value as T[]) : [])
const words = (value: unknown) => (typeof value === 'string' && value ? value : null)

function useResource<T>(name: string) {
  return useQuery({
    queryKey: [...niftyKeys.all, name],
    queryFn: () => readNifty<T>(name),
    refetchInterval: 30_000,
  })
}

function Resource<T>({
  name,
  title,
  description,
  actions,
  children,
}: {
  name: string
  title: string
  description?: string
  actions?: ReactNode
  children: (data: T) => ReactNode
}) {
  const query = useResource<T>(name)
  return (
    <Section title={title} description={description} actions={actions}>
      {query.isPending ? (
        <Loading label={`Loading ${title.toLowerCase()}`} />
      ) : query.error ? (
        <Failure error={query.error} onRetry={() => query.refetch()} retrying={query.isFetching} />
      ) : (
        children(query.data)
      )}
    </Section>
  )
}

// Market ----------------------------------------------------------------------

interface Observation {
  instrument?: { symbol?: string; expiry?: string | null }
  ltp: Numeric
  volume: Numeric
  oi: Numeric
  source_time: string | null
  feed_latency_ms: number | null
  status: string
  reasons: string[]
}

export function MarketPanel() {
  return (
    <Resource<{
      spot?: Observation | null
      future?: Observation | null
      master_freshness?: string
    }>
      name="market"
      title="NIFTY spot and future"
      description="Prices from your broker's live feed."
    >
      {({ spot, future, master_freshness }) => {
        const rows = [
          { name: 'NIFTY 50 spot', data: spot },
          { name: 'Nearest future', data: future },
        ]
        // An index has no volume or open interest of its own; that is not missing data.
        const traded = (row: (typeof rows)[number], field: 'volume' | 'oi') =>
          quantity(row.data?.[field], row.data && row === rows[0] ? 'Not applicable' : MISSING)
        return (
          <>
            <DataTable
              label="NIFTY spot and future"
              empty=""
              rows={rows}
              rowKey={(row) => row.name}
              columns={[
                {
                  header: 'Instrument',
                  cell: (row) => (
                    <div>
                      <div className="font-medium">{row.name}</div>
                      {row.data?.instrument?.expiry && (
                        <div className="text-xs text-muted-foreground">
                          Expires {calendarDate(row.data.instrument.expiry)}
                        </div>
                      )}
                    </div>
                  ),
                },
                { header: 'Last price', numeric: true, cell: (row) => amount(row.data?.ltp) },
                { header: 'Volume', numeric: true, cell: (row) => traded(row, 'volume') },
                { header: 'Open interest', numeric: true, cell: (row) => traded(row, 'oi') },
                {
                  header: 'Price time (IST)',
                  cell: (row) => <When at={row.data?.source_time} seconds />,
                },
                {
                  header: 'Feed delay',
                  numeric: true,
                  cell: (row) =>
                    row.data?.feed_latency_ms == null
                      ? MISSING
                      : `${quantity(row.data.feed_latency_ms)} ms`,
                },
                {
                  header: 'Status',
                  wrap: true,
                  cell: (row) =>
                    row.data?.reasons?.length
                      ? row.data.reasons.map(codeLabel).join('. ')
                      : statusLabel(row.data?.status),
                },
              ]}
            />
            {master_freshness && master_freshness !== 'VERIFIED' && (
              <Note>Today&apos;s contract list is not verified yet, so entries wait for it.</Note>
            )}
          </>
        )
      }}
    </Resource>
  )
}

// Account ---------------------------------------------------------------------

interface Performance {
  account?: {
    equity: string
    available: string
    starting_day_equity: string
    realized_day: string
    day: string
    daily_entries: number
    updated_at: string
  }
  trades?: number
  wins?: number
  win_rate?: number | null
  realized_total?: string
  best?: string | null
  worst?: string | null
}

export function AccountSummary() {
  return (
    <Resource<Performance>
      name="performance"
      title="Sandbox account"
      description="Values open positions at cost, not at the current price."
    >
      {({ account, trades, wins, win_rate, realized_total, best, worst }) =>
        account ? (
          <Stats
            items={[
              {
                label: 'Account value (₹)',
                value: amount(account.equity),
                detail: `Available ${rupees(account.available)}`,
              },
              {
                label: "Today's realized P&L (₹)",
                value: <Pnl value={account.realized_day} />,
                detail: `${quantity(account.daily_entries)} entries on ${calendarDate(account.day)}`,
              },
              {
                label: 'Total realized P&L (₹)',
                value: <Pnl value={realized_total} />,
                detail: `${quantity(trades)} closed trades`,
              },
              {
                label: 'Win rate',
                value: trades ? percent(win_rate) : 'No trades',
                detail: trades ? (
                  <>
                    {quantity(wins)} of {quantity(trades)} trades. Best <Pnl value={best} />, worst{' '}
                    <Pnl value={worst} />
                  </>
                ) : undefined,
              },
            ]}
          />
        ) : (
          <Empty>Sandbox account figures are not available yet.</Empty>
        )
      }
    </Resource>
  )
}

// Indicators ------------------------------------------------------------------

/** An indicator's reading in the units a chart shows it in. */
function reading(name: string, value: unknown, readiness: DataRecord): string {
  const parts = record(value) as Record<string, Numeric>
  if (name === 'pcr' && typeof value === 'number') {
    const strikes = list(readiness.strikes).length
    return strikes
      ? `${ratio(value)} over ${strikes} strikes (whole chain ${ratio(readiness.chain_value as Numeric)}, information only)`
      : ratio(value)
  }
  if (typeof value === 'number' || typeof value === 'string') return amount(value)
  if (name === 'supertrend' && 'value' in parts)
    return `${amount(parts.value)} (${amount(parts.distance)} from price)`
  if (name === 'macd' && 'histogram' in parts)
    return 'line' in parts
      ? `Histogram ${amount(parts.histogram)} (line ${amount(parts.line)}, signal ${amount(parts.signal)})`
      : `Histogram ${amount(parts.histogram)}`
  if (name === 'adx' && 'adx' in parts)
    return `${amount(parts.adx)} (+DI ${amount(parts.plus_di)}, -DI ${amount(parts.minus_di)})`
  return MISSING
}

const GATES: Record<string, string> = { PASS: 'Pass', FAIL: 'Fail', UNAVAILABLE: 'No data' }

function direction(value: unknown) {
  if (value === 1) return 'Bullish'
  if (value === -1) return 'Bearish'
  return value === 0 ? 'Neutral' : MISSING
}

const INDICATOR_ORDER = ['supertrend', 'macd', 'adx', 'vwap', 'pcr']

function ordered(value: unknown): [string, DataRecord][] {
  const at = (name: string) => {
    const index = INDICATOR_ORDER.indexOf(name)
    return index < 0 ? INDICATOR_ORDER.length : index
  }
  return Object.entries(record(value))
    .map(([name, row]): [string, DataRecord] => [name, record(row)])
    .sort(([a], [b]) => at(a) - at(b))
}

export function IndicatorsPanel() {
  return (
    <Resource<DataRecord>
      name="indicators"
      title="Indicator checks"
      description="The five indicators behind the latest assessment. All of them must pass before an entry."
    >
      {(data) => {
        const states = ordered(data.indicator_states)
        if (!states.length)
          return (
            <Empty>
              No assessment recorded yet. Indicator readings appear after the first one.
            </Empty>
          )
        const strength = record(data.confidence)
        const contributions = ordered(strength.contributions)
        return (
          <>
            <DataTable
              label="Indicator checks"
              empty=""
              rows={states}
              rowKey={([name]) => name}
              columns={[
                { header: 'Indicator', cell: ([name]) => indicatorLabel(name) },
                {
                  header: 'Reading',
                  numeric: true,
                  cell: ([name, state]) => reading(name, state.value, record(data.pcr_readiness)),
                },
                { header: 'Direction', cell: ([, state]) => direction(state.direction) },
                {
                  header: 'Check',
                  cell: ([, state]) =>
                    typeof state.gate === 'string'
                      ? (GATES[state.gate] ?? codeLabel(state.gate))
                      : MISSING,
                },
                {
                  header: 'Candle time (IST)',
                  cell: ([, state]) => <When at={words(state.timestamp)} />,
                },
                {
                  header: 'Note',
                  wrap: true,
                  cell: ([, state]) => (words(state.reason) ? codeLabel(String(state.reason)) : ''),
                },
              ]}
            />
            {contributions.length > 0 && (
              <Subsection
                title="Signal strength"
                note="A research score out of 100. It is not a calibrated win probability. Targets are set on the option premium."
              >
                <DetailList
                  rows={[
                    ['Score', decimal(strength.score as Numeric)],
                    ['Target above entry', percent(strength.target_fraction as Numeric)],
                  ]}
                />
                <DataTable
                  label="Signal strength by indicator"
                  empty=""
                  rows={contributions}
                  rowKey={([name]) => name}
                  columns={[
                    { header: 'Indicator', cell: ([name]) => indicatorLabel(name) },
                    {
                      header: 'Strength',
                      numeric: true,
                      cell: ([, row]) => percent(row.normalized as Numeric),
                    },
                    {
                      header: 'Weight',
                      numeric: true,
                      cell: ([, row]) => percent(row.weight as Numeric, MISSING, 0),
                    },
                    {
                      header: 'Points',
                      numeric: true,
                      cell: ([, row]) => amount(row.points as Numeric),
                    },
                    {
                      header: 'How it is scored',
                      wrap: true,
                      cell: ([, row]) => words(row.explanation) ?? '',
                    },
                  ]}
                />
              </Subsection>
            )}
          </>
        )
      }}
    </Resource>
  )
}

// Signals ---------------------------------------------------------------------

interface Decision {
  decision_id: string
  timestamp: string | null
  timeframe?: number
  side?: string | null
  bias?: string | null
  eligible?: boolean
  confidence_score?: number | null
  target_fraction?: string | null
  final_action?: string | null
  reasons?: string[]
  snapshot?: { price?: number } | null
}

const SIDES: Record<string, string> = { CE: 'Call (CE)', PE: 'Put (PE)' }

export function DecisionsPanel({ limit, actions }: { limit?: number; actions?: ReactNode }) {
  return (
    <Resource<Decision[]>
      name="signals"
      title={limit ? 'Latest signal decisions' : 'Signal decisions'}
      description="What the strategy decided at each completed candle, and why."
      actions={actions}
    >
      {(data) => (
        <DataTable
          label="Signal decisions"
          empty="No signal decisions recorded yet."
          rows={list<Decision>(data).slice(0, limit)}
          rowKey={(row, index) => row.decision_id ?? index}
          columns={[
            { header: 'Candle time (IST)', cell: (row) => <When at={row.timestamp} /> },
            {
              header: 'Decision',
              cell: (row) => (
                <StatusBadge
                  status={row.final_action ?? (row.eligible ? 'CANDIDATE' : 'NO_TRADE')}
                  tone={row.eligible ? 'default' : 'secondary'}
                />
              ),
            },
            {
              header: 'Side',
              cell: (row) => (row.side ? (SIDES[row.side] ?? row.side) : 'None'),
            },
            { header: 'Trend', cell: (row) => statusLabel(row.bias) },
            { header: 'NIFTY future', numeric: true, cell: (row) => amount(row.snapshot?.price) },
            {
              header: 'Strength',
              numeric: true,
              cell: (row) => decimal(row.confidence_score, 'Not scored'),
            },
            {
              header: 'Target',
              numeric: true,
              cell: (row) => percent(row.target_fraction, 'Not set'),
            },
            {
              header: 'Reasons',
              wrap: true,
              cell: (row) => (
                <Reasons
                  codes={list<string>(row.reasons)}
                  empty={row.eligible ? 'All checks passed' : 'No reason recorded'}
                  label="Decision reasons"
                />
              ),
            },
          ]}
        />
      )}
    </Resource>
  )
}

// Positions, orders and trades ------------------------------------------------

interface Position {
  symbol: string
  token: string
  quantity: number
  entry_price: string
  opened_at: string
  stop_price?: string | null
  target_price?: string | null
  highest_bid?: string | null
  trailing_active?: boolean | null
  trailing_distance_points?: string | null
  exit_reason?: string | null
  exit_state?: string | null
  protection?: DataRecord | null
}

export function PositionsPanel() {
  return (
    <Resource<Position[]> name="positions" title="Open positions">
      {(data) => (
        <DataTable
          label="Open positions"
          empty="No open sandbox positions."
          rows={list<Position>(data)}
          rowKey={(row) => row.token}
          columns={[
            { header: 'Contract', cell: (row) => row.symbol },
            {
              header: 'Status',
              cell: (row) => (
                <div className="space-y-1">
                  <StatusBadge status={row.exit_state ?? 'OPEN'} />
                  {row.exit_reason && (
                    <div className="text-xs text-muted-foreground">
                      {codeLabel(row.exit_reason)}
                    </div>
                  )}
                </div>
              ),
            },
            { header: 'Quantity', numeric: true, cell: (row) => quantity(row.quantity) },
            { header: 'Entry (₹)', numeric: true, cell: (row) => amount(row.entry_price) },
            { header: 'Highest bid (₹)', numeric: true, cell: (row) => amount(row.highest_bid) },
            { header: 'Stop (₹)', numeric: true, cell: (row) => amount(row.stop_price) },
            { header: 'Target (₹)', numeric: true, cell: (row) => amount(row.target_price) },
            {
              header: 'Estimated net P&L (₹)',
              numeric: true,
              cell: (row) => <Pnl value={record(row.protection).estimated_net as Numeric} />,
            },
            {
              header: 'Trailing stop',
              cell: (row) =>
                row.trailing_active
                  ? `On, ${decimal(row.trailing_distance_points)} points behind`
                  : 'Not started',
            },
            {
              header: 'Profit lock',
              cell: (row) => (record(row.protection).profit_lock_active ? 'On' : 'Not started'),
            },
            { header: 'Opened (IST)', cell: (row) => <When at={row.opened_at} /> },
          ]}
        />
      )}
    </Resource>
  )
}

interface Order {
  order_id: string
  side: string
  symbol: string
  quantity: number
  status: string
  reason: string | null
  price: string | null
  fees: string | null
  expires_at: string | null
  created_at: string
  resolved_at: string | null
}

export const sideLabel = (side: string) =>
  side === 'BUY' ? 'Buy' : side === 'SELL' ? 'Sell' : statusLabel(side)

export function OrdersPanel() {
  return (
    <Resource<Order[]> name="orders" title="Orders">
      {(data) => (
        <DataTable
          label="Orders"
          empty="No sandbox orders yet."
          rows={list<Order>(data)}
          rowKey={(row) => row.order_id}
          columns={[
            { header: 'Placed (IST)', cell: (row) => <When at={row.created_at} seconds /> },
            { header: 'Side', cell: (row) => sideLabel(row.side) },
            { header: 'Contract', cell: (row) => row.symbol },
            { header: 'Quantity', numeric: true, cell: (row) => quantity(row.quantity) },
            {
              header: 'Fill price (₹)',
              numeric: true,
              cell: (row) => amount(row.price, row.status === 'PENDING' ? 'Pending' : 'Not filled'),
            },
            {
              header: 'Charges (₹)',
              numeric: true,
              cell: (row) => (row.price == null ? 'Not filled' : amount(row.fees)),
            },
            { header: 'Status', cell: (row) => <StatusBadge status={row.status} /> },
            {
              header: 'Completed (IST)',
              cell: (row) => <When at={row.resolved_at} seconds missing="Pending" />,
            },
            {
              header: 'Reason',
              wrap: true,
              cell: (row) => (row.reason ? codeLabel(row.reason) : ''),
            },
          ]}
        />
      )}
    </Resource>
  )
}

interface Trade {
  symbol: string
  quantity: number
  entry_price: string
  exit_price: string
  gross: string
  fees: string
  net: string
  reason: string | null
  opened_at: string
  closed_at: string
}

export function TradesPanel() {
  return (
    <Resource<Trade[]>
      name="trades"
      title="Closed trades"
      description="Net P&L is after estimated charges."
    >
      {(data) => (
        <DataTable
          label="Closed trades"
          empty="No closed sandbox trades yet."
          rows={list<Trade>(data)}
          rowKey={(row, index) => `${row.closed_at}:${row.symbol}:${index}`}
          columns={[
            { header: 'Closed (IST)', cell: (row) => <When at={row.closed_at} /> },
            { header: 'Contract', cell: (row) => row.symbol },
            { header: 'Quantity', numeric: true, cell: (row) => quantity(row.quantity) },
            { header: 'Entry (₹)', numeric: true, cell: (row) => amount(row.entry_price) },
            { header: 'Exit (₹)', numeric: true, cell: (row) => amount(row.exit_price) },
            { header: 'Gross P&L (₹)', numeric: true, cell: (row) => <Pnl value={row.gross} /> },
            { header: 'Charges (₹)', numeric: true, cell: (row) => amount(row.fees) },
            { header: 'Net P&L (₹)', numeric: true, cell: (row) => <Pnl value={row.net} /> },
            { header: 'Exit reason', cell: (row) => statusLabel(row.reason, 'Not recorded') },
            { header: 'Opened (IST)', cell: (row) => <When at={row.opened_at} /> },
          ]}
        />
      )}
    </Resource>
  )
}

// Risk ------------------------------------------------------------------------

/** How much of each limit is used, beside the limit itself. */
export function RiskLimitsPanel() {
  return (
    <Resource<RiskOverview & { account?: Performance['account']; configuration?: DataRecord }>
      name="risk"
      title="Risk limits"
      description="Limits come from Settings. Position size and entry checks apply them before every order."
    >
      {(data) => {
        const { account, configuration: limits, entry_locks: locks } = data
        if (!account || !limits) return <Empty>Risk limits are not available yet.</Empty>
        const dailyLimit = Number(account.starting_day_equity) * Number(limits.daily_loss_fraction)
        const stats: Stat[] = [
          {
            label: "Today's realized P&L (₹)",
            value: <Pnl value={account.realized_day} />,
            detail: `Loss limit ${rupees(dailyLimit)}`,
          },
          {
            label: 'Entries today',
            value: `${quantity(account.daily_entries)} of ${quantity(limits.max_daily_entries as Numeric)}`,
          },
          {
            label: "This month's realized P&L (₹)",
            value: <Pnl value={locks?.month.realized_net} />,
            detail: `Loss limit ${rupees(limits.monthly_loss_limit as Numeric)}`,
          },
          {
            label: 'Available capital (₹)',
            value: amount(account.available),
            detail: `Account value ${rupees(account.equity)}`,
          },
        ]
        return (
          <>
            <Stats items={stats} />
            <DetailList
              rows={[
                ['Kill switch', data.killed ? 'On' : 'Off'],
                ['Locked for the day', yesNo(data.daily_locked)],
                ['Largest planned loss per trade', rupees(limits.max_planned_loss as Numeric)],
                [
                  'Smallest projected net reward',
                  rupees(limits.min_projected_net_reward as Numeric),
                ],
                ['Most lots per trade', quantity(limits.max_lots as Numeric)],
                ['Open positions allowed', quantity(limits.max_positions as Numeric)],
                ['Stop loss below entry', percent(limits.premium_stop as Numeric)],
                ['Longest holding time', `${quantity(limits.max_hold_minutes as Numeric)} minutes`],
                ['Account reconciled', yesNo(data.account_reconciled)],
                ['Account updated (IST)', dateTime(account.updated_at)],
              ]}
            />
          </>
        )
      }}
    </Resource>
  )
}

// Startup readiness -----------------------------------------------------------

/** What each check means, for the ones the backend explains in its own terms. */
const READINESS: Record<string, string> = {
  STRICT_FILL_PROFILE:
    'Sandbox fills come only from the quoted bid and ask. The last traded price is never used.',
  ISOLATED_PAPER_ACCOUNT:
    'This strategy has its own capital, separate from OpenAlgo Sandbox funds.',
  AUTOMATION_LOOP: 'Choose Connect monitor in the Overview section, then wait for its first check.',
}

export function ReadinessPanel({ status }: { status: NiftyStatus | undefined }) {
  const items = (status?.readiness ?? []).map((item) =>
    typeof item === 'string' ? { code: item, ready: false, detail: undefined } : item
  )
  return (
    <Section
      title="Startup checks"
      description="Every check must be ready before new sandbox entries can start."
    >
      <DataTable
        label="Startup checks"
        empty="Startup checks are not available yet."
        rows={items}
        rowKey={(item) => item.code}
        columns={[
          { header: 'Check', cell: (item) => codeLabel(item.code) },
          { header: 'State', cell: (item) => (item.ready ? 'Ready' : 'Waiting') },
          {
            header: 'Detail',
            wrap: true,
            cell: (item) => {
              const known = READINESS[item.code]
              if (item.code === 'AUTOMATION_LOOP' && item.ready) return 'Connected and checking.'
              return known ?? (item.detail ? codeLabel(item.detail) : '')
            },
          },
        ]}
      />
    </Section>
  )
}
