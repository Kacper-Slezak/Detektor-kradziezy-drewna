import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Pencil, Plus, Search } from 'lucide-react'
import { cn } from 'cn'

import { ApiError } from '@/api/client'
import { listSensors } from '@/api/sensors'
import type { ManagedUser, Range, Sensor } from '@/api/types'
import { listRanges, listUsers } from '@/api/users'
import { EditSensorForm } from '@/components/EditSensorForm'
import { NewSensorForm } from '@/components/NewSensorForm'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { formatDateTime, LOW_BATTERY_PCT, STATUS_DOT, statusOf } from '@/lib/sensor-status'

// "Sensors" section of the admin panel (AdminLayout gives the frame)
export function SensorsPage() {
  const { t, i18n } = useTranslation()
  const [sensors, setSensors] = useState<Sensor[] | null>(null)
  const [ranges, setRanges] = useState<Range[]>([])
  const [users, setUsers] = useState<ManagedUser[]>([])
  const [loadError, setLoadError] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<Sensor | null>(null)
  // short confirmation above the tiles after adding or editing a sensor
  const [notice, setNotice] = useState<{
    kind: 'added' | 'saved' | 'deleted' | 'switchedOff' | 'archived'
    id: string
  } | null>(null)
  // archived sensors are a separate, read-only list, loaded on the first visit
  const [view, setView] = useState<'current' | 'archive'>('current')
  const [archived, setArchived] = useState<Sensor[] | null>(null)
  // own error, so a failed archive load does not hide the main table
  const [archiveError, setArchiveError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    // users: to show which forester looks after each range
    Promise.all([listSensors(), listRanges(), listUsers()])
      .then(([loadedSensors, loadedRanges, loadedUsers]) => {
        if (cancelled) return
        setSensors(loadedSensors)
        setRanges(loadedRanges)
        setUsers(loadedUsers)
      })
      .catch((err) => {
        if (!cancelled) setLoadError(err instanceof ApiError ? err.message : t('errors.network'))
      })
    return () => {
      cancelled = true
    }
  }, [t])

  useEffect(() => {
    if (view !== 'archive' || archived !== null) return
    let cancelled = false
    listSensors({ archived: true })
      .then((loaded) => {
        if (!cancelled) setArchived(loaded)
      })
      .catch((err) => {
        if (!cancelled) setArchiveError(err instanceof ApiError ? err.message : t('errors.network'))
      })
    return () => {
      cancelled = true
    }
  }, [view, archived, t])

  function handleCreated(sensor: Sensor) {
    setSensors((current) => [...(current ?? []), sensor])
    setNotice({ kind: 'added', id: sensor.id })
    setFormOpen(false)
  }

  function handleSaved(sensor: Sensor) {
    setSensors((current) => (current ?? []).map((s) => (s.id === sensor.id ? sensor : s)))
    setNotice({ kind: 'saved', id: sensor.id })
    setEditing(null)
  }

  function handleSwitchedOff(sensor: Sensor) {
    setSensors((current) => (current ?? []).map((s) => (s.id === sensor.id ? sensor : s)))
    setNotice({ kind: 'switchedOff', id: sensor.id })
    setEditing(null)
  }

  function handleArchived(sensor: Sensor) {
    setSensors((current) => (current ?? []).filter((s) => s.id !== sensor.id))
    // not loaded yet: it will come with the first visit to the archive
    setArchived((current) => current && [...current, sensor])
    setNotice({ kind: 'archived', id: sensor.id })
    setEditing(null)
  }

  function handleDeleted(id: string) {
    setSensors((current) => (current ?? []).filter((s) => s.id !== id))
    setNotice({ kind: 'deleted', id })
    setEditing(null)
  }

  const rangeName = (id: number | null) => ranges.find((r) => r.id === id)?.name
  // a sensor belongs to a range, so its foresters are the active foresters of that range
  const foresters = (rangeId: number | null) =>
    users
      .filter((u) => u.role === 'forester' && u.active && u.range_id === rangeId)
      .map((u) => u.full_name)
      .join(', ')
  // in the forms: "Leśnictwo Dąbrowa · Błażej Kowalski", so the admin sees who gets the sensor
  const rangeChoices = ranges.map((r) => ({
    ...r,
    name: `${r.name} · ${foresters(r.id) || t('sensors.noForester')}`,
  }))

  const query = search.trim().toLowerCase()
  const rows = view === 'current' ? sensors : archived
  const rowsError = view === 'current' ? loadError : archiveError
  const shown = (rows ?? []).filter(
    (s) => !query || s.id.toLowerCase().includes(query) || s.name?.toLowerCase().includes(query),
  )

  const stats = sensors && [
    { label: t('sensors.stats.all'), value: sensors.length },
    { label: t('sensors.stats.alarm'), value: sensors.filter((s) => s.state === 'alarm').length },
    { label: t('sensors.stats.silent'), value: sensors.filter((s) => s.state === 'silent').length },
    { label: t('sensors.stats.unmounted'), value: sensors.filter((s) => statusOf(s) === 'unmounted').length },
  ]

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-2xl font-semibold">{t('sensors.title')}</h1>
        <Button onClick={() => setFormOpen(true)}>
          <Plus />
          {t('sensors.add')}
        </Button>
      </div>

      {notice && (
        <div role="status" className="flex items-center justify-between gap-2 rounded-xl bg-card p-4 text-sm ring-1 ring-foreground/10">
          <p>{t(`sensors.${notice.kind}`, { id: notice.id })}</p>
          <Button variant="ghost" size="sm" onClick={() => setNotice(null)}>
            {t('sensors.addedDone')}
          </Button>
        </div>
      )}

      <div role="group" aria-label={t('sensors.views.label')} className="flex gap-2">
        {(['current', 'archive'] as const).map((v) => (
          <Button
            key={v}
            variant={view === v ? 'secondary' : 'ghost'}
            size="sm"
            aria-pressed={view === v}
            onClick={() => {
              // switching views retries a failed archive load
              setArchiveError(null)
              setView(v)
            }}
          >
            {t(`sensors.views.${v}`)}
          </Button>
        ))}
      </div>

      {view === 'current' && stats && (
        <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {stats.map(({ label, value }) => (
            <div key={label} className="flex flex-col-reverse gap-1 rounded-xl bg-card p-4 ring-1 ring-foreground/10">
              <dt className="text-xs text-muted-foreground">{label}</dt>
              <dd className="text-3xl font-semibold tabular-nums">{value}</dd>
            </div>
          ))}
        </dl>
      )}

      <Card className="gap-0 py-0">
        <div className="flex items-center gap-2 border-b p-3">
          <Search className="size-4 shrink-0 text-muted-foreground" />
          <Input
            type="search"
            aria-label={t('sensors.search')}
            placeholder={t('sensors.search')}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="border-0 bg-transparent shadow-none focus-visible:ring-0 dark:bg-transparent"
          />
        </div>

        {rowsError ? (
          <p role="alert" className="p-4 text-sm text-destructive">
            {rowsError}
          </p>
        ) : rows === null ? (
          <p role="status" className="p-4 text-muted-foreground">
            {t('app.loading')}
          </p>
        ) : (
          // wide table scrolls sideways on phones
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/50 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-3 py-2 font-medium">{t('sensors.table.name')}</th>
                  <th className="px-3 py-2 font-medium">{t('sensors.table.id')}</th>
                  <th className="px-3 py-2 font-medium">{t('sensors.table.range')}</th>
                  <th className="px-3 py-2 font-medium">{t('sensors.table.forester')}</th>
                  <th className="px-3 py-2 font-medium">{t('sensors.table.state')}</th>
                  <th className="px-3 py-2 text-right font-medium">{t('sensors.table.battery')}</th>
                  <th className="px-3 py-2 font-medium">{t('sensors.table.lastSeen')}</th>
                  <th className="px-3 py-2">
                    <span className="sr-only">{t('sensors.table.actions')}</span>
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {shown.map((sensor) => {
                  const status = statusOf(sensor)
                  const lowBattery = sensor.battery_pct !== null && sensor.battery_pct < LOW_BATTERY_PCT
                  return (
                    <tr key={sensor.id} className="hover:bg-muted/40">
                      <td className="px-3 py-2 font-medium whitespace-nowrap">
                        {sensor.name ?? <span className="font-normal text-muted-foreground">{t('sensors.noName')}</span>}
                      </td>
                      <td className="px-3 py-2 font-mono whitespace-nowrap">{sensor.id}</td>
                      <td className="px-3 py-2 whitespace-nowrap">{rangeName(sensor.range_id) ?? '—'}</td>
                      <td className="px-3 py-2 whitespace-nowrap">
                        {foresters(sensor.range_id) || <span className="text-muted-foreground">—</span>}
                      </td>
                      <td className="px-3 py-2 whitespace-nowrap">
                        <span className="inline-flex items-center gap-1.5">
                          <span aria-hidden className={cn('size-2 rounded-full', STATUS_DOT[status])} />
                          {t(`sensors.status.${status}`)}
                        </span>
                        {sensor.archived_at && (
                          <p className="text-xs text-muted-foreground">
                            {formatDateTime(sensor.archived_at, i18n.language)}
                            {sensor.archive_reason && ` · ${sensor.archive_reason}`}
                          </p>
                        )}
                      </td>
                      <td
                        className={cn(
                          'px-3 py-2 text-right whitespace-nowrap tabular-nums',
                          lowBattery && 'font-medium text-destructive',
                        )}
                      >
                        {sensor.battery_pct === null ? '—' : `${sensor.battery_pct}%`}
                      </td>
                      <td className="px-3 py-2 whitespace-nowrap">
                        {sensor.last_seen ? formatDateTime(sensor.last_seen, i18n.language) : '—'}
                      </td>
                      <td className="px-1 py-1 text-right">
                        {/* archived: read-only, there is nothing to edit */}
                        {!sensor.archived_at && (
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            aria-label={t('sensors.edit.open', { id: sensor.id })}
                            onClick={() => setEditing(sensor)}
                          >
                            <Pencil />
                          </Button>
                        )}
                      </td>
                    </tr>
                  )
                })}
                {shown.length === 0 && (
                  <tr>
                    <td colSpan={8} className="px-3 py-6 text-center text-muted-foreground">
                      {t('sensors.noResults')}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Sheet open={formOpen} onOpenChange={setFormOpen}>
        <SheetContent closeLabel={t('sensors.form.close')}>
          <SheetHeader>
            <SheetTitle>{t('sensors.form.title')}</SheetTitle>
            <SheetDescription>{t('sensors.form.description')}</SheetDescription>
          </SheetHeader>
          <NewSensorForm ranges={rangeChoices} onCreated={handleCreated} />
        </SheetContent>
      </Sheet>

      <Sheet open={editing !== null} onOpenChange={(open) => !open && setEditing(null)}>
        <SheetContent closeLabel={t('sensors.form.close')}>
          <SheetHeader>
            <SheetTitle>{t('sensors.edit.title')}</SheetTitle>
            <SheetDescription>{t('sensors.edit.description')}</SheetDescription>
          </SheetHeader>
          {/* key: a fresh form for every sensor */}
          {editing && (
            <EditSensorForm
              key={editing.id}
              sensor={editing}
              ranges={rangeChoices}
              onSaved={handleSaved}
              onDeleted={handleDeleted}
              onSwitchedOff={handleSwitchedOff}
              onArchived={handleArchived}
            />
          )}
        </SheetContent>
      </Sheet>
    </div>
  )
}
