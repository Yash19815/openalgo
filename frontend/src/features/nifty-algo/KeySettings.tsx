import { useId, useState } from 'react'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import type { DataRecord, RecordValue } from './api'
import { calendarDate, rupees, shiftDecimal } from './format'
import { codeLabel } from './labels'
import { Choice, DetailList, Field, Fields, Note, Section } from './parts'

/** Contract selection the backend accepts. OTM is prohibited and never offered. */
export const SELECTION_OPTIONS = [
  ['ATM', 'At the money (ATM)'],
  ['ITM', 'In the money (ITM)'],
  ['DELTA', 'Nearest to the target delta'],
] as const

type Kind =
  /** Sent as a JSON number. */
  | 'integer'
  | 'number'
  /** Sent as text, so no digit is lost. */
  | 'decimal'
  /** A stored fraction edited as a percentage, digit for digit. */
  | 'percent'
  | 'switch'
  | 'time'
  | 'date'
  | 'choice'

interface Setting {
  key: string
  label: string
  kind: Kind
  help?: string
  /** Limits in the units on screen. `above` excludes the limit itself. */
  min?: number
  max?: number
  above?: number
  below?: number
  /** Left empty, the setting is off. */
  optional?: string
  options?: readonly (readonly [string, string])[]
}

/** Limits are the ones services/nifty_algo/config.py enforces for new entries. */
const GROUPS: { title: string; description: string; settings: Setting[] }[] = [
  {
    title: 'Entry signal',
    description:
      'Read from completed 5-minute candles and confirmed on 15-minute SuperTrend. Approved defaults: length 20, factor 2.',
    settings: [
      { key: 'atr_period', label: 'SuperTrend length', kind: 'integer', min: 2, max: 100 },
      { key: 'atr_multiplier', label: 'SuperTrend factor', kind: 'number', above: 0, max: 10 },
      { key: 'adx_min', label: 'Minimum ADX', kind: 'number', min: 25, max: 100 },
      {
        key: 'crossover_freshness',
        label: 'Oldest MACD crossover (candles)',
        kind: 'integer',
        min: 0,
        max: 20,
        optional: 'A whole number from 0 to 20. Leave empty for no limit.',
      },
      {
        key: 'vwap_max_bps',
        label: 'Largest distance from VWAP (basis points)',
        kind: 'number',
        above: 0,
        max: 80,
      },
      {
        key: 'volume_lookback',
        label: 'Candles in the volume average',
        kind: 'integer',
        min: 1,
        max: 200,
      },
      {
        key: 'macd_zero_required',
        label: 'MACD on the trade side of zero',
        kind: 'switch',
      },
      { key: 'di_confirmation', label: '+DI and -DI agree with the trend', kind: 'switch' },
      {
        key: 'previous_candle_break',
        label: 'Break of the previous candle',
        kind: 'switch',
      },
      { key: 'volume_confirmation', label: 'Volume above its average', kind: 'switch' },
    ],
  },
  {
    title: 'Put-call ratio',
    description: 'A reading between the two levels allows either side.',
    settings: [
      {
        key: 'pcr_kind',
        label: 'Calculated from',
        kind: 'choice',
        options: [
          ['OI', 'Open interest'],
          ['VOLUME', 'Volume'],
        ],
      },
      { key: 'pcr_expiry', label: 'Expiry', kind: 'date', optional: 'Nearest expiry when empty.' },
      {
        key: 'pcr_strike_window',
        label: 'Strikes counted on each side of the ATM strike',
        kind: 'integer',
        min: 2,
        max: 20,
        help: 'The ATM strike is counted too, so 4 on each side makes 9 strikes.',
      },
      {
        key: 'pcr_bull',
        label: 'Puts blocked at or above',
        kind: 'number',
        min: 1.5,
        max: 10,
      },
      { key: 'pcr_bear', label: 'Calls blocked below', kind: 'number', above: 0, max: 1 },
      {
        key: 'pcr_max_age',
        label: 'Oldest usable reading (seconds)',
        kind: 'integer',
        min: 1,
        max: 90,
        help: 'Applies to a live reading. Scheduled readings are taken every 10 minutes and do not use this limit.',
      },
      {
        key: 'pcr_max_skew_seconds',
        label: 'Largest gap between quotes (seconds)',
        kind: 'integer',
        min: 0,
        max: 5,
      },
    ],
  },
  {
    title: 'Contract choice',
    description: 'Out-of-the-money contracts are never bought.',
    settings: [
      { key: 'selection', label: 'Contract moneyness', kind: 'choice', options: SELECTION_OPTIONS },
      { key: 'delta_target', label: 'Target delta', kind: 'number', above: 0, below: 1 },
      {
        key: 'candidate_strike_window',
        label: 'Strikes checked on each side',
        kind: 'integer',
        min: 0,
        max: 5,
      },
      {
        key: 'max_spread_bps',
        label: 'Widest bid-ask spread (basis points)',
        kind: 'number',
        above: 0,
        max: 1000,
      },
      { key: 'min_volume', label: 'Minimum volume', kind: 'integer', min: 1 },
      {
        key: 'quote_max_age',
        label: 'Oldest usable quote (seconds)',
        kind: 'integer',
        min: 1,
        max: 30,
      },
      { key: 'avoid_expiry_day', label: 'Skip expiry day', kind: 'switch' },
    ],
  },
  {
    title: 'Position size and loss limits',
    description:
      'Changing a monthly limit never clears a lock that is already in force this month.',
    settings: [
      { key: 'max_lots', label: 'Most lots per trade', kind: 'integer', min: 1, max: 3 },
      {
        key: 'max_planned_loss',
        label: 'Largest planned loss per trade (₹)',
        kind: 'decimal',
        min: 0,
        max: 1150,
        help: 'Values above 400 are for paper trading only.',
      },
      {
        key: 'planned_loss_buffer',
        label: 'Extra loss allowance (₹)',
        kind: 'decimal',
        min: 0,
        help: 'Added to the planned loss before it is checked.',
      },
      {
        key: 'min_projected_net_reward',
        label: 'Minimum projected net reward (₹)',
        kind: 'decimal',
        min: 350,
      },
      {
        key: 'daily_loss_fraction',
        label: 'Daily loss limit (% of capital)',
        kind: 'percent',
        above: 0,
        max: 1.5,
      },
      {
        key: 'monthly_loss_limit',
        label: 'Monthly loss limit (₹)',
        kind: 'decimal',
        min: 0,
        max: 10_000,
      },
      {
        key: 'monthly_profit_target',
        label: 'Monthly profit target (₹, optional)',
        kind: 'decimal',
        above: 0,
        optional: 'Leave empty for no monthly profit lock.',
      },
    ],
  },
  {
    title: 'Exits',
    description: 'Percentages are of the option premium paid.',
    settings: [
      { key: 'premium_stop', label: 'Stop loss (%)', kind: 'percent', above: 0, max: 8 },
      { key: 'target_min', label: 'Lowest target (%)', kind: 'percent', min: 10, max: 15 },
      { key: 'target_max', label: 'Highest target (%)', kind: 'percent', min: 10, max: 15 },
      {
        key: 'profit_lock_floor_net',
        label: 'Net profit kept by the profit lock (₹)',
        kind: 'decimal',
        min: 350,
        below: 400,
      },
      {
        key: 'early_booking_min_net',
        label: 'Early booking starts at net profit (₹)',
        kind: 'decimal',
        min: 300,
      },
      {
        key: 'early_booking_retrace_fraction',
        label: 'Early booking after giving back (%)',
        kind: 'percent',
        above: 0,
        max: 100,
      },
      {
        key: 'max_hold_minutes',
        label: 'Longest holding time (minutes)',
        kind: 'integer',
        min: 1,
        max: 45,
      },
      {
        key: 'atr_exit_multiple',
        label: 'ATR move against the trade before exit',
        kind: 'number',
        above: 0,
        max: 10,
      },
      { key: 'technical_exit', label: 'Exit when the signal turns', kind: 'switch' },
    ],
  },
  {
    title: 'Trading hours (IST)',
    description: 'Entries run from 10:30 to 14:45 at the widest. Positions close by 15:10.',
    settings: [
      { key: 'entry_after', label: 'First entry', kind: 'time' },
      { key: 'entry_before', label: 'Last entry', kind: 'time' },
      { key: 'exit_by', label: 'Positions closed by', kind: 'time' },
      { key: 'shadow_entry_after', label: 'First shadow entry', kind: 'time' },
    ],
  },
  {
    title: 'Charges and sandbox fills',
    description:
      'Estimates used to work out net P&L. They are not the charges on a broker contract note.',
    settings: [
      { key: 'brokerage', label: 'Brokerage per order (₹)', kind: 'decimal', min: 20 },
      {
        key: 'transaction_rate',
        label: 'Exchange transaction charge (%)',
        kind: 'percent',
        min: 0.0355299,
        max: 100,
      },
      { key: 'gst_rate', label: 'GST (%)', kind: 'percent', min: 18, max: 100 },
      { key: 'stt_sell_rate', label: 'STT on sell (%)', kind: 'percent', min: 0.15, max: 100 },
      {
        key: 'stamp_buy_rate',
        label: 'Stamp duty on buy (%)',
        kind: 'percent',
        min: 0.003,
        max: 100,
      },
      { key: 'sebi_rate', label: 'SEBI turnover fee (%)', kind: 'percent', min: 0.0001, max: 100 },
      { key: 'slippage_ticks', label: 'Slippage (ticks)', kind: 'integer', min: 0, max: 20 },
      {
        key: 'latency_ms',
        label: 'Order delay (milliseconds)',
        kind: 'integer',
        min: 1,
        max: 10_000,
      },
      {
        key: 'order_ttl_seconds',
        label: 'Order cancelled after (seconds)',
        kind: 'integer',
        min: 1,
        max: 60,
      },
    ],
  },
]

