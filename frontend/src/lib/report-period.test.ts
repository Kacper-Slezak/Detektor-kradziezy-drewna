import { describe, expect, it } from 'vitest'

import { periodProblem, presetPeriod, weekDays } from './report-period'

// a Wednesday in the middle of the fourth quarter
const today = new Date(2026, 11, 2, 15, 30)

describe('presetPeriod', () => {
  it.each([
    ['7d', '2026-11-26'],
    ['30d', '2026-11-03'],
    ['month', '2026-12-01'],
    ['quarter', '2026-10-01'],
    ['year', '2026-01-01'],
  ] as const)('%s ends today and starts on %s', (preset, from) => {
    expect(presetPeriod(preset, today)).toEqual({ from, to: '2026-12-02' })
  })

  it('takes the quarter of the date, also in its first month', () => {
    expect(presetPeriod('quarter', new Date(2026, 3, 1))).toEqual({ from: '2026-04-01', to: '2026-04-01' })
  })
})

describe('periodProblem', () => {
  it('accepts one day and a whole leap year', () => {
    expect(periodProblem({ from: '2026-12-02', to: '2026-12-02' })).toBeNull()
    expect(periodProblem({ from: '2028-01-01', to: '2028-12-31' })).toBeNull()
  })

  it.each([
    ['an empty date', { from: '', to: '2026-12-02' }, 'missing'],
    ['the end before the start', { from: '2026-12-02', to: '2026-12-01' }, 'order'],
    ['more than 366 days', { from: '2025-01-01', to: '2026-01-02' }, 'tooLong'],
  ] as const)('finds %s', (_, period, problem) => {
    expect(periodProblem(period)).toBe(problem)
  })
})

describe('weekDays', () => {
  it.each([
    ['2026-W42', '2026-10-12', '2026-10-18'],
    ['2026-W01', '2025-12-29', '2026-01-04'],
    // 1 January 2027 belongs to the last week of 2026
    ['2026-W53', '2026-12-28', '2027-01-03'],
  ])('%s runs from %s to %s', (week, monday, sunday) => {
    const days = weekDays(week)!
    expect(days.monday.toISOString().slice(0, 10)).toBe(monday)
    expect(days.sunday.toISOString().slice(0, 10)).toBe(sunday)
  })

  it('gives nothing for a label it does not know', () => {
    expect(weekDays('2026-42')).toBeNull()
  })
})
