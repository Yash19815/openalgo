import { fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import type { DataRecord } from './api'
import { KeySettings } from './KeySettings'

const value = {
  confidence_method: 'five-indicator-v2-pinned',
  strategy_version: '3.7.0',
  pcr_strike_window: 4,
  atr_period: 20,
  atr_multiplier: 2,
  selection: 'ATM',
  monthly_loss_limit: '2000',
  monthly_profit_target: null,
}

/** What a record before 3.7.0 holds: no strike setting. */
const { pcr_strike_window: _, ...older } = value

const confirmations = {
  macd_zero_required: true,
  previous_candle_break: true,
  volume_confirmation: true,
}

describe('SuperTrend structured settings', () => {
  it('shows effective inputs and writes both numeric values into the configuration draft', () => {
    const onChange = vi.fn()
    render(<KeySettings value={value} onChange={onChange} />)
    expect(screen.getByLabelText('SuperTrend length')).toHaveValue(20)
    expect(screen.getByLabelText('SuperTrend factor')).toHaveValue(2)
    fireEvent.change(screen.getByLabelText('SuperTrend length'), { target: { value: '21' } })
    expect(onChange).toHaveBeenLastCalledWith({ ...value, atr_period: 21 })
    fireEvent.change(screen.getByLabelText('SuperTrend factor'), { target: { value: '2.5' } })
    expect(onChange).toHaveBeenLastCalledWith({ ...value, atr_multiplier: 2.5 })
  })

  it('marks invalid length and factor using backend limits', () => {
    render(
      <KeySettings value={{ ...value, atr_period: 1.5, atr_multiplier: 0 }} onChange={vi.fn()} />
    )
    expect(screen.getByLabelText('SuperTrend length')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByLabelText('SuperTrend factor')).toHaveAttribute('aria-invalid', 'true')
  })

  it('requires an explicit upgrade action for legacy 10/3 and only changes the draft', () => {
    const onChange = vi.fn()
    const legacy = {
      ...older,
      strategy_version: '3.2.0',
      confidence_method: 'five-indicator-v1',
      atr_period: 10,
      atr_multiplier: 3,
    }
    render(<KeySettings value={legacy} onChange={onChange} />)
    expect(onChange).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Review approved 20/2 upgrade' }))
    expect(onChange).toHaveBeenCalledWith({ ...value, crossover_freshness: null, ...confirmations })
    expect(legacy.atr_period).toBe(10)
  })

  it('switches on the newer entry rules and keeps every other 3.3.0 setting', () => {
    const onChange = vi.fn()
    const saved: DataRecord = {
      ...older,
      strategy_version: '3.3.0',
      atr_period: 10,
      atr_multiplier: 3,
      crossover_freshness: 1,
      macd_zero_required: false,
      previous_candle_break: false,
    }
    render(<KeySettings value={saved} onChange={onChange} />)
    fireEvent.click(screen.getByRole('button', { name: 'Review 3.7.0 entry rules' }))
    expect(onChange).toHaveBeenCalledWith({
      ...saved,
      strategy_version: '3.7.0',
      pcr_strike_window: 4,
      ...confirmations,
    })
  })

  it.each([
    ['3.4.0', 0, 0],
    ['3.4.0', 1, 1],
    ['3.4.0', 2, null],
    ['3.5.0', 0, 0],
    ['3.5.0', 1, 1],
    ['3.5.0', 2, null],
  ])('moves %s with a MACD window of %i to 3.7.0 with %s and keeps every other setting', (version, saved, expected) => {
    const onChange = vi.fn()
    const stored = {
      ...older,
      strategy_version: version,
      crossover_freshness: saved,
      macd_zero_required: false,
      volume_confirmation: false,
    }
    render(<KeySettings value={stored} onChange={onChange} />)
    fireEvent.click(screen.getByRole('button', { name: 'Review 3.7.0 update' }))
    expect(onChange).toHaveBeenCalledWith({
      ...stored,
      strategy_version: '3.7.0',
      pcr_strike_window: 4,
      crossover_freshness: expected,
    })
  })

  it.each([
    ['3.3.0', 2, null],
    ['3.2.0', 1, 1],
    ['3.2.0', 2, null],
    ['3.1.0', 3, null],
  ])('gives %s with a MACD window of %i the window the server would: %s', (version, saved, expected) => {
    const onChange = vi.fn()
    const stored = { ...older, strategy_version: version, crossover_freshness: saved }
    render(<KeySettings value={stored} onChange={onChange} />)
    fireEvent.click(screen.getByRole('button', { name: /^Review/ }))
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        strategy_version: '3.7.0',
        crossover_freshness: expected,
        pcr_strike_window: 4,
      })
    )
  })

  it.each([
    [null],
    [0],
    [2],
    [5],
  ])('moves 3.6.0 with a MACD limit of %s to 3.7.0 and only adds the strike setting', (limit) => {
    const onChange = vi.fn()
    const stored = {
      ...older,
      strategy_version: '3.6.0',
      crossover_freshness: limit,
      macd_zero_required: false,
      max_planned_loss: '900',
      monthly_loss_limit: '10000',
      max_lots: 2,
    }
    render(<KeySettings value={stored} onChange={onChange} />)
    expect(onChange).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Review 3.7.0 update' }))
    expect(onChange).toHaveBeenCalledWith({
      ...stored,
      strategy_version: '3.7.0',
      pcr_strike_window: 4,
    })
  })

  const strikes = 'Strikes counted on each side of the ATM strike'

  it.each([
    [2, false],
    [4, false],
    [20, false],
    [1, true],
    [21, true],
    [4.5, true],
  ])('checks %s strikes on each side against 2 to 20', (window, invalid) => {
    render(<KeySettings value={{ ...value, pcr_strike_window: window }} onChange={vi.fn()} />)
    expect(screen.getByLabelText(strikes).getAttribute('aria-invalid') === 'true').toBe(invalid)
    if (invalid)
      expect(screen.getByText(`${strikes}: Enter a whole number from 2 to 20.`)).toBeInTheDocument()
  })

  it('writes the strike setting as a number and hides it for an older version', () => {
    const onChange = vi.fn()
    const { rerender } = render(<KeySettings value={value} onChange={onChange} />)
    expect(screen.getByLabelText(strikes)).toHaveValue(4)
    expect(screen.getByText(/4 on each side makes 9 strikes/)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText(strikes), { target: { value: '5' } })
    expect(onChange).toHaveBeenLastCalledWith({ ...value, pcr_strike_window: 5 })
    rerender(<KeySettings value={{ ...older, strategy_version: '3.6.0' }} onChange={onChange} />)
    expect(screen.queryByLabelText(strikes)).not.toBeInTheDocument()
  })

  const crossover = () => screen.getByLabelText('Oldest MACD crossover (candles)')

  it.each([
    [null, false],
    [0, false],
    [20, false],
    [21, true],
    [-1, true],
    [2.5, true],
  ])('checks a MACD crossover limit of %s against 0 to 20 or empty', (limit, invalid) => {
    render(<KeySettings value={{ ...value, crossover_freshness: limit }} onChange={vi.fn()} />)
    expect(crossover().getAttribute('aria-invalid') === 'true').toBe(invalid)
    expect(crossover()).toHaveDisplayValue(limit === null ? '' : String(limit))
    if (!invalid)
      expect(
        screen.getByText('A whole number from 0 to 20. Leave empty for no limit.')
      ).toBeInTheDocument()
  })

  it('saves an emptied MACD crossover limit as no limit and a number as a number', () => {
    const onChange = vi.fn()
    render(<KeySettings value={{ ...value, crossover_freshness: 5 }} onChange={onChange} />)
    fireEvent.change(crossover(), { target: { value: '' } })
    expect(onChange).toHaveBeenLastCalledWith({ ...value, crossover_freshness: null })
    fireEvent.change(crossover(), { target: { value: '12' } })
    expect(onChange).toHaveBeenLastCalledWith({ ...value, crossover_freshness: 12 })
  })

  it('never reads a mistyped MACD crossover limit as no limit', () => {
    let draft: DataRecord = { ...value, crossover_freshness: 5 }
    function Form() {
      const [current, setCurrent] = useState<DataRecord>(draft)
      draft = current
      return <KeySettings value={current} onChange={setCurrent} />
    }
    render(<Form />)
    fireEvent.change(crossover(), { target: { value: '1e' } })
    expect(draft.crossover_freshness).toBe('1e')
    expect(crossover()).toHaveDisplayValue('1e')
    expect(crossover()).toHaveAttribute('aria-invalid', 'true')
  })

  it('offers no upgrade for the current version', () => {
    render(<KeySettings value={value} onChange={vi.fn()} />)
    expect(
      screen.queryByRole('button', { name: /upgrade|update|entry rules/ })
    ).not.toBeInTheDocument()
  })

  it('requires charge review and preserves higher custom estimates in the draft', () => {
    const onChange = vi.fn()
    const stored = { ...value, brokerage: 25, stt_sell_rate: 0.000625 }
    render(<KeySettings value={stored} onChange={onChange} />)
    expect(onChange).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Review published charge estimate' }))
    expect(onChange).toHaveBeenCalledWith({
      ...stored,
      brokerage: 25,
      transaction_rate: 0.000355299,
      stt_sell_rate: 0.0015,
      gst_rate: 0.18,
      sebi_rate: 0.000001,
      stamp_buy_rate: 0.00003,
    })
    expect(stored.stt_sell_rate).toBe(0.000625)
  })
})