const CURRENT_VERSION = '3.7.0'

/** Older versions keep their own maximums. */
const OLDER_LIMITS: Record<string, Partial<Setting>> = {
  max_planned_loss: { max: 400, help: undefined },
  monthly_loss_limit: { max: 2000 },
}
const VERSION_LIMITS: Record<string, Record<string, Partial<Setting>>> = {
  '3.6.0': { max_planned_loss: { max: 900 } },
  [CURRENT_VERSION]: {},
}

const WEIGHTS = ['Liquidity', 'Spread', 'Delta', 'Net reward-to-risk', 'Capital efficiency']
const DEFAULT_WEIGHTS = ['30', '25', '15', '20', '10']

const LABELS: Record<string, string> = {
  ...Object.fromEntries(
    GROUPS.flatMap((group) => group.settings).map(({ key, label }) => [key, label])
  ),
  selector_weights: 'Contract ranking weights',
  lot_score_thresholds: 'Signal strength for each lot',
  strategy_version: 'Strategy version',
}

/** The on-screen name of a stored setting, for a refusal that names one. */
export const settingLabel = (key: string) => LABELS[key] ?? 'A fixed strategy value'

/** Published charges as of April 2026: the least the backend accepts for new entries. */
const FEE_FLOORS = {
  brokerage: 20,
  transaction_rate: 0.000355299,
  stt_sell_rate: 0.0015,
  gst_rate: 0.18,
  sebi_rate: 0.000001,
  stamp_buy_rate: 0.00003,
}

