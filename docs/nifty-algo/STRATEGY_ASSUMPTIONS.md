# Strategy assumptions and rule provenance

Current strategy configuration: 3.7.0. The strategy is a research hypothesis, not a
calibrated probability model or a claim of historical profitability.

The current phase requirements in PAPER_SYSTEM_DESIGN.md supersede the older
v2 sizing and entry-window assumptions. Advanced feature limitations are
recorded in ADVANCED_FEATURES_READINESS.md; earlier audit counts do not certify
later changes.

## Explicit user requirements

- Maximum initial stop distance: 8% of the confirmed simulated option fill; tighter is allowed.
- Trailing candidates: [1.5, 2.0]; effective distance: minimum, 1.5 option-premium price units.
- Profit target: a deterministic strength-sensitive percentage between 10% and 15% of entry premium.
- Five mandatory gates, completed 5-minute entries and 15-minute confirmation, independent risk approval, long NIFTY CE/PE only, isolated paper execution.

## Entry rules in 3.7.0

Provenance: the 3.4.0 PCR levels, the MACD zero line and the candle and volume
confirmation come from a secondary summary of the video. They are not verified
from the footage;
see [VIDEO_STRATEGY_ANALYSIS.md](VIDEO_STRATEGY_ANALYSIS.md). The reading
times, the retry timing, the validity allowance and the 20-candle volume
average are the owner's implementation choices, not claims about the video.
Every rule below remains a research assumption.

| Rule | 3.4.0 to 3.7.0 | 3.3.0 and earlier |
| --- | --- | --- |
| PCR source | One reading over REST per slot: every 10 minutes from 09:30 to 14:40 IST (3.4.0: hourly, 09:30 to 14:30) | Websocket quotes at most 90 seconds old and 5 seconds apart |
| PCR strikes (`pcr_strike_window`) | 3.7.0: ATM and 4 strikes on each side by default, 2 to 20 allowed. 3.4.0 to 3.6.0: every listed strike | Every listed strike |
| PCR below 1.0 | CE blocked, PE allowed | The same |
| PCR from 1.0 to below 1.5 | Neutral: both sides allowed, no PCR points | Both sides blocked |
| PCR 1.5 and above | CE allowed, PE blocked | The same |
| MACD zero line (`macd_zero_required`) | On by default: CE above zero, PE below zero | Off by default |
| MACD crossover age (`crossover_freshness`) | No limit by default; 0 to 20 sets a maximum (3.4.0 and 3.5.0: at most 2) | At most 2 (3.1.0: 3 by default) |
| Previous candle (`previous_candle_break`) | On by default: CE closes above the previous high, PE below the previous low | Off by default |
| Volume (`volume_confirmation`, `volume_lookback`) | On by default: the latest closed 5-minute futures candle has more volume than the average of the 20 closed candles before it | No such rule |

**The strikes counted from 3.7.0.** The ratio of the entry rule and of the strength
score counts the ATM strike and `pcr_strike_window` strikes on each side, in consecutive
50-point steps. ATM is found by `contract_resolver.atm_reference` from the NIFTY index
price, which is requested in the same call as the option chain. The strikes stay fixed
for that reading and are chosen again at the next one. Each strike needs a CE and a PE
with a valid quote. A missing index price, ATM strike, near strike or near quote rejects
the reading, which is retried; it never falls back to the whole chain or to fewer
strikes, and a gap near the money is not bridged with a strike farther out.

The whole-chain ratio is still computed as described below and stored beside the other
one, with both sets of totals, the index price, the ATM strike and the strikes used. It
is information only. A failed far quote stores it as unavailable and does not reject the
reading. A reading is used only by the strategy version and window it was taken for.

Resolution note, 2026-12-31: on that day the whole chain gave 0.66 at 13:00, and at
14:01 the strikes near the money gave 1.35 (2 each side) and 1.21 (5 each side). The
owner chose 4 each side. This is a hypothesis: one day at two different times does not
show that the ratio near the money predicts better, and the change has not been shown to
be profitable.

