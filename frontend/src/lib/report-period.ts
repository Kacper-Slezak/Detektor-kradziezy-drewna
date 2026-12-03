// The period of a report: quick choices, the checks the backend makes (api.md, section 5)
// and the labels of the weeks on the chart.

import type { ReportPeriod } from '@/api/types'

export const PRESETS = ['7d', '30d', 'month', 'quarter', 'year'] as const
export type Preset = (typeof PRESETS)[number]

// the backend refuses longer periods with 422
export const MAX_PERIOD_DAYS = 366

const DAY_MS = 24 * 60 * 60 * 1000

// RRRR-MM-DD of the day on the phone's calendar (not UTC: "today" is the forester's today)
export function dayString(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

// always up to today, both days included
export function presetPeriod(preset: Preset, today = new Date()): ReportPeriod {
  const y = today.getFullYear()
  const m = today.getMonth()
  const back = (days: number) => new Date(y, m, today.getDate() - days + 1)
  const start = {
    '7d': back(7),
    '30d': back(30),
    month: new Date(y, m, 1),
    quarter: new Date(y, m - (m % 3), 1),
    year: new Date(y, 0, 1),
  }[preset]
  return { from: dayString(start), to: dayString(today) }
}

const asDay = (text: string) => (/^\d{4}-\d{2}-\d{2}$/.test(text) ? Date.parse(`${text}T00:00:00Z`) : Number.NaN)

// what is wrong with a typed period, before asking the backend
export type PeriodProblem = 'missing' | 'order' | 'tooLong'

export function periodProblem({ from, to }: ReportPeriod): PeriodProblem | null {
  const start = asDay(from)
  const end = asDay(to)
  if (Number.isNaN(start) || Number.isNaN(end)) return 'missing'
  if (end < start) return 'order'
  if ((end - start) / DAY_MS + 1 > MAX_PERIOD_DAYS) return 'tooLong'
  return null
}

// "2026-W42" -> the Monday and the Sunday of that ISO week (UTC dates)
export function weekDays(week: string): { monday: Date; sunday: Date } | null {
  const match = /^(\d{4})-W(\d{2})$/.exec(week)
  if (!match) return null
  const year = Number(match[1])
  // 4 January is always in week 1
  const jan4 = new Date(Date.UTC(year, 0, 4))
  const mondayOfWeek1 = Date.UTC(year, 0, 4 - ((jan4.getUTCDay() + 6) % 7))
  const monday = new Date(mondayOfWeek1 + (Number(match[2]) - 1) * 7 * DAY_MS)
  return { monday, sunday: new Date(monday.getTime() + 6 * DAY_MS) }
}
