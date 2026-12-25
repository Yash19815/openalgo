/** Human labels for backend refusal, readiness and status codes. The raw code stays visible. */
const LABELS: Record<string, string> = {
  // Entry locks (Phase 3b)
  COOLDOWN_ACTIVE: 'Loss cooldown active for this session',
  COOLDOWN_UNRESOLVED: 'Loss cooldown date not yet resolved',
  MONTHLY_LOSS_LOCK: 'Monthly loss limit reached',
  MONTHLY_PROFIT_LOCK: 'Monthly profit target reached',
  CALENDAR_UNAPPROVED: 'No approved NFO calendar for this year',
  DAILY_ENTRY_USED: 'Session entry allowance already used',
  SPOT_REFERENCE_UNAVAILABLE:
    'Fresh NIFTY spot is unavailable. Check the market feed before the next assessment.',
  DATA_PIPELINE_UNAVAILABLE:
    'Market data is unavailable. Check your broker connection and market feed, then wait for the next assessment.',
  OTM_PROHIBITED: 'The option is out of the money at the current NIFTY spot, so it was not bought.',
  MASTER_FRESHNESS_UNVERIFIED:
    "Today's contract list is not verified yet. Wait for the daily contract download to finish.",
  INSTRUMENT_IDENTITY_MISMATCH:
    "The contract no longer matches today's contract list. Wait for the next assessment.",
  RUNNER_RESTORE_FAILED:
    'Position monitoring could not restart. Check the server logs and restore monitoring before starting entries.',
  // Scheduled PCR readings (3.4.0). The page shows these sentences without the code.
  PCR_FIRST_READING_PENDING:
    'The first reading of the day is taken at 09:30. New entries wait for it.',
  PCR_READING_DUE: 'The reading for this hour is being taken. New entries wait for it.',
  PCR_ENTRY_WINDOW_CLOSED:
    'The entry window has closed for today. Readings start again on the next trading day.',
  PCR_MARKET_CLOSED: 'The market is closed today. Readings start again on the next trading day.',
  PCR_CALENDAR_UNCONFIRMED:
    'Trading days are not confirmed. Approve this year on the Session Calendar page.',
  PCR_MONITOR_DISCONNECTED:
    'The paper monitor is not running. Choose Connect paper monitor on the Dashboard.',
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
  PCR_EXPIRY_UNAVAILABLE:
    'No option contracts are listed for the chosen expiry. Check the PCR expiry in Strategy Settings.',
  MARKET_DATA_AUTH_UNAVAILABLE:
    'OpenAlgo has no API key to read quotes with. Create one on the API Key page.',
  MASTER_UNIVERSE_INVALID:
    "Today's contract list is incomplete. Download it again on the Master Contract page.",
  INSTRUMENT_MASTER_BROKER_MISMATCH:
    "Today's contract list belongs to another broker. Download it again on the Master Contract page.",
  // Live readiness (Phase 5)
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
  // Calendar validation (Phase 3a)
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
  // Research outcomes (Phase 4)
  THRESHOLD_FAVORABLE: 'Favorable threshold reached',
  THRESHOLD_ADVERSE: 'Adverse threshold reached',
  WINDOW_45M: '45-minute window ended',
  SESSION_CUTOFF: 'Session cutoff reached',
  // Zero-trade report reasons (Phase 6)
  NO_ASSESSMENT_RECORDED: 'No signal assessment was recorded',
  NO_ELIGIBLE_SIGNAL: 'No eligible signal in the session',
  ENTRY_NOT_FILLED: 'Entry order expired or was not filled',
  NO_ENTRY_ATTEMPTED: 'No entry was attempted',
  KILL_SWITCH: 'Kill switch activated',
}

export function codeLabel(code: string): string {
  return LABELS[code] ?? code.replaceAll('_', ' ').toLowerCase()
}
