import { useQuery } from '@tanstack/react-query'
import { niftyKeys, type PcrStatus, readNifty } from './api'
import { dateTime, MISSING, ratio } from './format'
import { codeLabel } from './labels'
import { Failure, Loading, Note, Section, Stats } from './parts'

function istTime(value: string | null | undefined, missing = MISSING) {
  return value ? `${dateTime(value)} IST` : missing
}

/** The scheduled put-call ratio that entries use, or why there is none. */
export function PcrPanel() {
  const query = useQuery({
    queryKey: [...niftyKeys.all, 'pcr'],
    queryFn: () => readNifty<PcrStatus>('pcr'),
    refetchInterval: 30_000,
  })
  return (
    <Section
      title="Put-call ratio (PCR)"
      description="Read from option open interest every 10 minutes. New entries use the latest reading."
    >
      {query.isPending ? (
        <Loading label="Loading put-call ratio" rows={1} />
      ) : query.error ? (
        <Failure error={query.error} onRetry={() => query.refetch()} />
      ) : (
        <>
          <Stats
            items={[
              {
                label: query.data.strikes
                  ? `Current reading, ${query.data.strikes} strikes`
                  : 'Current reading',
                value: ratio(query.data.value),
                detail: query.data.taken_at
                  ? `Taken ${istTime(query.data.taken_at)}`
                  : 'No reading yet today',
              },
              {
                label: 'Whole option chain',
                value: ratio(query.data.chain_value),
                detail: 'For information only. Entries do not use it.',
              },
              {
                label: 'Next reading',
                value: istTime(query.data.next_reading_at, 'Not scheduled'),
              },
            ]}
          />
          {query.data.reason && <Note>{codeLabel(query.data.reason)}</Note>}
        </>
      )}
    </Section>
  )
}
