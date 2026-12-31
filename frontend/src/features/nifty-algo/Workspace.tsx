import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Play, Square } from 'lucide-react'
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { useSocketContext } from '@/components/socket/SocketProvider'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { AnalyticsPanel } from './AnalyticsPanel'
import { AutoMode } from './AutoMode'
import {
  assessNativeHistory,
  controlNifty,
  type NiftyStatus,
  niftyKeys,
  preparePaperMonitor,
  readNifty,
} from './api'
import { CalendarBanner, CalendarPanel } from './CalendarPanel'
import {
  AccountSummary,
  DecisionsPanel,
  IndicatorsPanel,
  MarketPanel,
  OrdersPanel,
  PositionsPanel,
  ReadinessPanel,
  RiskLimitsPanel,
  TradesPanel,
} from './live'
import { PcrPanel } from './PcrPanel'
import { Actions, Failure, Loading, Note, Section, Status, StatusBadge } from './parts'
import { ReportsPanel } from './ReportsPanel'
import { RiskLocksPanel } from './RiskLocksPanel'
import { SafetyCenterPanel } from './SafetyCenterPanel'
import { SelectorPanel } from './SelectorPanel'
import { SettingsPanel } from './SettingsPanel'
import { OpportunitiesPanel, ShadowPanel } from './ShadowResearchPanel'
import { TradingModePanel } from './TradingModePanel'

const RecordingsPanel = lazy(() =>
  import('./RecordingsPanel').then((module) => ({ default: module.RecordingsPanel }))
)
const ExperimentsPanel = lazy(() =>
  import('./ExperimentsPanel').then((module) => ({ default: module.ExperimentsPanel }))
)
const DiscordPanel = lazy(() =>
  import('./DiscordPanel').then((module) => ({ default: module.DiscordPanel }))
)
const ReplayPanel = lazy(() =>
  import('./ReplayPanel').then((module) => ({ default: module.ReplayPanel }))
)

const VIEWS = [
  ['overview', 'Overview'],
  ['signals', 'Signals'],
  ['positions', 'Positions'],
  ['performance', 'Performance'],
  ['research', 'Research'],
  ['reports', 'Reports'],
  ['configuration', 'Settings'],
  ['risk', 'Risk'],
  ['calendar', 'Calendar'],
  ['connections', 'Setup'],
] as const

/** The section a link asks for. `terminal` was a second page of the same positions. */
function viewOf(name: string | null): string {
  if (name === 'terminal') return 'positions'
  return VIEWS.some(([id]) => id === name) ? (name as string) : 'overview'
}

const SETUP_LINKS = [
  ['/broker', 'Broker connection'],
  ['/master-contract', 'Contract list'],
  ['/trading', 'Charts'],
  ['/historify', 'Historical data'],
  ['/python', 'Python strategies'],
  ['/alerts', 'Alerts'],
  ['/profile', 'Profile'],
] as const

/** The strategy controls. Every one is sent with the revision it was decided on. */
function Controls({ status }: { status: NiftyStatus | undefined }) {
  const queryClient = useQueryClient()
  const refresh = () => queryClient.invalidateQueries({ queryKey: niftyKeys.all })
  const action = useMutation({ mutationFn: controlNifty, onSuccess: refresh })
  const monitor = useMutation({ mutationFn: preparePaperMonitor, onSuccess: refresh })
  const send = (name: 'start' | 'pause' | 'stop') =>
    status && action.mutate({ action: name, revision: status.revision })
  return (
    <div className="space-y-3">
      <Actions>
        <Button disabled={action.isPending || !status?.ready} onClick={() => send('start')}>
          <Play className="h-4 w-4" aria-hidden />
          Start entries
        </Button>
        <Button
          variant="outline"
          disabled={action.isPending || !status}
          onClick={() => send('pause')}
        >
          Pause entries
        </Button>
        <Button
          variant="outline"
          disabled={action.isPending || !status}
          onClick={() => send('stop')}
        >
          <Square className="h-4 w-4" aria-hidden />
          Stop strategy
        </Button>
        <Button variant="outline" disabled={monitor.isPending} onClick={() => monitor.mutate()}>
          {monitor.isPending ? 'Connecting...' : 'Connect monitor'}
        </Button>
        {status && !status.ready && (
          <span className="text-sm text-muted-foreground">
            Entries can start once every startup check in Setup is ready.
          </span>
        )}
      </Actions>
      {action.error && <Failure error={action.error} />}
      {monitor.error && <Failure error={monitor.error} />}
    </div>
  )
}

function KillSwitch({ status }: { status: NiftyStatus | undefined }) {
  const queryClient = useQueryClient()
  const [open, setOpen] = useState(false)
  const kill = useMutation({
    mutationFn: controlNifty,
    onSuccess: () => {
      setOpen(false)
      queryClient.invalidateQueries({ queryKey: niftyKeys.all })
    },
  })
  return (
    <>
      <Button variant="destructive" onClick={() => setOpen(true)}>
        Kill switch
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Turn on the NIFTY Algo kill switch?</DialogTitle>
            <DialogDescription>
              New entries stay locked, even after a restart. The monitor keeps managing protective
              exits. An open position stays open until its sandbox sell order fills.
            </DialogDescription>
          </DialogHeader>
          {kill.error && <Failure error={kill.error} />}
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={kill.isPending || !status}
              onClick={() =>
                status && kill.mutate({ action: 'kill-switch', revision: status.revision })
              }
            >
              Activate kill switch
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

function Assessment() {
  const queryClient = useQueryClient()
  const assessment = useMutation({
    mutationFn: assessNativeHistory,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: niftyKeys.all }),
  })
  return (
    <Section
      title="Check the signal now"
      description="Runs the entry checks on the price history OpenAlgo already has. It places no orders."
      actions={
        <Button
          variant="outline"
          disabled={assessment.isPending}
          onClick={() => assessment.mutate()}
        >
          {assessment.isPending ? 'Checking...' : 'Run assessment'}
        </Button>
      }
    >
      {assessment.error ? (
        <Failure error={assessment.error} />
      ) : (
        <Status>
          {assessment.isSuccess
            ? 'Assessment recorded.'
            : 'The result is added to the signal decisions below.'}
        </Status>
      )}
    </Section>
  )
}

