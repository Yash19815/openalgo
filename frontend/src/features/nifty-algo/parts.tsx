import { AlertTriangle, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { EmptyState } from '@/components/ui/empty-state'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn } from '@/lib/utils'
import { describeError } from './errors'
import {
  dateTime,
  dateTimeSeconds,
  INVALID,
  MISSING,
  type Numeric,
  pnlClass,
  signed,
} from './format'
import { reasonLabel, statusLabel } from './labels'

/** The NIFTY Algo arrangement of the shared Card: every section on a page is one of these. */
export function Section({
  title,
  description,
  actions,
  children,
}: {
  title: string
  description?: ReactNode
  actions?: ReactNode
  children: ReactNode
}) {
  return (
    <Card>
      <CardHeader className="max-sm:has-data-[slot=card-action]:grid-cols-1">
        <CardTitle>
          <h2>{title}</h2>
        </CardTitle>
        {description && <CardDescription className="max-w-prose">{description}</CardDescription>}
        {actions && (
          <CardAction className="max-sm:col-start-1 max-sm:row-span-1 max-sm:row-start-3 max-sm:mt-1 max-sm:justify-self-start">
            {actions}
          </CardAction>
        )}
      </CardHeader>
      <CardContent className="min-w-0 space-y-6">{children}</CardContent>
    </Card>
  )
}

export function Subsection({
  title,
  note,
  actions,
  children,
}: {
  title: string
  note?: ReactNode
  actions?: ReactNode
  children?: ReactNode
}) {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-medium">{title}</h3>
          {note && <Note className="mt-1">{note}</Note>}
        </div>
        {actions}
      </div>
      {children}
    </div>
  )
}

export function Note({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cn('max-w-prose text-sm text-muted-foreground', className)}>{children}</p>
}

// Loading, empty and failed ---------------------------------------------------

export function Loading({ label, rows = 3 }: { label: string; rows?: number }) {
  return (
    <output className="block space-y-2">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, index) => (
        <Skeleton key={index} className="h-8 w-full" />
      ))}
    </output>
  )
}

/** Nothing to list. The larger form stands in for a whole section. */
export function Empty({
  children,
  icon,
  title,
}: {
  children: string
  icon?: LucideIcon
  title?: string
}) {
  if (icon && title) return <EmptyState icon={icon} title={title} description={children} />
  return <p className="py-2 text-sm text-muted-foreground">{children}</p>
}

/** A failed request or a refusal: what went wrong, then the way to try again. */
export function Failure({
  error,
  children,
  onRetry,
  retryLabel = 'Try again',
  retrying = false,
}: {
  error?: unknown
  children?: ReactNode
  onRetry?: () => void
  retryLabel?: string
  retrying?: boolean
}) {
  return (
    <Alert variant="destructive">
      <AlertTriangle className="h-4 w-4" aria-hidden />
      <AlertDescription className="space-y-3">
        <div>
          {error ? describeError(error).message : null}
          {error && children ? ' ' : null}
          {children}
        </div>
        {onRetry && (
          <Button size="sm" variant="outline" disabled={retrying} onClick={onRetry}>
            {retryLabel}
          </Button>
        )}
      </AlertDescription>
    </Alert>
  )
}

/** Confirms something the trader just did, or says what is happening. */
export function Status({ children }: { children: ReactNode }) {
  return <output className="block text-sm text-muted-foreground">{children}</output>
}

// Values ----------------------------------------------------------------------

/** A formatted value; the words for "no value" are muted so they never read as data. */
export function Value({ children, className }: { children: string; className?: string }) {
  const absent = children === MISSING || children === INVALID
  return (
    <span className={cn(absent && 'font-sans text-muted-foreground', className)}>{children}</span>
  )
}

/** Profit or loss, signed and coloured. The exact figure is kept in the tooltip. */
export function Pnl({ value, missing }: { value: Numeric; missing?: string }) {
  const text = signed(value, missing)
  return (
    <span className="font-mono tabular-nums" title={value == null ? undefined : String(value)}>
      <Value className={pnlClass(value)}>{text}</Value>
    </span>
  )
}

export function When({
  at,
  missing,
  seconds = false,
}: {
  at: string | null | undefined
  missing?: string
  seconds?: boolean
}) {
  const text = seconds ? dateTimeSeconds(at, missing) : dateTime(at, missing)
  return at ? <time dateTime={at}>{text}</time> : <Value>{text}</Value>
}

type Tone = 'default' | 'secondary' | 'destructive' | 'outline'

const TONES: Record<string, Tone> = {
  RUNNING: 'default',
  APPROVED: 'default',
  KILLED: 'destructive',
  FAILED: 'destructive',
  DEAD: 'destructive',
  REJECTED: 'destructive',
  EXIT_REQUIRED: 'destructive',
  CRITICAL: 'destructive',
}

export function StatusBadge({ status, tone }: { status: string; tone?: Tone }) {
  return <Badge variant={tone ?? TONES[status] ?? 'secondary'}>{statusLabel(status)}</Badge>
}

export type Detail = [label: string, value: ReactNode]

/** Label and value pairs in up to three columns, one hairline per row. */
export function DetailList({ rows, columns = 2 }: { rows: Detail[]; columns?: 1 | 2 | 3 }) {
  return (
    <dl
      className={cn(
        'grid gap-x-8 text-sm',
        columns > 1 && 'sm:grid-cols-2',
        columns > 2 && 'xl:grid-cols-3'
      )}
    >
      {rows.map(([label, value]) => (
        <div
          key={label}
          className="flex min-w-0 items-baseline justify-between gap-4 border-b py-2 last:border-b-0 sm:last:border-b"
        >
          <dt className="text-muted-foreground">{label}</dt>
          <dd className="min-w-0 break-words text-right font-medium tabular-nums">
            {typeof value === 'string' ? <Value>{value}</Value> : value}
          </dd>
        </div>
      ))}
    </dl>
  )
}