function shown(setting: Setting, value: RecordValue | undefined) {
  if (value === null || value === undefined) return ''
  if (setting.kind === 'percent') {
    // A small rate read back as a number prints as 1e-6.
    return shiftDecimal(plain(value), 2)
  }
  return String(value)
}

function plain(value: RecordValue) {
  const text = String(value)
  return /e/i.test(text) ? Number(text).toFixed(20).replace(/0+$/, '') : text
}

function stored(setting: Setting, text: string): RecordValue {
  if (text === '') return setting.optional ? null : ''
  // Text that is not a number stays text, so the server refuses it. NaN would be sent as null.
  if (setting.kind === 'integer' || setting.kind === 'number')
    return Number.isFinite(Number(text)) ? Number(text) : text
  return setting.kind === 'percent' ? shiftDecimal(text, -2) : text
}

export function settingError(setting: Setting, text: string) {
  if (text === '') return setting.optional ? '' : 'Enter a value.'
  const number = Number(text)
  if (!Number.isFinite(number)) return 'Enter a number.'
  if (setting.kind === 'integer' && !Number.isInteger(number)) return `Enter ${range(setting)}.`
  const { min, max, above, below } = setting
  const inside =
    (min === undefined || number >= min) &&
    (max === undefined || number <= max) &&
    (above === undefined || number > above) &&
    (below === undefined || number < below)
  return inside ? '' : `Enter ${range(setting)}.`
}

