/**
 * Plain wording for the codes the backend reports. A code never reaches the
 * screen: one with no entry here is spelled out by `humanise`.
 *
 * services/nifty_algo/report_labels.py holds the same wording for the PDF
 * reports, and test/test_nifty_algo_report_labels.py fails when the two differ.
 */
const LABELS: Record<string, string> = {
  // Strategy and record states
  PAUSED: 'Paused',
  RUNNING: 'Running',
  STOPPED: 'Stopped',
  KILLED: 'Kill switch on',
  PAPER: 'Sandbox',
  PAPER_ONLY: 'Sandbox',
  LIVE: 'Live',
  SHADOW: 'Shadow',
  RESEARCH: 'Research',
  OPEN: 'Open',
  CLOSED: 'Closed',
  ACTIVE: 'Active',
  ACKNOWLEDGED: 'Acknowledged',
  RESOLVED: 'Resolved',
  FILLED: 'Filled',
  PENDING: 'Pending',
  EXPIRED: 'Expired',
  REJECTED: 'Rejected',
  CANCELLED: 'Cancelled',
  EXITING: 'Exiting',
  EXIT_REQUIRED: 'Exit needed',
  OBSERVING: 'Observing',
  DRAFT: 'Draft',
  APPROVED: 'Approved',
  SUPERSEDED: 'Replaced',
  UNAVAILABLE: 'Unavailable',
  AVAILABLE: 'Available',
  DATA_UNAVAILABLE: 'Data unavailable',
  PASS: 'Pass',
  FAIL: 'Fail',
  // Signal decisions
  CANDIDATE: 'Trade candidate',
  NO_TRADE: 'No trade',
  NO_ORDER: 'No order placed',
  STRONG_BULLISH: 'Strongly bullish',
  STRONG_BEARISH: 'Strongly bearish',
  BULLISH: 'Bullish',
  BEARISH: 'Bearish',
  NEUTRAL: 'Neutral',
  MIXED: 'Mixed',
  // Exit reasons
  INITIAL_STOP: 'Initial stop loss',
  TRAILING_STOP: 'Trailing stop',
  PROFIT_LOCK_STOP: 'Profit lock stop',
  PROFIT_FLOOR_GAP: 'Price fell through the profit lock',
  PROFIT_FLOOR_UNREPRESENTABLE: 'Profit lock price not tradable',
  EARLY_PROFIT_BOOKING: 'Early profit booking',
  TARGET: 'Target reached',
  TARGET_HIT: 'Target reached',
  MAX_HOLD: 'Maximum holding time',
  SESSION_EXIT: 'End-of-session exit',
  SESSION_CLOSED: 'Session closed',
  TECHNICAL_INVALIDATION: 'Signal no longer valid',
  SIGNAL_EXIT: 'Signal exit',
  OPERATOR_CLOSE: 'Closed manually',
  LIQUIDITY_LOST: 'Liquidity lost',
  PREEMPTED_BY_ACTUAL_MIRROR: 'Replaced by the sandbox position',
  LEGACY_PROTECTION_REVIEW: 'Older protection needs review',
  // Entry locks and refusals
  COOLDOWN_ACTIVE: 'Loss cooldown active for this session',
  COOLDOWN_UNRESOLVED: 'Loss cooldown date not yet resolved',
  MONTHLY_LOSS_LOCK: 'Monthly loss limit reached',
  MONTHLY_PROFIT_LOCK: 'Monthly profit target reached',
  MONTHLY_RISK_LOCK: 'Monthly risk limit reached',
  CALENDAR_UNAPPROVED: 'No approved holiday calendar for this year',
  CALENDAR_DISAGREEMENT: 'Holiday calendars disagree for this date',
  DAILY_ENTRY_USED: 'Session entry allowance already used',
  DAILY_ENTRY_LIMIT: 'Session entry allowance already used',
  DAILY_LOCKOUT: 'New entries locked for the day',
  DAILY_LOSS_LIMIT: 'Daily loss limit reached',
  DAILY_RISK_LIMIT: 'Daily risk limit reached',
  ENTRIES_DISABLED: 'New entries are off',
  ENTRIES_PAUSED: 'New entries are paused',
  ENTRY_CUTOFF: 'Past the last entry time',
  ENTRY_WINDOW: 'Outside the entry window',
  ENTRY_EXPIRED: 'Entry order expired',
  ORDER_TTL: 'Order expired before a fill',
  SAFETY_INTERLOCK: 'Entries held by an open safety incident',
  POSITION_LIMIT: 'A position is already open',
  POSITION_OR_RESERVATION_LIMIT: 'A position or entry order is already open',
  POSITION_SIZE_ZERO: 'No quantity fits the risk limits',
  PLANNED_LOSS_LIMIT: 'Planned loss is above the limit',
  NET_REWARD_BELOW_MINIMUM: 'Projected net reward is below the minimum',
  SCORE_LOT_LIMIT: 'Signal strength does not allow this many lots',
  FILL_RISK_BUDGET: 'Fill price would exceed the risk limit',
  CAPITAL_DEPLETED: 'No capital left',
  INSUFFICIENT_FUNDS: 'Not enough capital',
  INSUFFICIENT_DEPTH: 'Not enough quantity at the quoted price',
  DEPTH_INSUFFICIENT: 'Not enough quantity at the quoted price',
  SPREAD_EXCESSIVE: 'Bid-ask spread is too wide',
  VOLUME_INSUFFICIENT: 'Volume is below the minimum',
  NO_SUITABLE_CONTRACT: 'No suitable contract',
  OUTSIDE_SELECTION_WINDOW: 'Strike is too far from the money',
  OUTSIDE_SELECTED_EXPIRY: 'Not in the selected expiry',
  EXPIRY_DAY: 'Expiry day',
  EXPIRY_DAY_AVOIDED: 'Expiry day is avoided',
  CONTRACT_EXPIRED: 'Contract has expired',
  CONTRACT_NOT_TRADABLE: 'Contract is not tradable',
  CONTRACT_LIQUIDITY_UNAVAILABLE: 'No contract has enough liquidity',
  LIQUIDITY_UNAVAILABLE: 'Not enough liquidity',
  SIGNAL_EXPIRED: 'Signal expired',
  CONFIGURATION_CHANGED: 'Settings changed after the signal',
  AWAITING_NEXT_COMPLETED_ENTRY_BAR: 'Waiting for the next completed candle',
  WARMUP_REQUIRED: 'Not enough completed candles yet',
  OTM_PROHIBITED: 'The option is out of the money at the current NIFTY spot, so it was not bought.',
  TRADING_HOLIDAY: 'Trading holiday',
  // Market data
  QUOTE_UNAVAILABLE: 'No quote received',
  QUOTE_STALE: 'Quote is too old',
  QUOTE_TIME_INVALID: 'Quote time could not be verified',
  SOURCE_QUOTE_STALE: 'Quote is too old',
  PREVIOUS_SESSION_QUOTE: 'Quote is from an earlier session',
  PRICE_UNAVAILABLE: 'No price received',
  SOURCE_TIMESTAMP_UNAVAILABLE: 'Exchange time missing from the quote',
  RECEIPT_TIMESTAMP_UNAVAILABLE: 'Arrival time missing from the quote',
  TIMESTAMP_ORDER_INVALID: 'Quote times are out of order',
  STALE_DATA: 'Market data stopped updating',
  MARKET_DATA_DISCONNECTED: 'Market data disconnected',
  NIFTY_FUTURE_UNAVAILABLE: 'NIFTY futures price unavailable',
  SPOT_MISSING_OR_STALE: 'NIFTY spot is missing or too old',
  SPOT_REFERENCE_UNAVAILABLE:
    'Fresh NIFTY spot is unavailable. Check the market feed before the next assessment.',
  DATA_PIPELINE_UNAVAILABLE:
    'Market data is unavailable. Check your broker connection and market feed, then wait for the next assessment.',
  MASTER_FRESHNESS_UNVERIFIED:
    "Today's contract list is not verified yet. Wait for the daily contract download to finish.",
  MASTER_STALE: 'Contract list is not from today',
  INSTRUMENT_IDENTITY_MISMATCH:
    "The contract no longer matches today's contract list. Wait for the next assessment.",
  HISTORY_INVALID: 'Price history could not be verified',
  HISTORY_UNAVAILABLE: 'Price history unavailable',
  HISTORY_TEMPORARILY_UNAVAILABLE: 'Price history not available yet',
  COMPLETED_CANDLE_TEMPORARILY_UNAVAILABLE: 'Latest completed candle not available yet',
  SESSION_VWAP_INCOMPLETE: 'Session VWAP is incomplete',
  SESSION_WINDOW_UNAVAILABLE: 'Trading session times unavailable',
  VERIFIED: 'Verified',
  UNVERIFIED: 'Not verified',
  // Monitor and startup readiness
  RUNNER_NOT_ATTACHED: 'The strategy monitor is not connected',
  RUNNER_OWNED_ELSEWHERE: 'The strategy monitor is running in another process',
  RUNNER_LEASE_LOST: 'The strategy monitor lost its connection',
  RUNNER_SHUTDOWN: 'The strategy monitor was shut down',
  RUNNER_RESTORE_FAILED:
    'Position monitoring could not restart. Check the server logs and restore monitoring before starting entries.',
  READINESS_EVIDENCE_STALE: 'The last readiness check is too old',
  NOT_ASSESSED: 'Not checked yet',
  RECONCILIATION_REQUIRED: 'Account balance needs to be reconciled',
  RECONCILIATION_BLOCKED: 'Account balance could not be reconciled',
  OBSERVATION_ONLY: 'Watching only, no entries',
  STRICT_FILL_PROFILE: 'Fills use the quoted bid and ask',
  ISOLATED_PAPER_ACCOUNT: 'Separate sandbox account',
  AUTOMATION_LOOP: 'Strategy monitor',
  DATA_PIPELINE: 'Market data',
  // Auto mode
  STRATEGY_VERSION_CHANGED: 'The strategy version changed, so Auto mode was turned off',
  PAPER_MODE_REQUIRED: 'Auto mode works only in sandbox mode',
  USER_PAUSED: 'You paused entries',
  USER_STOPPED: 'You stopped the strategy',
  SETTINGS_SAVED: 'You saved settings',
  SAFETY_INCIDENT_TODAY: 'A safety incident paused entries',
  AUTO_ALREADY_STARTED: 'Auto mode already started entries once',
  CONFIGURATION_INCOMPATIBLE: 'The saved settings need to be updated',
  WEEKEND: 'The market is closed for the weekend',
  HOLIDAY: 'The market is closed for a holiday',
  SPECIAL_SESSION_DISABLED: 'Special trading sessions are not used',
  // Scheduled PCR readings
  PCR_FIRST_READING_PENDING:
    'The first reading of the day is taken at 09:30. New entries wait for it.',
  PCR_READING_DUE: 'The reading now due is being taken. New entries wait for it.',
  PCR_ENTRY_WINDOW_CLOSED:
    'The entry window has closed for today. Readings start again on the next trading day.',
  PCR_MARKET_CLOSED: 'The market is closed today. Readings start again on the next trading day.',
  PCR_CALENDAR_UNCONFIRMED:
    'Trading days are not confirmed. Approve this year in the Calendar section.',
  PCR_MONITOR_DISCONNECTED:
    'The strategy monitor is not running. Choose Connect monitor in the Overview section.',
  PCR_STRATEGY_UPDATE_PENDING:
    'The strategy update is waiting. Scheduled readings start once open positions and pending orders are closed and the update is saved.',
  PCR_QUOTES_UNAVAILABLE:
    'Your broker did not return the option quotes. Check that you are logged in to your broker. The reading is tried again automatically.',
  PCR_CONTRACT_MISSING:
    'Your broker left out some option contracts, so the reading was not used. It is tried again automatically.',
  PCR_CONTRACT_ERROR:
    'Your broker could not quote some option contracts, so the reading was not used. It is tried again automatically.',
  PCR_CALL_TOTAL_ZERO:
    'Your broker reported no call contracts to compare, so the reading was not used. It is tried again automatically.',
  PCR_INDEX_PRICE_UNAVAILABLE:
    'Your broker did not return the NIFTY index price, so the strikes could not be chosen. The reading is tried again automatically.',
  PCR_ATM_UNAVAILABLE:
    'No listed strike could be confirmed as the nearest one to the NIFTY index price, so the reading was not used. It is tried again automatically.',
  PCR_NEAR_STRIKE_MISSING:
    'A call or put needed around the NIFTY index price is not in the contract list, so the reading was not used. It is tried again automatically. If this continues, count fewer strikes in the Settings section.',
  PCR_EXPIRY_UNAVAILABLE:
    'No option contracts are listed for the chosen expiry. Check the PCR expiry in the Settings section.',
  MARKET_DATA_AUTH_UNAVAILABLE:
    'OpenAlgo has no API key to read quotes with. Create one on the API Key page.',
  MASTER_UNIVERSE_INVALID:
    "Today's contract list is incomplete. Download it again on the Master Contract page.",
  INSTRUMENT_MASTER_BROKER_MISMATCH:
    "Today's contract list belongs to another broker. Download it again on the Master Contract page.",
  // Live readiness
  BROKER_STATUS_UNAVAILABLE: 'Broker status could not be read',
  API_MISSING: 'Broker or OpenAlgo API key missing',
  AUTH_EXPIRED: 'Broker session expired or not current',
  BROKER_UNREACHABLE: 'Broker reachability unverified',
  LIVE_NOT_READY: 'Live execution not available in this release',
  MARKET_DATA_UNVERIFIED: 'Live market data unverified',
  PROTECTIVE_ORDERS_UNVERIFIED: 'Protective broker orders unverified',
  FILL_RECONCILIATION_UNVERIFIED: 'Broker fill reconciliation unverified',
  STATIC_IP_UNVERIFIED: 'Static IP registration unverified',
  OPEN_EXPOSURE: 'Open positions or pending orders exist',
  ACK_REQUIRED: 'Explicit acknowledgement required',
  // Holiday calendar checks
  DATE_FORMAT_UNCLEAR: 'Date format is ambiguous',
  DATE_INVALID: 'Date could not be read',
  DATE_OUTSIDE_CIRCULAR_YEAR: 'Date outside the circular year',
  WEEKDAY_MISMATCH: 'Stated weekday does not match the date',
  WEEKEND_HOLIDAY: 'Holiday falls on a weekend',
  DUPLICATE_DATE: 'Date listed more than once',
  MULTIPLE_YEARS: 'Document mentions more than one year',
  SEGMENT_UNCONFIRMED: 'F&O segment not confirmed in document',
  YEAR_UNCONFIRMED: 'Calendar year not confirmed',
  SCANNED_OR_UNREADABLE: 'Document has no readable text',
  // Research outcomes
  THRESHOLD_FAVORABLE: 'Favorable threshold reached',
  THRESHOLD_ADVERSE: 'Adverse threshold reached',
  WINDOW_45M: '45-minute window ended',
  SESSION_CUTOFF: 'Session cutoff reached',
  // Zero-trade report reasons
  NO_ASSESSMENT_RECORDED: 'No signal assessment was recorded',
  NO_ELIGIBLE_SIGNAL: 'No eligible signal in the session',
  ENTRY_NOT_FILLED: 'Entry order expired or was not filled',
  NO_ENTRY_ATTEMPTED: 'No entry was attempted',
  KILL_SWITCH: 'Kill switch activated',
  // Reports and notifications
  GENERATED: 'Ready',
  SENT: 'Sent',
  FAILED: 'Failed',
  SKIPPED_NO_SMTP: 'Email not set up',
  SMTP_NOT_CONFIGURED: 'Email is not set up',
  RECIPIENT_UNAVAILABLE: 'No email address on your account',
  SMTP_SEND_FAILED: 'The mail server did not accept the message',
  SMTP_ACCEPTED: 'Accepted by the mail server. This does not confirm that you received it.',
  SMTP_UNKNOWN:
    'The mail server did not confirm the email. Check your inbox. It is not sent again by itself.',
  SMTP_SIGN_IN_REFUSED:
    'The mail server refused the sign-in. Check the SMTP username and password in Profile. Gmail needs an app password.',
  SMTP_SENDER_REFUSED:
    'The mail server refused the sender address. Check From Email under SMTP in Profile.',
  SMTP_RECIPIENT_REFUSED:
    'The mail server refused to send to the email address of your account. Send a test email under SMTP in Profile to see why.',
  SMTP_MESSAGE_REFUSED:
    'The mail server refused the message. Send a test email under SMTP in Profile to see why.',
  SMTP_UNREACHABLE:
    'The mail server could not be reached. Check the SMTP server and port in Profile.',
  SMTP_CERTIFICATE_UNVERIFIED:
    'The security certificate of the mail server could not be verified. In Profile, enter the SMTP server by its name, not its IP address.',
  SMTP_SETTINGS_UNREADABLE: 'OpenAlgo could not read its email settings at that moment',
  email_fallback: 'Critical alert email',
  DELIVERY_OUTCOME_UNKNOWN: 'Delivery could not be confirmed',
  SMTPAuthenticationError: 'The mail server refused the sign-in',
  DELIVERED: 'Delivered',
  DEAD: 'Failed',
  AMBIGUOUS: 'Not confirmed',
  RETRY: 'Will retry',
  IN_FLIGHT: 'Sending',
  HTTP_ACCEPTED: 'Accepted by Discord',
  HTTP_429: 'Discord asked to slow down',
  INVALID_CHANNEL: 'Channel ID is not valid',
  CRITICAL_ROLE_UNMENTIONABLE: 'The bot may not mention the critical alert role',
  MISSING_PERMISSIONS: 'The bot may not post in this channel',
  INVALID_INTERACTION: 'Command could not be answered',
  OVERSIZED_RESPONSE: 'Reply was too large to check',
  REMOTE_OUTCOME_UNKNOWN: 'Discord did not confirm the message',
  TRANSPORT_OUTCOME_UNKNOWN: 'Connection dropped before Discord confirmed',
  REPORT_ATTACHMENT_UNVERIFIED: 'Report file could not be verified',
  PRIVATE_REPORT_ACCEPTED: 'Private report accepted',
  PRIVATE_REPORT_UNKNOWN: 'Private report not confirmed',
  OPERATOR_TEST: 'Test message',
  OUTAGE: 'Not responding',
  WARNING: 'Warning',
  CRITICAL: 'Critical',
  BROKER_AMBIGUITY: 'Broker state unclear',
  // Trade timeline
  ENTRY_FILL: 'Entry filled',
  EXIT_FILL: 'Exit filled',
  PROFIT_LOCK_ACTIVATED: 'Profit lock activated',
  PROFIT_FLOOR_ACTIVATED: 'Profit lock activated',
  TRAILING_STOP_UPDATED: 'Trailing stop moved',
  safety_incident: 'Safety incident',
  safety_acknowledged: 'Incident acknowledged',
  safety_resolved: 'Incident resolved',
  paper_fill_verified: 'Sandbox fill verified',
  start: 'Entries started',
  pause: 'Entries paused',
  stop: 'Strategy stopped',
  'kill-switch': 'Kill switch activated',
  MONTHLY_LOSS_LOCKED: 'Monthly loss limit locked entries',
  MONTHLY_PROFIT_LOCKED: 'Monthly profit target locked entries',
  SESSION_LOSS_COOLDOWN: 'Loss cooldown started',
  COOLDOWN_SCHEDULED: 'Loss cooldown scheduled',
  COOLDOWN_RECOMPUTED: 'Loss cooldown date updated',
  // Research recordings, replay and limitations
  RECORDING: 'Recording',
  SEALED: 'Sealed',
  DEFINED: 'Defined',
  QUEUED: 'Queued',
  COMPLETE: 'Complete',
  TRAIN: 'Training',
  VALIDATION: 'Validation',
  TEST: 'Test',
  A_BASELINE: 'A: Baseline',
  B_CURRENT: 'B: Current rules',
  C_EXPERIMENT: 'C: Experimental',
  C_EXPERIMENTAL: 'C: Experimental',
  MODELED_EXECUTION: 'Modelled fills',
  INSUFFICIENT_EVIDENCE: 'Not enough recorded data',
  REFUSED_MISSING_EVIDENCE: 'Refused: recorded data is missing',
  REFUSED_EVIDENCE_INTEGRITY: 'Refused: recorded data failed its check',
  HISTORICAL_PCR: 'Recorded put-call ratio',
  HISTORICAL_PCR_MISSING: 'Recorded put-call ratio is missing',
  FUTURES_CANDLES: 'Recorded futures candles',
  POINT_IN_TIME_SIGNAL_INPUTS: 'Signal inputs as they were at the time',
  DEPTH_MODEL: 'Recorded market depth',
  CONTINUOUS_PROTECTION_PRICE_COVERAGE: 'Unbroken prices while a position is open',
  PROTECTION_QUOTE_GAP: 'Gap in quotes while a position was open',
  PROTECTION_INTERVAL_UNOBSERVED: 'No quotes while a position was open',
  INCOMPLETE_SIGNAL_INPUTS: 'Signal inputs are incomplete',
  NO_SIGNAL_FRAMES_IN_SPLIT: 'No recorded signals in this period',
  FUTURES_PROTECTION_FRAME_MISSING: 'Futures price missing while a position was open',
  UNRESOLVED_OPERATION_AT_SPLIT_END: 'A trade was still open at the end of the period',
  QUOTE_EVIDENCE_ONLY: 'Holds quotes only',
  PROVENANCE_NOT_AUTHENTICATED: 'Source not independently verified',
  DEFINITION_ONLY: 'Defined only, not run',
  QUOTE: 'Quote',
  FRAME: 'Signal inputs',
  LEDGER: 'Ledger entry',
  OBSERVATION_COVERAGE: 'Missing price observations',
  FEED_GAPS: 'Gaps in the price feed',
  SLIPPAGE_MODEL: 'Slippage differs from the model',
  OBSERVATION_COVERAGE_ADVICE:
    'Check why bids are missing before judging how well the exits worked.',
  FEED_GAPS_ADVICE: 'Check the gaps in recorded bids before relying on the protection results.',
  SLIPPAGE_MODEL_ADVICE: 'Compare slippage on these fills with the slippage in your settings.',
  WIDE_ENTRY_SPREAD: 'Wide spreads at entry',
  NO_VALIDATED_RECORDED_QUOTE_AND_FILL: 'No verified quote was recorded with this fill',
  NO_VALIDATED_POST_EXIT_OBSERVATIONS: 'No verified quotes were recorded after the exit',
  NO_PERSISTED_MARK_SERIES: 'Open-position prices are not stored',
  LAST_BID: 'Last bid',
  BID: 'Bid',
  PRIMARY_JOURNAL: 'Sandbox trade',
}