describe('loss limit maximums', () => {
  const plannedLoss = 'Largest planned loss per trade (₹)'
  const monthlyLoss = 'Monthly loss limit (₹)'
  const hint = 'Values above 400 are for paper trading only.'
  const limits = { ...value, max_planned_loss: '400' }

  it.each([
    ['3.7.0', plannedLoss, 'max_planned_loss', '1150', '1150.01'],
    ['3.7.0', monthlyLoss, 'monthly_loss_limit', '10000', '10000.01'],
    ['3.6.0', plannedLoss, 'max_planned_loss', '900', '900.01'],
    ['3.6.0', monthlyLoss, 'monthly_loss_limit', '10000', '10000.01'],
    ['3.5.0', plannedLoss, 'max_planned_loss', '400', '401'],
    ['3.5.0', monthlyLoss, 'monthly_loss_limit', '2000', '2001'],
  ])('%s allows "%s" up to its own maximum', (version, label, key, highest, above) => {
    const stored = { ...limits, strategy_version: version }
    const { rerender } = render(
      <KeySettings value={{ ...stored, [key]: highest }} onChange={vi.fn()} />
    )
    expect(screen.getByLabelText(label)).toHaveAttribute('aria-invalid', 'false')
    rerender(<KeySettings value={{ ...stored, [key]: above }} onChange={vi.fn()} />)
    expect(screen.getByLabelText(label)).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText(`${label}: Enter a number from 0 to ${highest}.`)).toBeInTheDocument()
  })

  it('says that a planned loss above 400 is for paper trading only', () => {
    const { rerender } = render(<KeySettings value={limits} onChange={vi.fn()} />)
    expect(screen.getByText(hint)).toBeInTheDocument()
    rerender(<KeySettings value={{ ...limits, strategy_version: '3.6.0' }} onChange={vi.fn()} />)
    expect(screen.getByText(hint)).toBeInTheDocument()
    rerender(<KeySettings value={{ ...limits, strategy_version: '3.5.0' }} onChange={vi.fn()} />)
    expect(screen.queryByText(hint)).not.toBeInTheDocument()
  })
})