function range({ kind, min, max, above, below }: Setting) {
  const noun = kind === 'integer' ? 'a whole number' : 'a number'
  if (min !== undefined && max !== undefined) return `${noun} from ${min} to ${max}`
  const low = min !== undefined ? `of at least ${min}` : above !== undefined ? `above ${above}` : ''
  const high = max !== undefined ? `up to ${max}` : below !== undefined ? `below ${below}` : ''
  return [noun, [low, high].filter(Boolean).join(' and ')].filter(Boolean).join(' ')
}

function NumberSetting({
  setting,
  id,
  value,
  onChange,
}: {
  setting: Setting
  id: string
  value: RecordValue | undefined
  onChange: (next: RecordValue) => void
}) {
  const [typed, setTyped] = useState(() => shown(setting, value))
  // What is being typed stays as typed ("0."), until the draft says otherwise.
  const text =
    stored(setting, typed) === (value ?? '') || typed === shown(setting, value)
      ? typed
      : shown(setting, value)
  const error = settingError(setting, text)
  // A number input reports a mistyped value as empty, which an optional setting takes as off.
  const numeric = !setting.optional && (setting.kind === 'integer' || setting.kind === 'number')
  return (
    <Field
      id={id}
      label={setting.label}
      help={setting.help ?? setting.optional}
      error={error && `${setting.label}: ${error}`}
    >
      <Input
        id={id}
        className="font-mono tabular-nums"
        type={numeric ? 'number' : 'text'}
        inputMode={setting.kind === 'integer' ? 'numeric' : 'decimal'}
        step={setting.kind === 'integer' ? 1 : 'any'}
        value={text}
        placeholder={setting.optional ? 'Not set' : undefined}
        aria-invalid={Boolean(error)}
        onChange={(event) => {
          const next = event.target.value.trim()
          setTyped(next)
          onChange(stored(setting, next))
        }}
      />
    </Field>
  )
}

function SettingField({
  setting,
  value,
  onChange,
}: {
  setting: Setting
  value: RecordValue | undefined
  onChange: (next: RecordValue) => void
}) {
  const id = `nifty-${useId()}`
  if (setting.kind === 'switch')
    return (
      <div className="flex items-center justify-between gap-4 rounded-md border px-3 py-2">
        <Label htmlFor={id}>{setting.label}</Label>
        <Switch id={id} checked={value === true} onCheckedChange={onChange} />
      </div>
    )
  if (setting.kind === 'choice') {
    const options = setting.options ?? []
    const current = typeof value === 'string' ? value : ''
    const known = options.some(([option]) => option === current)
    return (
      <Field
        id={id}
        label={setting.label}
        error={
          known ? undefined : `${setting.label}: the saved choice is not supported. Choose another.`
        }
      >
        <Choice
          id={id}
          value={current}
          options={options}
          placeholder="Choose an option"
          onChange={onChange}
        />
      </Field>
    )
  }
  if (setting.kind === 'time' || setting.kind === 'date') {
    const time = setting.kind === 'time'
    const text = typeof value === 'string' ? value : ''
    return (
      <Field
        id={id}
        label={setting.label}
        help={setting.optional}
        error={text || setting.optional ? undefined : `${setting.label}: Enter a time.`}
      >
        <Input
          id={id}
          type={setting.kind}
          value={time ? text.slice(0, 5) : text}
          onChange={(event) => {
            const next = event.target.value
            onChange(next === '' ? (setting.optional ? null : '') : time ? `${next}:00` : next)
          }}
        />
      </Field>
    )
  }
  return <NumberSetting setting={setting} id={id} value={value} onChange={onChange} />
}

function ListInput({
  label,
  value,
  disabled,
  onChange,
}: {
  label: string
  value: string
  disabled?: boolean
  onChange: (next: string) => void
}) {
  const id = useId()
  return (
    <Field id={id} label={label}>
      <Input
        id={id}
        className="font-mono tabular-nums"
        type="number"
        min={0}
        max={100}
        step="any"
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
      />
    </Field>
  )
}

/**
 * The strategy settings, grouped as a trader thinks of them. Every edit is
 * written into the whole stored document, so a setting this page does not know
 * is sent back exactly as it was read.
 */