**The scheduled reading.** Each reading fetches every listed CE and PE strike of
one expiry in today's verified instrument master, requested through the shared
multi-quote service with its own batching and rate limits. The whole-chain ratio is total
put OI over total call OI, or volume when `pcr_kind` is `VOLUME`. A missing or
errored contract, or a call total of zero, rejects the whole-chain ratio (up to 3.6.0,
the reading); nothing is
estimated or filled in. A strike listed with only a CE or only a PE is normal: its
one contract counts in its side's total, and the number of such strikes is logged
with the reading. A list with no CE or no PE at all is rejected. OI of zero on a
contract is valid. The Angel mapping
reports a missing OI as zero, so the number of zero-OI contracts is stored and
logged with each reading.

The broker's reply carries no exchange time for these totals. The start and the
completion of the fetch are recorded, and the completion is only when the reading
became available to the strategy. The 90-second and 5-second limits do not apply.

A failed fetch is tried again after 20 seconds up to three times, then once a
minute until it succeeds or the next reading is due. A reading may be used until
10 minutes after the next one is due, never on another day, and the 14:40
reading until the entry window closes. After that PCR is unavailable and entries
are blocked. An assessment uses the latest finished reading and never waits for
a fetch. Stored 3.4.0 records keep their hourly slots at half past, the 14:30
reading last, and a 15-minute allowance, so their decisions replay unchanged. A restart reuses the stored reading of the current time. Nothing is
fetched on a closed day, outside the session, or by Assess native history.

**Volume.** The average spans the previous session early in the day, because it
counts closed candles, not candles of today. A missing or invalid volume makes
the rule unavailable and blocks the entry.

**Moving from 3.6.0.** Every saved value is kept, including raised loss limits and the
MACD crossover limit, and `pcr_strike_window` 4 is added. The same safeguards apply as
below.

**Moving from 3.5.0.** The strikes counted and the MACD crossover age limit change. A saved
`crossover_freshness` of 2 or more becomes null, meaning no limit. A stricter 0 or 1 is the
trader's choice and is kept, and so is every other setting, including the
zero-line switch. The migration waits until there is no open position and no
pending order, and leaves entries paused. Older records that can migrate follow
the same rule for this setting.

**Moving from 3.4.0.** The reading times and the allowance change as well. More readings mean more quote requests
to the broker (32 a day instead of 6); this has not been tried against a real
broker session.

**Moving from 3.3.0.** The migration switches on the zero-line, candle and volume
rules, removes the MACD age limit as above and keeps every other setting. It waits until there is no open position and
no pending order, and leaves entries paused. Stored 3.1.0, 3.2.0 and 3.3.0 records
keep their identity, their rules and their charges. Exits, risk limits, sizing,
the entry window, SuperTrend, ADX, VWAP and strike selection are unchanged.

## Research defaults retained or introduced

Analysis uses the nearest eligible NIFTY future's actual OHLCV. Spot is a
separate strike reference. New configurations use SuperTrend ATR 20 and multiplier 2 on both timeframes; MACD uses
12/26/9 and a recent crossover (below); ADX uses Wilder 14
and minimum 25. Zero-line and DI confirmation remain configurable (zero-line is
on by default from 3.4.0). Session
VWAP uses the same future's completed entry-candle typical price and volume;
missing session opening data or volume blocks execution, including a current
session whose first completed entry candle does not start at the open. Maximum
VWAP extension is 80 basis points. At least 80 entry and higher-timeframe bars
are required. Histories never combine futures identities across rollover.

Missing broker candles are never repaired or interpolated. A gap inside the
session being evaluated blocks that series. A gap in an earlier session
discards everything up to it, and only the verified continuous suffix after the
latest gap is evaluated; the 80-bar warm-up, freshness, 15-minute and session
VWAP requirements then apply to that suffix unchanged. Before this, one missing
minute anywhere in the nine-day window blocked every signal until that day left
the window.

PCR defaults to OI, with volume explicitly selectable. Up to 3.6.0 the scope is one dated
expiry's full native master strike universe, not the 47-strike tracker window; 3.7.0
counts the strikes near the money as described above.
An optional `pcr_expiry` preserves a selected expiry; otherwise the nearest
eligible expiry is chosen. Up to 3.3.0 CE and PE must cover identical strikes, the
maximum source age is 90 seconds, the maximum cross-leg skew is five seconds and
a value from 1.0 to below 1.5 passes neither side; 3.4.0 and later use the scheduled reading
and levels above.
The exact complete-market coverage and subscription entitlement require real
broker verification. Unknown master freshness or missing source fields block.