export default function Workspace() {
  const [search, setSearch] = useSearchParams()
  const view = viewOf(search.get('view'))
  const queryClient = useQueryClient()
  const { socket } = useSocketContext()
  const status = useQuery({
    queryKey: [...niftyKeys.all, 'status'],
    queryFn: () => readNifty<NiftyStatus>('status'),
    refetchInterval: 5_000,
  })
  useEffect(() => {
    if (!socket) return
    const refresh = () => {
      queryClient.invalidateQueries({ queryKey: niftyKeys.all })
    }
    const subscribe = () => socket.emit('nifty_algo_subscribe')
    subscribe()
    socket.on('connect', subscribe)
    socket.on('nifty_algo_update', refresh)
    return () => {
      socket.emit('nifty_algo_unsubscribe')
      socket.off('connect', subscribe)
      socket.off('nifty_algo_update', refresh)
    }
  }, [socket, queryClient])
  // On a narrow screen the list of sections scrolls, and the open one may be past its edge.
  const sections = useRef<HTMLDivElement>(null)
  useEffect(() => {
    sections.current
      ?.querySelector(`[id$="trigger-${view}"]`)
      ?.scrollIntoView({ block: 'nearest', inline: 'center' })
  }, [view])

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">NIFTY Algo</h1>
          <p className="text-muted-foreground">
            Automated NIFTY options buying in sandbox mode. No live orders are placed.
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-3">
          <output aria-label="Strategy state">
            {status.data?.state ? (
              <StatusBadge status={status.data.state} />
            ) : (
              <span className="text-sm text-muted-foreground">
                {status.isPending ? 'Loading state' : 'State unavailable'}
              </span>
            )}
          </output>
          <KillSwitch status={status.data} />
        </div>
      </div>

      {status.error && (
        <Failure
          error={status.error}
          onRetry={() => status.refetch()}
          retrying={status.isFetching}
        />
      )}
      {view !== 'calendar' && <CalendarBanner />}

      <Tabs value={view} onValueChange={(next) => setSearch({ view: next })} className="space-y-6">
        <div ref={sections} className="-mx-4 overflow-x-auto px-4">
          <TabsList aria-label="NIFTY Algo sections">
            {VIEWS.map(([id, label]) => (
              <TabsTrigger key={id} value={id}>
                {label}
              </TabsTrigger>
            ))}
          </TabsList>
        </div>

        <TabsContent value="overview" className="space-y-6">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
            <Controls status={status.data} />
            <AutoMode />
          </div>
          <AccountSummary />
          <MarketPanel />
          <IndicatorsPanel />
          <PcrPanel />
          <DecisionsPanel
            limit={5}
            actions={
              <Button variant="outline" size="sm" onClick={() => setSearch({ view: 'signals' })}>
                All decisions
              </Button>
            }
          />
        </TabsContent>

        <TabsContent value="signals" className="space-y-6">
          <Assessment />
          <IndicatorsPanel />
          <PcrPanel />
          <SelectorPanel />
          <DecisionsPanel />
        </TabsContent>

        <TabsContent value="positions" className="space-y-6">
          <Controls status={status.data} />
          <Note>
            Pause, stop and the kill switch block new entries only. The monitor keeps managing
            protective exits. A stop or target does not guarantee the fill price: a position closes
            only when its sell order fills at the quoted bid.
          </Note>
          <PositionsPanel />
          <OrdersPanel />
          <TradesPanel />
        </TabsContent>

        <TabsContent value="performance" className="space-y-6">
          <AnalyticsPanel />
        </TabsContent>

        <TabsContent value="research" className="space-y-6">
          <ShadowPanel />
          <OpportunitiesPanel />
          <Suspense fallback={<Loading label="Loading recordings" />}>
            <RecordingsPanel />
          </Suspense>
          <Suspense fallback={<Loading label="Loading experiments" />}>
            <ExperimentsPanel />
          </Suspense>
          <Suspense fallback={<Loading label="Loading replay" />}>
            <ReplayPanel />
          </Suspense>
        </TabsContent>

        <TabsContent value="reports" className="space-y-6">
          <ReportsPanel />
        </TabsContent>

        <TabsContent value="configuration">
          <SettingsPanel />
        </TabsContent>

        <TabsContent value="risk" className="space-y-6">
          <SafetyCenterPanel />
          <RiskLocksPanel />
          <RiskLimitsPanel />
        </TabsContent>

        <TabsContent value="calendar" className="space-y-6">
          <CalendarPanel />
        </TabsContent>

        <TabsContent value="connections" className="space-y-6">
          <ReadinessPanel status={status.data} />
          <TradingModePanel />
          <Suspense fallback={<Loading label="Loading Discord settings" />}>
            <DiscordPanel />
          </Suspense>
          <Section title="OpenAlgo setup" description="Pages this strategy depends on.">
            <Actions>
              {SETUP_LINKS.map(([to, label]) => (
                <Button key={to} variant="outline" size="sm" asChild>
                  <Link to={to}>{label}</Link>
                </Button>
              ))}
            </Actions>
          </Section>
        </TabsContent>
      </Tabs>
    </div>
  )
}
