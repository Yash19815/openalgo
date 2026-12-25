import { useQuery } from '@tanstack/react-query'
import { niftyKeys, type PcrStatus, readNifty } from './api'
import { codeLabel } from './labels'
import { Facts, Panel } from './parts'

const IST = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Kolkata',
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
})

function istTime(value: string | null | undefined, fallback: string) {
  return value ? `${IST.format(new Date(value))} IST` : fallback
}

/** Rounded down, so 0.998 never reads as the 1.00 level it is below. */
function ratio(value: number) {
  return (Math.floor(value * 100 + 1e-9) / 100).toFixed(2)
}

/** The scheduled put-call ratio that entries use, or why there is none. */
export function PcrPanel() {
  const query = useQuery({
    queryKey: [...niftyKeys.all, 'pcr'],
    queryFn: () => readNifty<PcrStatus>('pcr'),
    refetchInterval: 30_000,
  })
  return (
    <Panel title="Put-call ratio (PCR)">
      {query.isPending ? (
        <output>Loading put-call ratio…</output>
      ) : query.error ? (
        <p role="alert">{query.error.message}</p>
      ) : (
        <>
          <Facts
            rows={[
              [
                'PCR',
                typeof query.data.value === 'number' ? ratio(query.data.value) : 'Unavailable',
              ],
              ['Reading taken', istTime(query.data.taken_at, 'Unavailable')],
              ['Next reading', istTime(query.data.next_reading_at, 'Not scheduled')],
            ]}
          />
          {query.data.reason && <p>{codeLabel(query.data.reason)}</p>}
        </>
      )}
    </Panel>
  )
}