describe('settings stored as fractions', () => {
  const rates = {
    ...value,
    premium_stop: '0.08',
    daily_loss_fraction: '0.015',
    early_booking_retrace_fraction: '0.30',
    transaction_rate: '0.000355299',
    sebi_rate: '0.000001',
    gst_rate: '0.18',
  }

  it('shows percentages and saves the exact fraction, leaving the rest untouched', () => {
    let draft: DataRecord = rates
    function Form() {
      const [current, setCurrent] = useState<DataRecord>(rates)
      draft = current
      return <KeySettings value={current} onChange={setCurrent} />
    }
    render(<Form />)
    expect(screen.getByLabelText('Stop loss (%)')).toHaveValue('8')
    expect(screen.getByLabelText('Daily loss limit (% of capital)')).toHaveValue('1.5')
    expect(screen.getByLabelText('SEBI turnover fee (%)')).toHaveValue('0.0001')
    expect(screen.getByLabelText('Exchange transaction charge (%)')).toHaveValue('0.0355299')

    const stop = screen.getByLabelText('Stop loss (%)')
    for (const typed of ['', '7', '7.', '7.0', '7.05']) {
      fireEvent.change(stop, { target: { value: typed } })
      expect(stop).toHaveDisplayValue(typed)
    }
    // Dividing these by 100 in floating point does not give the digits typed.
    const charge = screen.getByLabelText('Exchange transaction charge (%)')
    fireEvent.change(charge, { target: { value: '0.0355' } })
    fireEvent.change(charge, { target: { value: '0.0355299' } })
    expect(draft).toEqual({ ...rates, premium_stop: '0.0705' })
  })
})
