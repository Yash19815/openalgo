import { type PointerEvent, useState } from 'react'
import { amount, dateTime } from './format'
import { Empty } from './parts'

interface CurvePoint {
  timestamp: string
  value: string
}

const HEIGHT = 100

/**
 * A step curve of realized results: the value moves only when an exit fills.
 * Labels are HTML beside a stretched SVG, so they stay readable at any width.
 */
export function RealizedCurve({
  title,
  opening,
  start,
  points,
  inverted = false,
}: {
  title: string
  opening: string
  start: string
  points: CurvePoint[]
  /** Drawdown hangs down from zero. */
  inverted?: boolean
}) {
  const [active, setActive] = useState<number | null>(null)
  if (!points.length) return <Empty>{`No fills for ${title.toLowerCase()}.`}</Empty>
  const series = [{ timestamp: start, value: opening }, ...points]
  const values = series.map((point) => Number(point.value))
  const times = series.map((point) => Date.parse(point.timestamp))
  if (!values.every(Number.isFinite) || !times.every(Number.isFinite)) {
    return <Empty>{`${title} chart unavailable.`}</Empty>
  }
  const low = Math.min(...values)
  const high = Math.max(...values)
  const duration = Math.max(1, times[times.length - 1] - times[0])
  const x = (index: number) => ((times[index] - times[0]) * HEIGHT) / duration
  const y = (value: number) => {
    const share = high === low ? 0.5 : (value - low) / (high - low)
    return 4 + (inverted ? share : 1 - share) * (HEIGHT - 8)
  }
  const path = values
    .map((value, index) => (index === 0 ? `M${x(index)} ${y(value)}` : `H${x(index)} V${y(value)}`))
    .join(' ')
  const last = series.length - 1
  const at = active ?? last

  function follow(event: PointerEvent<SVGSVGElement>) {
    const box = event.currentTarget.getBoundingClientRect()
    if (!box.width) return
    const share = ((event.clientX - box.left) / box.width) * HEIGHT
    // The step in force at the pointer is the last fill at or before it.
    let index = 0
    while (index < last && x(index + 1) <= share) index += 1
    setActive(index)
  }

  return (
    <figure className="min-w-0 rounded-md border p-4">
      <figcaption className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <span className="text-sm font-medium">{title} (₹)</span>
        <span className="text-xs text-muted-foreground tabular-nums">
          {active === null ? 'Latest' : at === 0 ? 'Start' : dateTime(series[at].timestamp)}{' '}
          <span className="font-mono text-foreground">{amount(series[at].value)}</span>
        </span>
      </figcaption>
      <div className="mt-3 flex gap-3">
        <div className="flex flex-col justify-between text-right font-mono text-xs text-muted-foreground tabular-nums">
          <span>{amount(inverted ? low : high)}</span>
          <span>{amount(inverted ? high : low)}</span>
        </div>
        <svg
          role="img"
          aria-label={`${title} chart`}
          viewBox={`0 0 100 ${HEIGHT}`}
          preserveAspectRatio="none"
          className="h-40 min-w-0 flex-1 touch-pan-y overflow-visible"
          onPointerMove={follow}
          onPointerLeave={() => setActive(null)}
        >
          <title>
            {title}: {points.length} exit fills, from {amount(opening)} to{' '}
            {amount(points[points.length - 1].value)} rupees
          </title>
          {[4, HEIGHT - 4].map((line) => (
            <line
              key={line}
              x1="0"
              x2="100"
              y1={line}
              y2={line}
              className="stroke-border"
              vectorEffect="non-scaling-stroke"
            />
          ))}
          <path
            d={path}
            fill="none"
            strokeWidth="2"
            strokeLinejoin="round"
            className="stroke-primary"
            vectorEffect="non-scaling-stroke"
          />
          {active !== null && (
            <line
              x1={x(at)}
              x2={x(at)}
              y1="0"
              y2={HEIGHT}
              className="stroke-muted-foreground"
              vectorEffect="non-scaling-stroke"
            />
          )}
        </svg>
      </div>
      <div className="mt-2 flex justify-between gap-4 text-xs text-muted-foreground tabular-nums">
        <span>{dateTime(start)}</span>
        <span>{dateTime(points[points.length - 1].timestamp)} IST</span>
      </div>
    </figure>
  )
}