/** Words that stay in capitals when an unlisted code is spelled out. */
const ACRONYMS = new Set(
  'ADX API ATM ATR CE DI ITM IV LTP MACD NFO NIFTY NSE OI OTM PCR PDF PE STT VWAP'.split(' ')
)

/** SOME_NEW_CODE as "Some new code". */
export function humanise(code: string): string {
  const words = code.split(/[_\s]+/).filter(Boolean)
  const text = words
    .map((word) => (ACRONYMS.has(word.toUpperCase()) ? word.toUpperCase() : word.toLowerCase()))
    .join(' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

const isCode = (value: string) => /^[A-Za-z][A-Za-z0-9]*([_-][A-Za-z0-9]+)*$/.test(value)

/** The wording for a code; a value that is already a sentence is left alone. */
export function codeLabel(code: string): string {
  return LABELS[code] ?? (isCode(code) ? humanise(code) : code)
}

export function statusLabel(code: string | null | undefined, missing = 'Unavailable'): string {
  return code ? codeLabel(code) : missing
}

const RULES: Record<string, string> = {
  'R-WARMUP': 'Enough candles',
  'R-FRESH': 'Latest candle',
  'R-HISTORY': 'Price history',
  'R-ST': 'SuperTrend (5 min)',
  'R-MTF': 'SuperTrend (15 min)',
  'R-MACD': 'MACD',
  'R-ADX': 'ADX trend strength',
  'R-VWAP': 'VWAP',
  'R-PCR': 'Put-call ratio',
  'R-CANDLE': 'Previous candle break',
  'R-VOLUME': 'Volume',
  'R-CONFIDENCE': 'Signal strength',
}

export function ruleLabel(rule: string): string {
  return RULES[rule] ?? humanise(rule.replace(/^R-/, ''))
}

/** A decision's reason: a rule with its explanation, or a refusal code. */
export function reasonLabel(reason: string): string {
  const match = /^(R-[A-Z]+)(?::\s*(.+))?$/.exec(reason)
  if (!match) return codeLabel(reason)
  return match[2] ? `${ruleLabel(match[1])}: ${codeLabel(match[2])}` : ruleLabel(match[1])
}

const INDICATORS: Record<string, string> = {
  supertrend: 'SuperTrend',
  macd: 'MACD',
  vwap: 'VWAP',
  adx: 'ADX',
  pcr: 'Put-call ratio',
}

export function indicatorLabel(name: string): string {
  return INDICATORS[name] ?? humanise(name)
}
