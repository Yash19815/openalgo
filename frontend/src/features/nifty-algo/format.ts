/**
 * One way to write each kind of value on the NIFTY Algo pages.
 *
 * A missing value and a zero never look alike: every formatter returns MISSING
 * for null, undefined and '', INVALID for something that should be a number or a
 * time and is not, and "0.00" only for a real zero.
 */

export type Numeric = string | number | null | undefined

export const MISSING = 'Unavailable'
export const INVALID = 'Invalid'

const isMissing = (value: unknown) => value === null || value === undefined || value === ''

/** The number, null when there is none, NaN when the text is not a number. */
export function toNumber(value: Numeric): number | null {
  if (isMissing(value)) return null
  const number = Number(value)
  return Number.isFinite(number) ? number : Number.NaN
}

function grouped(value: number, minimum: number, maximum: number) {
  const text = new Intl.NumberFormat('en-IN', {
    minimumFractionDigits: minimum,
    maximumFractionDigits: maximum,
  }).format(value)
  // A small negative rounds to "-0.00", which reads as a loss.
  return /[1-9]/.test(text) ? text : text.replace('-', '')
}

function written(value: Numeric, missing: string, render: (number: number) => string) {
  const number = toNumber(value)
  if (number === null) return missing
  return Number.isNaN(number) ? INVALID : render(number)
}

/** Price, premium or amount without a currency sign: 1,23,456.78 */
export function amount(value: Numeric, missing = MISSING, digits = 2) {
  return written(value, missing, (number) => grouped(number, digits, digits))
}

/** Profit or loss: the sign is always written, and zero carries none. */
export function signed(value: Numeric, missing = MISSING, digits = 2) {
  return written(value, missing, (number) => {
    const text = grouped(number, digits, digits)
    return number > 0 && /[1-9]/.test(text) ? `+${text}` : text
  })
}

/** Rupees with the sign ahead of the symbol: ₹1,234.50 or -₹1,234.50 */
export function rupees(value: Numeric, missing = MISSING) {
  return written(value, missing, (number) => {
    const text = grouped(number, 2, 2)
    return text.startsWith('-') ? `-₹${text.slice(1)}` : `₹${text}`
  })
}

export function signedRupees(value: Numeric, missing = MISSING) {
  return written(value, missing, (number) => {
    const text = signed(number)
    return /^[+-]/.test(text) ? `${text[0]}₹${text.slice(1)}` : `₹${text}`
  })
}

/** Whole count: lots, quantity, volume, open interest. */
export function quantity(value: Numeric, missing = MISSING) {
  return written(value, missing, (number) => grouped(number, 0, 0))
}

/** A measure with no fixed precision, rounded only past `maximum` places. */
export function decimal(value: Numeric, missing = MISSING, maximum = 2) {
  return written(value, missing, (number) => grouped(number, 0, maximum))
}

/** A strike keeps its paise only when it has any: 22,000 or 292.50 */
export function strike(value: Numeric, missing = MISSING) {
  return written(value, missing, (number) => grouped(number, Number.isInteger(number) ? 0 : 2, 2))
}

/** A 0 to 1 fraction as a percentage. */
export function percent(fraction: Numeric, missing = MISSING, digits = 1) {
  return written(fraction, missing, (number) => `${grouped(number * 100, digits, digits)}%`)
}

/** Seconds as the two largest units. */
export function duration(seconds: Numeric, missing = MISSING) {
  return written(seconds, missing, (value) => {
    const total = Math.round(value)
    if (total < 60) return `${total} s`
    const minutes = Math.floor(total / 60)
    if (minutes < 60) return total % 60 ? `${minutes} min ${total % 60} s` : `${minutes} min`
    return minutes % 60 ? `${Math.floor(minutes / 60)} h ${minutes % 60} min` : `${minutes / 60} h`
  })
}

const IST = 'Asia/Kolkata'
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

const PARTS = new Intl.DateTimeFormat('en-GB', {
  timeZone: IST,
  year: 'numeric',
  month: 'numeric',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23',
})