export interface Stat {
  label: string
  value: ReactNode
  detail?: ReactNode
}

/** The headline figures of a page, in the bordered tiles the strategy pages use. */
export function Stats({ items }: { items: Stat[] }) {
  return (
    <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {items.map((item) => (
        <div key={item.label} className="min-w-0 rounded-md border p-3">
          <dt className="text-xs text-muted-foreground">{item.label}</dt>
          <dd className="mt-1 break-words font-mono text-lg font-medium tabular-nums sm:text-xl">
            {typeof item.value === 'string' ? <Value>{item.value}</Value> : item.value}
          </dd>
          {item.detail && (
            <dd className="mt-1 text-xs text-muted-foreground tabular-nums">{item.detail}</dd>
          )}
        </div>
      ))}
    </dl>
  )
}

/** Reasons in plain words. */
export function Reasons({
  codes,
  empty,
  label,
}: {
  codes: string[]
  empty: string
  label: string
}) {
  if (!codes.length) return <Empty>{empty}</Empty>
  return (
    <ul className="list-disc space-y-1 pl-5 text-sm" aria-label={label}>
      {[...new Set(codes)].map((code) => (
        <li key={code}>{reasonLabel(code)}</li>
      ))}
    </ul>
  )
}

export const yesNo = (value: boolean) => (value ? 'Yes' : 'No')

// Tables ----------------------------------------------------------------------

export interface Column<T> {
  header: string
  cell: (row: T) => ReactNode
  /** Right-aligned monospace figures, with the header aligned to match. */
  numeric?: boolean
  /** Prose that may wrap instead of widening the table. */
  wrap?: boolean
  hideHeader?: boolean
}

/** "Not set" in a column of figures is a word, so it is not set as a figure. */
const wordsOnly = (column: Column<never>, value: string) =>
  column.numeric && !/\d/.test(value) ? 'font-sans text-muted-foreground' : undefined

export function DataTable<T>({
  label,
  columns,
  rows,
  rowKey,
  empty,
  selected,
}: {
  label: string
  columns: Column<T>[]
  rows: T[]
  rowKey: (row: T, index: number) => string | number
  empty: string
  selected?: (row: T) => boolean
}) {
  if (!rows.length) return <Empty>{empty}</Empty>
  return (
    <Table aria-label={label}>
      <TableHeader>
        <TableRow>
          {columns.map((column) => (
            <TableHead
              key={column.header}
              scope="col"
              className={cn(column.numeric && 'text-right')}
            >
              {column.hideHeader ? <span className="sr-only">{column.header}</span> : column.header}
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row, index) => (
          <TableRow key={rowKey(row, index)} data-state={selected?.(row) ? 'selected' : undefined}>
            {columns.map((column) => {
              const value = column.cell(row)
              return (
                <TableCell
                  key={column.header}
                  className={cn(
                    column.numeric && 'text-right font-mono tabular-nums',
                    column.wrap && 'min-w-48 max-w-md whitespace-normal'
                  )}
                >
                  {typeof value === 'string' ? (
                    <Value className={wordsOnly(column, value)}>{value}</Value>
                  ) : (
                    value
                  )}
                </TableCell>
              )
            })}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

// Forms -----------------------------------------------------------------------

export function Field({
  id,
  label,
  help,
  error,
  className,
  children,
}: {
  id: string
  label: string
  help?: ReactNode
  error?: string
  className?: string
  children: ReactNode
}) {
  return (
    <div className={cn('min-w-0 space-y-2', className)}>
      <Label htmlFor={id}>{label}</Label>
      {children}
      {help && (
        <p id={`${id}-help`} className="text-xs text-muted-foreground">
          {help}
        </p>
      )}
      {error && (
        <p role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  )
}

export function Fields({ children }: { children: ReactNode }) {
  return <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{children}</div>
}

/** Radix refuses an empty item value, so "no choice" is carried by this one. */
const NONE = '__none__'

export function Choice({
  id,
  value,
  options,
  placeholder,
  disabled,
  onChange,
}: {
  id: string
  value: string
  options: readonly (readonly [value: string, label: string])[]
  placeholder?: string
  disabled?: boolean
  onChange: (value: string) => void
}) {
  const known = options.some(([option]) => option === value)
  return (
    <Select
      value={known ? value || NONE : ''}
      disabled={disabled}
      onValueChange={(next) => onChange(next === NONE ? '' : next)}
    >
      <SelectTrigger id={id} className="w-full">
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent>
        {options.map(([option, label]) => (
          <SelectItem key={option || NONE} value={option || NONE}>
            {label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

export function Check({
  id,
  label,
  checked,
  disabled,
  describedBy,
  onChange,
}: {
  id: string
  label: string
  checked: boolean
  disabled?: boolean
  describedBy?: string
  onChange: (checked: boolean) => void
}) {
  return (
    <div className="flex items-start gap-2">
      <Checkbox
        id={id}
        className="mt-0.5"
        checked={checked}
        disabled={disabled}
        aria-describedby={describedBy}
        onCheckedChange={(value) => onChange(value === true)}
      />
      <Label htmlFor={id} className="leading-snug font-normal">
        {label}
      </Label>
    </div>
  )
}

export function Actions({ children }: { children: ReactNode }) {
  return <div className="flex flex-wrap items-center gap-2">{children}</div>
}