New paper accounts start with ₹20,000; existing balances never reset. Sizing
permits 1–3 lots subject to confidence, capital, depth, at most the saved planned
loss limit (₹400 by default) including estimated costs and buffer, and at least ₹350 projected net
reward. Only one primary entry per session is allowed. The retained 1.5% daily
loss gate is additional protection. Primary entry is 10:30–before 14:45 IST;
the holding limit is 45 minutes and exits are requested by 15:10 or five minutes
before an earlier native NFO close. The approved NFO calendar is required;
special sessions remain disabled. A loss blocks the next eligible session.
Monthly loss locks at the saved limit (₹2,000 by default); an optional configured profit target latches its
own monthly lock. Locks do not block exits or reset equity.

Existing 3.1.0/3.2.0 configurations, decisions, orders, protection and research
retain their pinned parameters. Migration pauses entries and waits for all
pending orders and open positions to clear. Explicit legacy 10/3 values are
ambiguous and require the trader to review an upgrade in settings and save a
3.3.0 configuration. Explicit custom values are preserved. Missing legacy
indicator keys prove implicit defaults and can migrate automatically. No
balance, ledger or historical configuration is reset or rewritten.

The owner approved five-indicator-v2-pinned on 2026-11-25: SuperTrend duration
/10, ATR distance /3, and MACD recency /3 independent of the eligibility window.
Historical versions retain five-indicator-v1, including its original relative
MACD recency. See CONFIDENCE_OWNER_DECISION_2026-11.md. Historical SDK 10/3
evidence remains applicable to its pinned configurations; the 20/2 suite is separate.

## The planned loss and monthly loss limits

| Setting | Default | 3.7.0 allows | 3.6.0 allows | 3.1.0 to 3.5.0 allow |
| --- | --- | --- | --- | --- |
| `max_planned_loss` | 400 | 0 to 1150 | 0 to 900 | 0 to 400 |
| `monthly_loss_limit` | 2000 | 0 to 10000 | 0 to 10000 | 0 to 2000 |

Resolution note, 2026-12-30: contracts are ATM or ITM in the nearest expiry. With the
8% stop, one lot of 65, one tick of slippage and the estimated charges and buffer, a
limit of 400 refuses an ask above about 63.65, so signals would rarely become paper
trades. The owner accepts a planned loss of up to 900 a trade, in paper trading only,
which fits an ask up to about 157.40. Values above 400 are not approved for live use.

Resolution note, 2026-12-31: 3.7.0 raises the ceiling to 1150, again in paper trading
only, which fits an ask up to about 204.30. It has not been shown to be profitable.

The planned loss is an estimate at the stop price; a gap through the stop can lose
more. A larger limit also admits two or three lots of a cheaper option when the score
allows them. One planned loss near 1150 is above the 1.5% daily loss gate (300 on
20,000), as 400 already was, so a full loss still ends the day. The profit lock at 400
with its 350 floor is a separate setting and did not change.

No saved setting is changed automatically. Moving a record to 3.7.0 never brings in more
than its own version allowed.

## The MACD crossover age

From 3.6.0 the latest MACD crossover qualifies at any age. `crossover_freshness` is
null by default, meaning no limit. A whole number from 0 to 20 sets a maximum age in
completed 5-minute candles; the crossover candle is age 0.

Forming candles never count. The crossover must also match the trade
direction and the histogram must still agree with it. The zero-line confirmation
is on by default from 3.4.0 and optional.

Resolution note, 2026-12-30: versions 3.2.0 to 3.5.0 admitted ages 0 to 2. On 56 past
days a limit of 5 gave exactly the same signals as 2, on 15 days, while no limit gave a
signal on 36 days. The owner removed the limit to collect paper trades faster. This is
a hypothesis: the count says how often a signal appears, not whether it makes money,
and the rule has not been shown to be profitable. Without a limit an entry can come
late in a move. Stored records of older versions keep their own limit, a record that
omits the setting still means 2, and a null limit is refused for them.

