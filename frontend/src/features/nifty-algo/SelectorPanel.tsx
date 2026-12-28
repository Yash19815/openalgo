import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { niftyKeys, readNifty, type SelectorRecord } from './api'
import {
  amount,
  calendarDate,
  dateTimeSeconds,
  decimal,
  MISSING,
  percent,
  quantity,
  strike,
} from './format'
import { codeLabel, humanise } from './labels'
import {
  Choice,
  DataTable,
  DetailList,
  Empty,
  Failure,
  Field,
  Loading,
  Note,
  Reasons,
  Section,
  Subsection,
  When,
} from './parts'

type Report = SelectorRecord['payload']
type Ranking = NonNullable<Report['quantity_ranking']>

const FACTORS: Record<string, string> = {
  liquidity: 'Liquidity',
  spread: 'Spread',
  delta: 'Delta',
  reward_risk: 'Reward to risk',
  capital_efficiency: 'Capital use',
}

const lots = (count: number) => `${count} ${count === 1 ? 'lot' : 'lots'}`

function Proposals({ ranking, symbol }: { ranking: Ranking; symbol: (token: string) => string }) {
  const factors = [...new Set(ranking.ranking.flatMap((row) => Object.keys(row.scores)))]
  return (
    <Subsection
      title="Quantities that pass the risk limits"
      note={`Checked ${dateTimeSeconds(ranking.evaluated_at)} IST. Scores run from 0 to 100. A missing delta or open interest scores zero.`}
    >
      <DataTable
        label="Quantities that pass the risk limits"
        empty="No trade: no quantity passes the risk limits."
        rows={ranking.ranking}
        rowKey={(row) => `${row.token}:${row.lots}`}
        columns={[
          {
            header: 'Proposal',
            cell: (row) => (row === ranking.ranking[0] ? 'Selected' : 'Alternative'),
          },
          { header: 'Contract', cell: (row) => symbol(row.token) },
          { header: 'Lots', numeric: true, cell: (row) => quantity(row.lots) },
          { header: 'Quantity', numeric: true, cell: (row) => quantity(row.quantity) },
          { header: 'Score', numeric: true, cell: (row) => amount(row.total) },
          { header: 'Capital (₹)', numeric: true, cell: (row) => amount(row.capital_required) },
          { header: 'Planned loss (₹)', numeric: true, cell: (row) => amount(row.planned_loss) },
          {
            header: 'Projected net reward (₹)',
            numeric: true,
            cell: (row) => amount(row.projected_net_reward),
          },
        ]}
      />
      {ranking.ranking.length > 0 && (
        <DataTable
          label="How each proposal scored"
          empty=""
          rows={ranking.ranking}
          rowKey={(row) => `${row.token}:${row.lots}`}
          columns={[
            {
              header: 'Scoring detail',
              cell: (row) => `${symbol(row.token)}, ${lots(row.lots)}`,
            },
            ...factors.map((name) => ({
              header: FACTORS[name] ?? humanise(name),
              numeric: true,
              cell: (row: Ranking['ranking'][number]) =>
                (name === 'delta' && !row.coverage.delta) ||
                (name === 'liquidity' && row.coverage.open_interest === false)
                  ? `${percent(row.scores[name])} (data missing)`
                  : percent(row.scores[name]),
            })),
            {
              header: 'Open interest',
              numeric: true,
              cell: (row) => quantity(row.inputs?.open_interest),
            },
            {
              header: 'Volume counted',
              numeric: true,
              cell: (row) => quantity(row.inputs?.oi_capped_volume),
            },
          ]}
        />
      )}
      {ranking.rejections.length > 0 && (
        <ul
          className="list-disc space-y-1 pl-5 text-sm"
          aria-label="Quantities that were not allowed"
        >
          {ranking.rejections.map((row) => (
            <li key={`${row.token}:${row.lots}:${row.reason}`}>
              {row.token ? symbol(row.token) : 'No contract'}, {lots(row.lots)}:{' '}
              {codeLabel(row.reason)}
            </li>
          ))}
        </ul>
      )}
    </Subsection>
  )
}

