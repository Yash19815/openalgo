import { useMutation, useQuery } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { niftyKeys, queueExecutionResearch, readNifty } from './api'
import { amount, dateTime, quantity } from './format'
import { codeLabel, statusLabel } from './labels'
import { Actions, DataTable, Failure, Note, Pnl, Status, Subsection } from './parts'

interface Split {
  kind: string
  status: string
  missing?: string[]
  rejections?: { at: string; code: string }[]
  performance: { total_net: string; maximum_drawdown: string; trades: number } | null
}

export interface ReplayResult {
  variants?: { name: string; splits: Split[] }[]
  status?: string
  assumptions?: string[]
}

interface ExecutionResult {
  status: string
  sha256: string | null
  result: ReplayResult | null
}

/** One row per rule set and period. A period with missing data has no figures at all. */
export function ReplayResults({ result }: { result: ReplayResult }) {
  const rows = (result.variants ?? []).flatMap((variant) =>
    variant.splits.map((split) => ({ name: variant.name, split }))
  )
  return (
    <>
      {result.status && !result.variants && (
        <Note>{codeLabel(result.status)}. No profit or loss was worked out.</Note>
      )}
      {result.variants && (
        <DataTable
          label="Rule comparison results"
          empty="No results were recorded."
          rows={rows}
          rowKey={({ name, split }) => `${name}-${split.kind}`}
          columns={[
            { header: 'Rules', cell: ({ name }) => codeLabel(name) },
            { header: 'Period', cell: ({ split }) => codeLabel(split.kind) },
            {
              header: 'Trades',
              numeric: true,
              cell: ({ split }) => quantity(split.performance?.trades),
            },
            {
              header: 'Net P&L (₹)',
              numeric: true,
              cell: ({ split }) => <Pnl value={split.performance?.total_net} />,
            },
            {
              header: 'Maximum drawdown (₹)',
              numeric: true,
              cell: ({ split }) => amount(split.performance?.maximum_drawdown),
            },
            {
              header: 'Result',
              wrap: true,
              cell: ({ split }) => (
                <div className="space-y-1">
                  <div>{statusLabel(split.status)}</div>
                  {split.missing?.map((code) => (
                    <div key={code} className="text-xs text-muted-foreground">
                      {codeLabel(code)}
                    </div>
                  ))}
                  {split.rejections && split.rejections.length > 0 && (
                    <details className="text-xs">
                      <summary className="cursor-pointer">
                        {quantity(split.rejections.length)} entries refused
                      </summary>
                      <ul className="mt-1 max-h-48 space-y-1 overflow-y-auto">
                        {split.rejections.map((row, index) => (
                          <li key={`${row.at}-${row.code}-${index}`}>
                            {dateTime(row.at)}: {codeLabel(row.code)}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </div>
              ),
            },
          ]}
        />
      )}
      {result.assumptions && result.assumptions.length > 0 && (
        <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
          {result.assumptions.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
    </>
  )
}

export function ExecutionComparison({ id }: { id: string }) {
  const query = useQuery({
    queryKey: [...niftyKeys.all, 'execution', id],
    queryFn: () => readNifty<ExecutionResult | null>(`research/experiments/${id}/execution`),
    retry: false,
    refetchInterval: 5000,
  })
  const run = useMutation({
    mutationFn: () => queueExecutionResearch(id),
    retry: false,
    onSuccess: () => query.refetch(),
  })
  const data = query.isError ? undefined : query.data
  return (
    <Subsection
      title="Compare three sets of rules"
      note="Baseline has no profit lock, current rules keep it, and experimental uses the settings in this experiment. All three replay the same recorded data, and each period starts with ₹20,000. No active settings change."
    >
      <Actions>
        <Button
          variant="outline"
          disabled={query.isFetching || run.isPending || run.isError || query.isError || !!data}
          onClick={() => run.mutate()}
        >
          Run comparison
        </Button>
        <Button
          variant="outline"
          disabled={query.isFetching || run.isPending}
          onClick={async () => {
            const fresh = await query.refetch()
            if (!fresh.isError) run.reset()
          }}
        >
          Refresh result
        </Button>
      </Actions>
      {run.isError && (
        <Failure>
          Request outcome unknown. Refresh the result before you run the comparison again.
        </Failure>
      )}
      {query.isError && (
        <Failure>The saved comparison is unavailable or did not pass its data check.</Failure>
      )}
      {data && (
        <Status>
          {codeLabel(data.status)}.
          {data.status !== 'COMPLETE' && ' The research worker must be running on your server.'}
        </Status>
      )}
      {data?.result && <ReplayResults result={data.result} />}
    </Subsection>
  )
}
