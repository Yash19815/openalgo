import { useQuery } from '@tanstack/react-query'
import { niftyKeys, type RiskOverview, readNifty } from './api'
import { calendarDate, calendarMonth, dateTime, rupees, signedRupees } from './format'
import { DetailList, Empty, Failure, Loading, Note, Reasons, Section, Subsection } from './parts'

export function useRiskOverview() {
  return useQuery({
    queryKey: [...niftyKeys.all, 'risk'],
    queryFn: () => readNifty<RiskOverview>('risk'),
    refetchInterval: 30_000,
  })
}

function lockState(at: string | null | undefined) {
  return at ? `Locked since ${dateTime(at)} IST` : 'Not locked'
}

export function RiskLocksPanel() {
  const query = useRiskOverview()
  const locks = query.data?.entry_locks
  const reasons = locks?.reasons ?? []
  return (
    <Section
      title="Entry locks"
      description="Locks refuse new entries only. Protective exits continue. A monthly lock stays until the next month starts in IST."
    >
      {query.isPending ? (
        <Loading label="Loading entry locks" />
      ) : query.error ? (
        <Failure error={query.error} onRetry={() => query.refetch()} />
      ) : !locks ? (
        <Empty>Entry lock state unavailable.</Empty>
      ) : (
        <>
          <Subsection title="Locks in force now">
            <Reasons
              codes={reasons}
              label="Entry locks in force"
              empty="No cooldown or monthly lock refuses new entries."
            />
          </Subsection>
          <DetailList
            rows={[
              ['Trading session', calendarDate(locks.session)],
              ['Month', calendarMonth(locks.month.month)],
              ['Last losing session', calendarDate(locks.cooldown.loss_session, 'None')],
              ['Realized P&L this month', signedRupees(locks.month.realized_net)],
              [
                'Cooldown session',
                calendarDate(
                  locks.cooldown.cooldown_session,
                  locks.cooldown.loss_session ? 'Not yet resolved' : 'None'
                ),
              ],
              ['Monthly loss limit', rupees(locks.month.loss_limit)],
              ['Cooldown today', locks.cooldown.active ? 'Active' : 'Not active'],
              ['Monthly profit target', rupees(locks.month.profit_target, 'Not set')],
              ['Monthly loss lock', lockState(locks.month.loss_locked_at)],
              ['Monthly profit lock', lockState(locks.month.profit_locked_at)],
            ]}
          />
          {!query.data?.account_reconciled && (
            <Note>
              The sandbox account balance is not reconciled yet. New entries wait until it is.
            </Note>
          )}
        </>
      )}
    </Section>
  )
}
