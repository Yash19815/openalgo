import { useQuery } from '@tanstack/react-query'
import {
  niftyKeys,
  type Opportunity,
  readNifty,
  type ShadowPosition,
  type ShadowStatus,
} from './api'
import { amount, dateTime, quantity } from './format'
import { statusLabel } from './labels'
import {
  DataTable,
  DetailList,
  Empty,
  Failure,
  Loading,
  Pnl,
  Section,
  Subsection,
  When,
} from './parts'

const KINDS: Record<string, string> = {
  MIRROR: 'Mirror of sandbox trade',
  INDEPENDENT: 'Independent shadow',
}
const kindLabel = (kind: string) => KINDS[kind] ?? statusLabel(kind)

/** A mirror repeats a sandbox trade, so its result never joins a total. */
const NonAdditive = () => (
  <span className="block text-xs text-muted-foreground">Not added to totals</span>
)

export function ShadowPanel() {
  const query = useQuery({
    queryKey: [...niftyKeys.all, 'shadow'],
    queryFn: () => readNifty<ShadowStatus>('shadow'),
    refetchInterval: 15_000,
  })
  const ledger = query.data?.ledger
  const active = query.data?.active ?? null
  const closed = (query.data?.positions ?? []).filter((row) => !row.active).slice(0, 10)
  return (
    <Section
      title="Shadow positions"
      description="Hypothetical positions that never place orders. A mirror follows a sandbox trade and is never added to totals."
    >
      {query.isPending ? (
        <Loading label="Loading shadow positions" />
      ) : query.error ? (
        <Failure error={query.error} onRetry={() => query.refetch()} />
      ) : !ledger ? (
        <Empty>Shadow positions are not available yet.</Empty>
      ) : (
        <>
          <Subsection title="Open shadow">
            {active ? (
              <DetailList
                rows={[
                  ['Type', kindLabel(active.kind)],
                  ['Contract', active.symbol],
                  ['Quantity', quantity(active.quantity)],
                  ['Entry (₹)', amount(active.entry_price)],
                  ['Stop (₹)', amount(active.protection?.stop_price)],
                  ['Target (₹)', amount(active.protection?.target_price)],
                  [
                    'Estimated net P&L (₹)',
                    <div key="net">
                      <Pnl
                        value={active.protection?.estimated_net}
                        missing="Waiting for the first bid"
                      />
                      {active.kind === 'MIRROR' && <NonAdditive />}
                    </div>,
                  ],
                  ['Profit lock', active.protection?.profit_lock_active ? 'On' : 'Not started'],
                  ['Opened (IST)', dateTime(active.opened_at)],
                ]}
              />
            ) : (
              <Empty>No open shadow position.</Empty>
            )}
          </Subsection>
          <Subsection title="Hypothetical account">
            <DetailList
              rows={[
                ['Starting capital (₹)', amount(ledger.capital)],
                ['Independent realized P&L (₹)', <Pnl key="net" value={ledger.realized_net} />],
                ['Hypothetical account value (₹)', amount(ledger.equity)],
                [
                  'Mirror P&L (₹)',
                  <div key="mirror">
                    <Pnl value={ledger.mirror_realized_net} />
                    <NonAdditive />
                  </div>,
                ],
              ]}
            />
          </Subsection>
          <Subsection title="Recently closed shadows">
            <DataTable<ShadowPosition>
              label="Recently closed shadows"
              empty="No closed shadow positions yet."
              rows={closed}
              rowKey={(row) => row.id}
              columns={[
                { header: 'Closed (IST)', cell: (row) => <When at={row.closed_at} /> },
                { header: 'Type', cell: (row) => kindLabel(row.kind) },
                { header: 'Contract', cell: (row) => row.symbol },
                { header: 'Quantity', numeric: true, cell: (row) => quantity(row.quantity) },
                { header: 'Entry (₹)', numeric: true, cell: (row) => amount(row.entry_price) },
                { header: 'Exit (₹)', numeric: true, cell: (row) => amount(row.exit_price) },
                {
                  header: 'Net P&L (₹)',
                  numeric: true,
                  cell: (row) => (
                    <>
                      <Pnl value={row.net} />
                      {!row.additive && row.kind === 'MIRROR' && (
                        <span className="font-sans">
                          <NonAdditive />
                        </span>
                      )}
                    </>
                  ),
                },
                {
                  header: 'Exit reason',
                  cell: (row) => statusLabel(row.exit_reason, 'Not recorded'),
                },
                { header: 'Status', cell: (row) => statusLabel(row.status) },
              ]}
            />
          </Subsection>
        </>
      )}
    </Section>
  )
}

export function OpportunitiesPanel() {
  const query = useQuery({
    queryKey: [...niftyKeys.all, 'research/opportunities'],
    queryFn: () => readNifty<Opportunity[]>('research/opportunities'),
    refetchInterval: 30_000,
  })
  const rows = Array.isArray(query.data) ? query.data.slice(0, 20) : []
  return (
    <Section
      title="Signals followed for research"
      description="What NIFTY did after each qualifying signal. These never place orders. Prices are index points."
    >
      {query.isPending ? (
        <Loading label="Loading followed signals" />
      ) : query.error ? (
        <Failure error={query.error} onRetry={() => query.refetch()} />
      ) : (
        <DataTable<Opportunity>
          label="Signals followed for research"
          empty="No qualifying signal has been followed yet."
          rows={rows}
          rowKey={(row) => row.opportunity_id}
          columns={[
            { header: 'Signal candle (IST)', cell: (row) => <When at={row.candle_end} /> },
            {
              header: 'Side',
              cell: (row) =>
                row.direction === 'CE'
                  ? 'Call (CE)'
                  : row.direction === 'PE'
                    ? 'Put (PE)'
                    : statusLabel(row.direction),
            },
            {
              header: 'Price at signal',
              numeric: true,
              cell: (row) => amount(row.reference_price),
            },
            { header: 'Best move', numeric: true, cell: (row) => amount(row.max_favorable) },
            { header: 'Worst move', numeric: true, cell: (row) => amount(row.max_adverse) },
            { header: 'Status', cell: (row) => statusLabel(row.status) },
            { header: 'Outcome', cell: (row) => statusLabel(row.outcome, 'Still watching') },
          ]}
        />
      )}
    </Section>
  )
}