export function KeySettings({
  value,
  onChange,
}: {
  value: DataRecord
  onChange: (next: DataRecord) => void
}) {
  const set = (key: string, next: RecordValue) => onChange({ ...value, [key]: next })
  const feeNeedsReview = Object.entries(FEE_FLOORS).some(
    ([key, minimum]) => value[key] !== undefined && Number(value[key]) < minimum
  )
  const weights = Array.isArray(value.selector_weights) ? value.selector_weights : DEFAULT_WEIGHTS
  const total = weights.reduce<number>((sum, weight) => sum + Number(weight), 0)
  const thresholds = Array.isArray(value.lot_score_thresholds) ? value.lot_score_thresholds : []
  const has = (key: string) => value[key] !== undefined
  const version = String(value.strategy_version)
  const limits = VERSION_LIMITS[version] ?? OLDER_LIMITS

  return (
    <div className="space-y-6">
      {version !== CURRENT_VERSION && (
        <Alert variant="warning">
          <AlertDescription className="space-y-3">
            <p>
              These settings belong to an older version of the strategy. New entries wait until you
              review the update and save it.
            </p>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() =>
                onChange({
                  ...value,
                  // 3.3.0 and later already use these inputs, so their own values are kept.
                  ...(!['3.3.0', '3.4.0', '3.5.0', '3.6.0'].includes(version) && {
                    confidence_method: 'five-indicator-v2-pinned',
                    atr_period: 20,
                    atr_multiplier: 2,
                  }),
                  strategy_version: CURRENT_VERSION,
                  pcr_strike_window: 4,
                  // The old maximum becomes no limit. A stricter 0 or 1 is kept, and so is
                  // any limit saved in 3.6.0.
                  ...(version !== '3.6.0' &&
                    Number(value.crossover_freshness ?? 2) >= 2 && { crossover_freshness: null }),
                  // 3.4.0 and later already have these rules, so the trader's switches are kept.
                  ...(!['3.4.0', '3.5.0', '3.6.0'].includes(version) && {
                    macd_zero_required: true,
                    previous_candle_break: true,
                    volume_confirmation: true,
                  }),
                })
              }
            >
              {['3.4.0', '3.5.0', '3.6.0'].includes(version)
                ? `Review ${CURRENT_VERSION} update`
                : version === '3.3.0'
                  ? `Review ${CURRENT_VERSION} entry rules`
                  : 'Review approved 20/2 upgrade'}
            </Button>
          </AlertDescription>
        </Alert>
      )}
      {feeNeedsReview && (
        <Alert variant="warning">
          <AlertDescription className="space-y-3">
            <p>
              The saved charges are below the published ones, so net P&L would look better than it
              is. Review them before new sandbox entries.
            </p>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() =>
                onChange({
                  ...value,
                  ...Object.fromEntries(
                    Object.entries(FEE_FLOORS).map(([key, minimum]) => [
                      key,
                      Math.max(Number(value[key] ?? minimum), minimum),
                    ])
                  ),
                })
              }
            >
              Review published charge estimate
            </Button>
          </AlertDescription>
        </Alert>
      )}

      {GROUPS.map((group) => {
        const settings = group.settings
          .filter(({ key }) => has(key))
          .map((setting) => ({ ...setting, ...limits[setting.key] }))
        const switches = settings.filter(({ kind }) => kind === 'switch')
        const inputs = settings.filter(({ kind }) => kind !== 'switch')
        if (!settings.length) return null
        return (
          <Section key={group.title} title={group.title} description={group.description}>
            <Fields>
              {inputs.map((setting) => (
                <SettingField
                  key={setting.key}
                  setting={setting}
                  value={value[setting.key]}
                  onChange={(next) => set(setting.key, next)}
                />
              ))}
              {group.title === 'Position size and loss limits' &&
                thresholds.map((threshold, index) =>
                  index === 0 ? null : (
                    <ListInput
                      key={index}
                      label={`Signal strength needed for ${index + 1} lots`}
                      value={String(threshold)}
                      onChange={(next) =>
                        set(
                          'lot_score_thresholds',
                          thresholds.map((item, at) => (at === index ? next : item))
                        )
                      }
                    />
                  )
                )}
            </Fields>
            {switches.length > 0 && (
              <div className="grid gap-3 sm:grid-cols-2">
                {switches.map((setting) => (
                  <SettingField
                    key={setting.key}
                    setting={setting}
                    value={value[setting.key]}
                    onChange={(next) => set(setting.key, next)}
                  />
                ))}
              </div>
            )}
          </Section>
        )
      })}

      <Section
        title="Contract ranking"
        description="How much each factor counts when more than one contract passes the risk limits. The weights must add up to 100."
      >
        <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-5">
          {WEIGHTS.map((name, index) => (
            <ListInput
              key={name}
              label={`${name} weight (%)`}
              value={String(weights[index] ?? '')}
              onChange={(next) =>
                set(
                  'selector_weights',
                  WEIGHTS.map((_, at) => (at === index ? next : (weights[at] ?? '')))
                )
              }
            />
          ))}
        </div>
        {total === 100 ? (
          <Note>Total: 100</Note>
        ) : (
          <p role="alert" className="text-sm text-destructive">
            The weights add up to {Number.isFinite(total) ? Number(total.toFixed(4)) : 'no number'}.
            Change them so they add up to 100.
          </p>
        )}
      </Section>

      <Section title="Fixed by the strategy" description="These values cannot be changed.">
        <DetailList
          rows={[
            ['Strategy version', String(value.strategy_version ?? 'Unavailable')],
            ...(has('virtual_capital')
              ? ([
                  ['Sandbox capital', rupees(value.virtual_capital as string)],
                  ['MACD', `${value.macd_fast} / ${value.macd_slow} / ${value.macd_signal}`],
                  ['ADX period', String(value.adx_period)],
                  ['VWAP price', value.vwap_basis === 'close' ? 'Close' : 'Typical price'],
                  [
                    'Candles',
                    `${value.entry_timeframe} min entry, ${value.confirmation_timeframe} min trend`,
                  ],
                  ['Open positions', String(value.max_positions)],
                  ['Entries per day', String(value.max_daily_entries)],
                  [
                    'Profit lock starts at net profit',
                    rupees(value.profit_lock_activation_net as string),
                  ],
                  [
                    'Trailing stop',
                    `Starts at ${value.trailing_activation_points} points, stays ${value.trailing_distance_points} behind`,
                  ],
                ] as [string, string][])
              : []),
          ]}
        />
      </Section>
    </div>
  )
}