export function SelectorPanel() {
  const [mode, setMode] = useState<'PAPER' | 'SHADOW'>('PAPER')
  const query = useQuery({
    queryKey: [...niftyKeys.all, 'selector', mode],
    queryFn: () => readNifty<SelectorRecord | null>(`selector?mode=${mode}`),
    refetchInterval: 15_000,
  })
  const report = query.data?.payload
  const symbol = (token: string) =>
    report?.candidates.find((item) => item.instrument.token === token)?.instrument.symbol ??
    'Contract not in this list'
  return (
    <Section
      title="Smart contract selector"
      description="How the last contract choice was made. A rank does not authorize an order: position size, costs and every entry check still apply."
    >
      <Field id="nifty-selector-mode" label="Show choices for" className="max-w-xs">
        <Choice
          id="nifty-selector-mode"
          value={mode}
          options={[
            ['PAPER', 'Sandbox'],
            ['SHADOW', 'Shadow'],
          ]}
          onChange={(value) => setMode(value === 'SHADOW' ? 'SHADOW' : 'PAPER')}
        />
      </Field>
      {query.error ? (
        <Failure
          error={query.error}
          onRetry={() => query.refetch()}
          retrying={query.isFetching}
          retryLabel="Reload contract choices"
        />
      ) : query.isPending ? (
        <Loading label="Loading contract choices" />
      ) : !query.data ? (
        <Empty>No contract choice has been recorded for this mode yet.</Empty>
      ) : !report || !Array.isArray(report.candidates) ? (
        <Failure onRetry={() => query.refetch()} retrying={query.isFetching}>
          The recorded contract choice could not be read. Try again after the next assessment.
        </Failure>
      ) : (
        <>
          <DetailList
            rows={[
              ['Checked at (IST)', <When key="at" at={report.evaluated_at} seconds />],
              ['Expiry', calendarDate(report.expiry)],
              ['NIFTY spot', amount(report.spot_reference)],
              ['Nearest listed strike (ATM)', strike(report.atm_strike)],
            ]}
          />
          {report.reasons && report.reasons.length > 0 && (
            <Subsection title="Why no contract was chosen">
              <Reasons codes={report.reasons} empty="" label="Selector refusals" />
            </Subsection>
          )}
          {report.quantity_ranking && (
            <Proposals ranking={report.quantity_ranking} symbol={symbol} />
          )}
          <Subsection
            title="Contracts checked"
            note={
              report.ranked_tokens.length === 0 ? 'No contract passed the selector checks.' : null
            }
          >
            <DataTable
              label="Contracts checked"
              empty="No contracts were recorded for this check."
              rows={report.candidates}
              rowKey={(row, index) => `${row.instrument.token}:${index}`}
              columns={[
                {
                  header: 'Rank',
                  numeric: true,
                  cell: (row) => (row.rank === null ? 'Rejected' : String(row.rank)),
                },
                { header: 'Contract', cell: (row) => row.instrument.symbol },
                {
                  header: 'Strike',
                  numeric: true,
                  cell: (row) => strike(row.instrument.strike),
                },
                { header: 'Moneyness', cell: (row) => row.moneyness || MISSING },
                {
                  header: 'Bid / ask',
                  numeric: true,
                  cell: (row) =>
                    row.quote ? `${amount(row.quote.bid)} / ${amount(row.quote.ask)}` : null,
                },
                {
                  header: 'Bid / ask quantity',
                  numeric: true,
                  cell: (row) =>
                    row.quote
                      ? `${quantity(row.quote.bid_size)} / ${quantity(row.quote.ask_size)}`
                      : null,
                },
                {
                  header: 'Volume',
                  numeric: true,
                  cell: (row) => (row.quote ? quantity(row.quote.volume) : null),
                },
                {
                  header: 'Quote time (IST)',
                  cell: (row) =>
                    row.quote ? <When at={row.quote.source_time} seconds /> : 'No quote recorded.',
                },
                {
                  header: 'Lot / tick size',
                  numeric: true,
                  cell: (row) =>
                    `${quantity(row.instrument.lot_size)} / ${decimal(row.instrument.tick_size)}`,
                },
                {
                  header: 'Result',
                  wrap: true,
                  cell: (row) => (
                    <Reasons
                      codes={row.reasons}
                      empty="Passed the selector checks"
                      label={`Rejections for ${row.instrument.symbol}`}
                    />
                  ),
                },
              ]}
            />
            {report.omitted_candidates > 0 && (
              <Note>
                {quantity(report.omitted_candidates)} more contracts were checked and are omitted
                from this list.
              </Note>
            )}
          </Subsection>
        </>
      )}
    </Section>
  )
}