function istParts(value: string | null | undefined) {
  if (isMissing(value)) return null
  const at = new Date(value as string)
  if (Number.isNaN(at.getTime())) return undefined
  return Object.fromEntries(PARTS.formatToParts(at).map((part) => [part.type, part.value]))
}

type Stamp = string | null | undefined

function stamp(value: Stamp, missing: string, render: (part: Record<string, string>) => string) {
  const parts = istParts(value)
  if (parts === null) return missing
  return parts === undefined ? INVALID : render(parts)
}

const day = (part: Record<string, string>) =>
  `${part.day} ${MONTHS[Number(part.month) - 1]} ${part.year}`

/** 19 Nov 2026, 10:30 in IST. Name the zone in the label or column header. */
export function dateTime(value: Stamp, missing = MISSING) {
  return stamp(value, missing, (part) => `${day(part)}, ${part.hour}:${part.minute}`)
}

/** The same with seconds, where the order of events matters. */
export function dateTimeSeconds(value: Stamp, missing = MISSING) {
  return stamp(value, missing, (part) => `${day(part)}, ${part.hour}:${part.minute}:${part.second}`)
}

/** An instant as an IST calendar day. */
export function istDay(value: Stamp, missing = MISSING) {
  return stamp(value, missing, day)
}

/** An instant as the YYYY-MM-DD its IST day is written in by the API. */
export function istIsoDate(value: string) {
  const part = istParts(value)
  return part ? `${part.year}-${part.month.padStart(2, '0')}-${part.day}` : ''
}

/** What a date and time box holds, read as IST, as the instant the API takes. */
export function istInstant(local: string) {
  const at = new Date(`${local}+05:30`)
  return Number.isNaN(at.getTime()) ? null : at.toISOString()
}

/** A recording or an experiment by when it was made; its id only when that is unknown. */
export function madeAt(kind: string, id: string, at: Stamp) {
  const when = dateTimeSeconds(at, '')
  return when && when !== INVALID ? `${kind} ${when}` : `${kind} ${id.slice(0, 13)}`
}

/** A calendar date with no time of day: 2026-11-19 is 19 Nov 2026 everywhere. */
export function calendarDate(value: Stamp, missing = MISSING) {
  if (isMissing(value)) return missing
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value as string)
  const month = match && MONTHS[Number(match[2]) - 1]
  return match && month ? `${match[3]} ${month} ${match[1]}` : INVALID
}

export function calendarMonth(value: Stamp, missing = MISSING) {
  if (isMissing(value)) return missing
  const match = /^(\d{4})-(\d{2})$/.exec(value as string)
  const month = match && MONTHS[Number(match[2]) - 1]
  return match && month ? `${month} ${match[1]}` : INVALID
}

/** Reward colour for a signed figure; zero and missing stay neutral. */
export function pnlClass(value: Numeric) {
  const number = toNumber(value)
  if (!number || !/[1-9]/.test(number.toFixed(2))) return ''
  return number > 0 ? 'text-green-600 dark:text-green-400' : 'text-red-600 dark:text-red-400'
}

/**
 * Move the decimal point of a plain decimal, digit for digit. A charge rate is
 * stored as a fraction and edited as a percentage; doing that in floating point
 * would save 0.00035529900000000003 for a rate nobody changed.
 */
export function shiftDecimal(value: string, places: number): string {
  const match = /^([+-]?)(\d*)\.?(\d*)$/.exec(value.trim())
  if (!match || !(match[2] || match[3])) return value
  const digits = match[2] + match[3]
  const point = match[2].length + places
  const padded = point < 0 ? '0'.repeat(-point) + digits : digits.padEnd(point, '0')
  const at = Math.max(point, 0)
  const whole = padded.slice(0, at).replace(/^0+(?=\d)/, '') || '0'
  const fraction = padded.slice(at).replace(/0+$/, '')
  const sign = match[1] === '-' ? '-' : ''
  return `${sign}${whole}${fraction && `.${fraction}`}`
}

/** A put-call ratio, rounded down so 0.998 never reads as the 1.00 level it is below. */
export function ratio(value: Numeric, missing = MISSING) {
  return written(value, missing, (number) => (Math.floor(number * 100 + 1e-9) / 100).toFixed(2))
}