/** The settings a research comparison may change: how a signal is read, never risk or cost. */
const RESEARCH_KEYS = new Set([
  'adx_min',
  'atr_period',
  'atr_multiplier',
  'crossover_freshness',
  'macd_zero_required',
  'di_confirmation',
  'vwap_max_bps',
  'pcr_bull',
  'pcr_bear',
  'previous_candle_break',
  'volume_confirmation',
  'volume_lookback',
])

const researchSettings = (value: DataRecord) =>
  GROUPS.flatMap((group) => group.settings).filter(
    ({ key }) => RESEARCH_KEYS.has(key) && value[key] !== undefined
  )

export const researchSettingsValid = (value: DataRecord) =>
  researchSettings(value).every(
    (setting) =>
      setting.kind === 'switch' || !settingError(setting, shown(setting, value[setting.key]))
  )

export function ResearchSettings({
  value,
  onChange,
}: {
  value: DataRecord
  onChange: (next: DataRecord) => void
}) {
  return (
    <Fields>
      {researchSettings(value).map((setting) => (
        <SettingField
          key={setting.key}
          setting={setting}
          value={value[setting.key]}
          onChange={(next) => onChange({ ...value, [setting.key]: next })}
        />
      ))}
    </Fields>
  )
}

/** Every setting in a stored configuration, in words, for a read-only record of it. */
export function settingRows(value: DataRecord): [string, string][] {
  const rows = GROUPS.flatMap((group) => group.settings)
    .filter(({ key }) => value[key] !== undefined)
    .map((setting): [string, string] => {
      const current = value[setting.key]
      if (current === null || current === '') return [setting.label, 'Not set']
      if (setting.kind === 'switch') return [setting.label, current ? 'Yes' : 'No']
      if (setting.kind === 'time') return [setting.label, String(current).slice(0, 5)]
      if (setting.kind === 'date') return [setting.label, calendarDate(String(current))]
      if (setting.kind === 'choice')
        return [
          setting.label,
          setting.options?.find(([option]) => option === current)?.[1] ??
            codeLabel(String(current)),
        ]
      return [setting.label, shown(setting, current)]
    })
  const { selector_weights: weights, lot_score_thresholds: thresholds } = value
  if (Array.isArray(weights))
    rows.push(
      ...WEIGHTS.map((name, at): [string, string] => [
        `${name} weight (%)`,
        String(weights[at] ?? 'Not set'),
      ])
    )
  if (Array.isArray(thresholds) && thresholds.length > 1)
    rows.push(['Signal strength for extra lots', thresholds.slice(1).join(', ')])
  if (value.strategy_version) rows.push(['Strategy version', String(value.strategy_version)])
  return rows
}
