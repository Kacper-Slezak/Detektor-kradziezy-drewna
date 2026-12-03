// Reports of the district manager (api.md, section 5): a summary of a period, alarms per week,
// a table per sensor and the CSV for Excel. The admin sees the same page in the panel.

import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Download, MapPin } from 'lucide-react'
import { cn } from 'cn'

import { ApiError } from '@/api/client'
import { getReportCsv, getReportSummary } from '@/api/reports'
import type { ReportPeriod, ReportSummary, ReportWeek } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { MAX_PERIOD_DAYS, periodProblem, PRESETS, presetPeriod, weekDays, type Preset } from '@/lib/report-period'

// the colors of the chart: theft red like an alarm pin, the other alarms neutral
const THEFT = 'bg-red-600'
const OTHER = 'bg-muted-foreground/45'

// with many weeks only every few gets a date under it
const MAX_WEEK_LABELS = 12

interface ReportsPageProps {
  // the admin panel shows the page title itself; on the map the header already names the view
  title?: boolean
  // the district manager can jump to a sensor on the map; the admin has no map
  onOpenSensor?: (sensorId: string) => void
}

export function ReportsPage({ title = false, onOpenSensor }: ReportsPageProps) {
  const { t, i18n } = useTranslation()
  const ids = { from: useId(), to: useId() }
  const [preset, setPreset] = useState<Preset | null>('30d')
  const [period, setPeriod] = useState<ReportPeriod>(() => presetPeriod('30d'))
  // the last summary stays on screen, dimmed, while the next period loads
  const [summary, setSummary] = useState<ReportSummary | null>(null)
  // which period the last answer was for, and its error
  const [answered, setAnswered] = useState<{ key: string; error: string | null } | null>(null)
  const [downloading, setDownloading] = useState(false)
  const [downloadError, setDownloadError] = useState<string | null>(null)

  const problem = periodProblem(period)
  const key = `${period.from}/${period.to}`
  const loading = answered?.key !== key
  const error = answered?.key === key ? answered.error : null

  useEffect(() => {
    // a half-typed period is not sent; the message under the dates says what is wrong
    if (periodProblem(period)) return
    let cancelled = false
    const asked = `${period.from}/${period.to}`
    getReportSummary(period)
      .then((loaded) => {
        if (cancelled) return
        setSummary(loaded)
        setAnswered({ key: asked, error: null })
      })
      .catch((err) => {
        if (!cancelled) setAnswered({ key: asked, error: err instanceof ApiError ? err.message : t('errors.network') })
      })
    return () => {
      cancelled = true
    }
  }, [period, t])

  function choosePreset(next: Preset) {
    setPreset(next)
    setPeriod(presetPeriod(next))
  }

  function changeDate(field: keyof ReportPeriod, value: string) {
    setPreset(null)
    setPeriod((current) => ({ ...current, [field]: value }))
  }

  async function download() {
    setDownloading(true)
    setDownloadError(null)
    try {
      const { blob, filename } = await getReportCsv(period)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      link.click()
      URL.revokeObjectURL(url)
    } catch (err) {
      setDownloadError(err instanceof ApiError ? err.message : t('errors.network'))
    } finally {
      setDownloading(false)
    }
  }

  const number = (value: number) => value.toLocaleString(i18n.language)

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto flex max-w-4xl flex-col gap-4 p-3">
        {title && <h1 className="text-2xl font-semibold">{t('reports.title')}</h1>}

        {/* the period, one row of controls above everything it filters */}
        <section aria-label={t('reports.period')} className="flex flex-col gap-3 rounded-xl bg-card p-3 ring-1 ring-foreground/10">
          <div role="group" aria-label={t('reports.presets')} className="flex flex-wrap gap-1">
            {PRESETS.map((p) => (
              <Button
                key={p}
                variant={preset === p ? 'secondary' : 'ghost'}
                aria-pressed={preset === p}
                className="h-10"
                onClick={() => choosePreset(p)}
              >
                {t(`reports.preset.${p}`)}
              </Button>
            ))}
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <div className="flex flex-col gap-1">
              <Label htmlFor={ids.from}>{t('reports.from')}</Label>
              <Input
                id={ids.from}
                type="date"
                value={period.from}
                onChange={(e) => changeDate('from', e.target.value)}
                className="h-10 w-44"
              />
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor={ids.to}>{t('reports.to')}</Label>
              <Input
                id={ids.to}
                type="date"
                value={period.to}
                onChange={(e) => changeDate('to', e.target.value)}
                className="h-10 w-44"
              />
            </div>
            <Button variant="outline" className="h-10 sm:ml-auto" disabled={problem !== null || downloading} onClick={download}>
              <Download />
              {t(downloading ? 'reports.downloading' : 'reports.download')}
            </Button>
          </div>
          {problem && (
            <p role="alert" className="text-sm text-destructive">
              {t(`reports.problem.${problem}`, { days: MAX_PERIOD_DAYS })}
            </p>
          )}
          {downloadError && (
            <p role="alert" className="text-sm text-destructive">
              {downloadError}
            </p>
          )}
          <p className="text-xs text-muted-foreground">{t('reports.periodNote')}</p>
        </section>

        {error && !problem && (
          <p role="alert" className="rounded-xl bg-card p-3 text-destructive ring-1 ring-foreground/10">
            {error}
          </p>
        )}
        {loading && !summary && !problem && (
          <p role="status" className="text-muted-foreground">
            {t('app.loading')}
          </p>
        )}

        {/* after an error the old numbers would look like the answer, so they go */}
        {summary && !problem && !error && (
          // dimmed while a new period loads, so the old numbers are not taken for the new ones
          <div aria-busy={loading} className={cn('flex flex-col gap-4 transition-opacity', loading && 'opacity-60')}>
            <dl className="grid gap-3 sm:grid-cols-3">
              <Tile label={t('reports.alarms')} value={number(summary.alarms.total)}>
                {t('reports.alarmsDetail', {
                  theft: number(summary.alarms.theft),
                  falseAlarm: number(summary.alarms.false_alarm),
                  unanswered: number(summary.alarms.unanswered),
                })}
              </Tile>
              <Tile label={t('reports.releases')} value={number(summary.releases)}>
                {t('reports.releasesDetail')}
              </Tile>
              <Tile label={t('reports.sensors')} value={number(summary.sensors.total)}>
                {t('reports.sensorsDetail', {
                  silent: number(summary.sensors.silent),
                  lowBattery: number(summary.sensors.low_battery),
                })}
              </Tile>
            </dl>

            <WeekChart weeks={summary.per_week} language={i18n.language} />

            <section aria-labelledby="report-sensors" className="rounded-xl bg-card ring-1 ring-foreground/10">
              <h2 id="report-sensors" className="border-b p-3 font-semibold">
                {t('reports.perSensor')}
              </h2>
              {summary.per_sensor.length === 0 ? (
                <p className="p-3 text-muted-foreground">{t('reports.noSensors')}</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="text-left text-muted-foreground">
                      <tr className="border-b">
                        <th className="p-3 font-medium">{t('reports.table.sensor')}</th>
                        <th className="p-3 text-right font-medium">{t('reports.table.alarms')}</th>
                        <th className="p-3 text-right font-medium">{t('reports.table.theft')}</th>
                        <th className="p-3 text-right font-medium">{t('reports.table.falseAlarm')}</th>
                        <th className="p-3 text-right font-medium">{t('reports.table.releases')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {summary.per_sensor.map((row) => (
                        <tr key={row.sensor_id} className="border-b last:border-0">
                          <td className="p-3">
                            <div className="flex items-center gap-2">
                              <div className="flex min-w-0 flex-col">
                                <span className="truncate">{row.name ?? t('sensors.noName')}</span>
                                <span className="font-mono text-xs text-muted-foreground">{row.sensor_id}</span>
                              </div>
                              {onOpenSensor && (
                                <Button
                                  variant="ghost"
                                  size="icon"
                                  className="ml-auto size-10 shrink-0"
                                  aria-label={t('reports.showOnMap', { name: row.name ?? row.sensor_id })}
                                  title={t('reports.showOnMap', { name: row.name ?? row.sensor_id })}
                                  onClick={() => onOpenSensor(row.sensor_id)}
                                >
                                  <MapPin />
                                </Button>
                              )}
                            </div>
                          </td>
                          <td className="p-3 text-right font-medium tabular-nums">{number(row.alarms)}</td>
                          <td className={cn('p-3 text-right tabular-nums', row.theft > 0 && 'font-medium text-red-600')}>
                            {number(row.theft)}
                          </td>
                          <td className="p-3 text-right tabular-nums">{number(row.false_alarm)}</td>
                          <td className="p-3 text-right tabular-nums">{number(row.releases)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </div>
        )}
      </div>
    </div>
  )
}

function Tile({ label, value, children }: { label: string; value: string; children: string }) {
  return (
    <div className="flex flex-col gap-1 rounded-xl bg-card p-4 ring-1 ring-foreground/10">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-3xl font-semibold tabular-nums">{value}</dd>
      <dd className="text-xs text-muted-foreground">{children}</dd>
    </div>
  )
}

// Alarms per ISO week as stacked bars: theft at the bottom, the other alarms on top.
// Each week shows its numbers on hover or focus, and the same data is there as a table.
function WeekChart({ weeks, language }: { weeks: ReportWeek[]; language: string }) {
  const { t } = useTranslation()
  const max = Math.max(0, ...weeks.map((w) => w.alarms))
  const every = Math.max(1, Math.ceil(weeks.length / MAX_WEEK_LABELS))
  const short = (date: Date) => date.toLocaleDateString(language, { day: 'numeric', month: 'numeric', timeZone: 'UTC' })

  function describe(week: ReportWeek) {
    const days = weekDays(week.week)
    const range = days ? `${short(days.monday)}–${short(days.sunday)}` : week.week
    return { range, text: t('reports.week', { range, alarms: week.alarms, theft: week.theft }) }
  }

  return (
    <section aria-labelledby="report-weeks" className="flex flex-col gap-3 rounded-xl bg-card p-3 ring-1 ring-foreground/10">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="report-weeks" className="font-semibold">
          {t('reports.perWeek')}
        </h2>
        {max > 0 && (
          <ul aria-label={t('reports.legend')} className="flex gap-3 text-sm">
            <li className="flex items-center gap-1.5">
              <span aria-hidden className={cn('size-2.5 rounded-sm', THEFT)} />
              {t('reports.legendTheft')}
            </li>
            <li className="flex items-center gap-1.5">
              <span aria-hidden className={cn('size-2.5 rounded-sm', OTHER)} />
              {t('reports.legendOther')}
            </li>
          </ul>
        )}
      </div>

      {max === 0 ? (
        <p className="text-muted-foreground">{t('reports.noAlarms')}</p>
      ) : (
        <>
          {/* the bars are for the eye; screen readers get the table below */}
          <div aria-hidden className="flex flex-col gap-1">
            <span className="text-xs text-muted-foreground tabular-nums">{max}</span>
            <div className="flex h-40 items-end gap-0.5 border-b border-foreground/20">
              {weeks.map((week) => {
                const { text } = describe(week)
                return (
                  <div key={week.week} title={text} className="group relative flex h-full flex-1 flex-col justify-end">
                    {week.alarms > week.theft && (
                      <div
                        className={cn('rounded-t-[4px]', OTHER, 'group-hover:brightness-90')}
                        style={{ height: `${((week.alarms - week.theft) / max) * 100}%` }}
                      />
                    )}
                    {week.theft > 0 && (
                      <div
                        className={cn(
                          THEFT,
                          'group-hover:brightness-90',
                          // a thin gap between the two parts, the rounded end only on top
                          week.alarms > week.theft ? 'mt-0.5' : 'rounded-t-[4px]',
                        )}
                        style={{ height: `${(week.theft / max) * 100}%` }}
                      />
                    )}
                  </div>
                )
              })}
            </div>
            <div className="flex gap-0.5 text-[11px] text-muted-foreground">
              {weeks.map((week, i) => {
                const days = weekDays(week.week)
                return (
                  <span key={week.week} className="flex-1 truncate text-center tabular-nums">
                    {i % every === 0 && days ? short(days.monday) : ''}
                  </span>
                )
              })}
            </div>
          </div>

          <details className="text-sm">
            <summary className="cursor-pointer text-muted-foreground">{t('reports.asTable')}</summary>
            <table className="mt-2 w-full">
              <caption className="sr-only">{t('reports.perWeek')}</caption>
              <thead className="text-left text-muted-foreground">
                <tr>
                  <th className="py-1 font-medium">{t('reports.table.week')}</th>
                  <th className="py-1 text-right font-medium">{t('reports.table.alarms')}</th>
                  <th className="py-1 text-right font-medium">{t('reports.table.theft')}</th>
                </tr>
              </thead>
              <tbody>
                {weeks.map((week) => (
                  <tr key={week.week}>
                    <td className="py-1 tabular-nums">{describe(week).range}</td>
                    <td className="py-1 text-right tabular-nums">{week.alarms}</td>
                    <td className="py-1 text-right tabular-nums">{week.theft}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </>
      )}
    </section>
  )
}