Resolution note, 2026-11-24: strategy 3.1.0 compared `cross_age <= 3`, which
admitted four candles (ages 0 to 3) against the wording above. The owner
approved the three-candle reading, and 3.2.0 implements it. Stored 3.1.0 records still
replay with their own rule but never decide a new entry. Root cause,
compatibility and tests:
[MACD_THREE_CANDLE_WINDOW_2026-11.md](MACD_THREE_CANDLE_WINDOW_2026-11.md).

## The at-the-money strike

Entries are at the money or in the money; out of the money is refused. The
selector, admission, the locked write, fill and replay share one rule
(`contract_resolver.atm_reference`). On today's verified master, for the same
exchange, NIFTY, expiry and side, the ATM strike is the nearest listed strike,
the lower at an exact midpoint, and only when listed strikes lie on both sides
of spot and it is within 25 points of spot. NSE lists NIFTY weekly and monthly
options every 50 points at all index levels (35 strikes each side of the money),
so the nearest strike on a complete ladder is never farther than 25 points.
Source: NSE, NIFTY 50 F&O, Strike Price Intervals, read 24 November 2026; the
page shows no effective date and the circular that set the row was not
retrieved. Quarterly and half-yearly contracts use wider intervals and are never
selected: the selector takes the nearest expiry.

With no such strike (a gap near spot, a partial master, spot outside the
ladder) nothing is called ATM, the strict spot comparison applies, an
out-of-the-money option is refused, and an ATM or ITM selection is refused with
`ATM_REFERENCE_UNVERIFIED`. Missing strikes are never filled in. Whether a real
broker master lists every strike NSE lists is not verified; the tests use
synthetic ladders.

November 2026 execution correction: between grid strikes, both actual adjacent
50-point grid records must be present. The lower grid strike wins a midpoint
tie even when another master row is closer. An exact listed grid strike needs
no interpolation. ITM selection requires the strike exactly one interval inside
ATM; it refuses a missing adjacent strike instead of substituting a deeper one.
Pending primary entries expire at the earliest of their TTL, configured entry
cutoff, 14:45 IST and five minutes before session close, including replay.

## Strength method: five-indicator-v2-pinned (3.3.0 to 3.7.0)

Scoring runs only after every mandatory gate passes. Each component is clipped
to [0,1], receives weight 0.2 and contributes at most 20 points:

| Component | Normalized strength |
| --- | --- |
| SuperTrend | Half confirmed duration / 10, half absolute trend distance / (3 ATR) |
| MACD | Half crossover recency `1 - age/3` (zero from age 3, never negative), half directional histogram / ATR |
| VWAP | `1 - abs(extension_bps)/configured_limit`; passing directional alignment is mandatory |
| ADX | `(ADX - minimum)/max(1,100-minimum)` |
| PCR | Directional margin beyond the qualifying threshold divided by that threshold; a neutral reading from 3.4.0 on earns 0 |

Contributions retain normalized values, weights, points and explanations.
The sum, rounded to six decimals, is a strength score from 0 to 100.
Nominal target fraction is `target_min + (target_max-target_min)*score/100`.
Higher strength permits the configured lot-score tiers but never relaxes risk. Invalid scoring rejects
entry. Tick rounding preserves target bounds; if no valid tick exists inside
them, entry is rejected. Both nominal and tick-adjusted target fractions are
retained with the trade.

Trailing activation at entry +1.5 premium points is an implementation
assumption, independently configurable. Entry 100 produces initial stop 92;
bid 101.50 arms the trail; eligible peak 106 gives stop 104.50; peak 110 gives
108.50. A falling bid never lowers protection. Thresholds round upward to
valid contract ticks. Gaps, latency, stale data and insufficient depth can
produce worse realized results or leave an exit unfilled.

Configured fees are deterministic research estimates, not a statement of
current statutory rates. Brokerage and transaction, GST, STT, stamp and SEBI
rates are versioned. Verify their applicable effective rates before forwarding
a real-market paper study. Costs are included in sizing, final admission and
journal P&L. No historical accuracy is inferred from synthetic fixtures.
