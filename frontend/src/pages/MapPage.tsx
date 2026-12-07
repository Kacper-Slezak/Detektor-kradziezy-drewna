import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Bell, ChartColumn, KeyRound, LocateFixed, LogOut, Map as MapIcon, Menu, Truck } from 'lucide-react'
import { cn } from 'cn'

import { ApiError } from '@/api/client'
import { listSensors } from '@/api/sensors'
import type { Release, Sensor, SensorMount, User } from '@/api/types'
import { EndReleaseConfirm } from '@/components/EndReleaseConfirm'
import { InstallButton } from '@/components/InstallButton'
import { LanguageSwitcher } from '@/components/LanguageSwitcher'
import { MountSensorForm } from '@/components/MountSensorForm'
import { PushButton } from '@/components/PushButton'
import { ReleaseForm } from '@/components/ReleaseForm'
import { SensorMap } from '@/components/SensorMap'
import { ThemeSwitcher } from '@/components/ThemeSwitcher'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { REFRESH_MS } from '@/lib/refresh'
import { isOffline, savedSensors, saveSensors } from '@/lib/offline'
import { dropMount, queuedMounts, queueMount, retryMount, sendQueued, withQueued } from '@/lib/outbox'
import { goTo, parseRoute, type Route } from '@/lib/route'
import { formatDateTime, STATUS_DOT, statusOf, type Status } from '@/lib/sensor-status'
import { AlarmsPage } from '@/pages/AlarmsPage'
import { ReleasesPage } from '@/pages/ReleasesPage'
import { ReportsPage } from '@/pages/ReportsPage'

type View = Route['view']

const TITLE = { map: 'map.title', alarms: 'alarms.title', releases: 'releases.title', reports: 'reports.title' } as const

// big enough to hit with a thumb (about 44 px)
const VIEW_BUTTON = 'h-11 gap-2 px-3 text-base [&_svg]:size-5!'

// order of the legend: what needs attention first
const LEGEND: Status[] = ['alarm', 'silent', 'muted', 'ok', 'inactive']

// how often the phone tries to send what was saved without the internet
const OUTBOX_RETRY_MS = 20_000

interface MapPageProps {
  user: User
  passwordChanged: boolean
  onChangePassword: () => void
  onLogout: () => void
}

// Home screen of a forester and a district manager: full-screen map of sensors, or the alarm list
export function MapPage({ user, passwordChanged, onChangePassword, onLogout }: MapPageProps) {
  const { t, i18n } = useTranslation()
  const [sensors, setSensors] = useState<Sensor[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  // no internet: when the sensors on the map came from the server last (ISO), else null
  const [dataFrom, setDataFrom] = useState<string | null>(null)
  const [menuOpen, setMenuOpen] = useState(false)
  // the view comes from the address, so a push can open a given alarm
  const [route, setRoute] = useState<Route>(() => parseRoute())
  // api.md section 5: reports are for the district manager (a forester would get 403)
  const canReport = user.role === 'district_manager'
  // what is shown: a forester at /reports sees the map
  const shownRoute: Route = route.view === 'reports' && !canReport ? { view: 'map' } : route
  const view = shownRoute.view
  // bumping it loads the sensors again, e.g. after answering an alarm
  const [sensorsKey, setSensorsKey] = useState(0)
  const [mountOpen, setMountOpen] = useState(false)
  // the mounted sensor the forester is moving to another stack (same panel as mounting)
  const [moving, setMoving] = useState<Sensor | null>(null)
  // the sensor being muted for timber pickup, and the one whose muting is being ended
  const [releasing, setReleasing] = useState<Sensor | null>(null)
  const [endingRelease, setEndingRelease] = useState<Sensor | null>(null)
  // what the forester has just done (mounted, moved, muted...), for the message over the map
  const [notice, setNotice] = useState<string | null>(null)
  // mounts and moves saved on the phone without the internet, waiting to be sent
  const [queued, setQueued] = useState(() => queuedMounts(user.login))
  // the menu asks before logging out when something would be lost
  const [confirmLogout, setConfirmLogout] = useState(false)
  // one sending at a time: the timer, the "online" event and "Try again" may meet
  const sending = useRef(false)

  useEffect(() => {
    // the phone's back button
    const onPopState = () => setRoute(parseRoute())
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [])

  // a row of the report opens the map on that sensor, like a push about it
  function openSensor(sensorId: string) {
    const next: Route = { view: 'map', sensorId }
    goTo(next)
    setRoute(next)
  }

  function setView(next: View) {
    const nextRoute: Route = next === 'alarms' ? { view: 'alarms', alarmId: null } : { view: next }
    goTo(nextRoute)
    setRoute(nextRoute)
  }

  useEffect(() => {
    let cancelled = false
    function load() {
      listSensors()
        .then((loaded) => {
          if (cancelled) return
          setSensors(loaded)
          setError(null)
          setDataFrom(null)
          // for the next time there is no internet
          saveSensors(user.login, loaded)
        })
        .catch((err) => {
          if (cancelled) return
          // no internet: the last list from the phone, saved at every load, so it is the newest
          const saved = isOffline(err) ? savedSensors(user.login) : null
          if (saved) {
            setSensors((current) => current ?? saved.sensors)
            setDataFrom(saved.at)
            setError(null)
            return
          }
          // a failed refresh keeps the last pins on the map
          setError(err instanceof ApiError ? err.message : t('errors.network'))
        })
    }
    load()
    const timer = setInterval(load, REFRESH_MS)
    return () => {
      cancelled = true
      clearInterval(timer)
    }
  }, [sensorsKey, t, user.login])

  const sendQueue = useCallback(async () => {
    if (sending.current || !queuedMounts(user.login).some((e) => !e.rejected)) return
    sending.current = true
    try {
      const sent = await sendQueued(user.login)
      setQueued(queuedMounts(user.login))
      if (sent.length > 0) {
        setNotice(t('outbox.sent', { count: sent.length }))
        setSensorsKey((k) => k + 1)
      }
    } finally {
      sending.current = false
    }
  }, [t, user.login])

  // at the start, when the phone gets the network back, and every now and then (the phone may
  // have the network while the server is still out of reach)
  useEffect(() => {
    void sendQueue()
    const onOnline = () => void sendQueue()
    window.addEventListener('online', onOnline)
    const timer = setInterval(onOnline, OUTBOX_RETRY_MS)
    return () => {
      window.removeEventListener('online', onOnline)
      clearInterval(timer)
    }
  }, [sendQueue])

  // what the forester sees: the server's list with the waiting changes already in place
  const shown = useMemo(() => (sensors === null ? null : withQueued(sensors, queued)), [sensors, queued])
  const pendingIds = useMemo(() => new Set(queued.filter((e) => !e.rejected).map((e) => e.sensorId)), [queued])
  const waiting = queued.filter((e) => !e.rejected).length
  const rejected = queued.filter((e) => e.rejected)

  const mounted = (shown ?? []).filter((s) => s.lat !== null)
  // the sensor from the address (/sensors/<id>, a push about it); not on the map when it was
  // taken down in the meantime or belongs to another range
  const focusId = route.view === 'map' ? (route.sensorId ?? null) : null
  const focusMissing = focusId !== null && sensors !== null && !mounted.some((s) => s.id === focusId)
  const unmountedSensors = (shown ?? []).filter((s) => s.lat === null)
  // the middle of the sensors on the map (the forester's range): where the map for pointing at a
  // place starts when the sensor has none yet
  const near = mounted.length
    ? {
        lat: mounted.reduce((sum, s) => sum + s.lat!, 0) / mounted.length,
        lon: mounted.reduce((sum, s) => sum + s.lon!, 0) / mounted.length,
      }
    : null
  // api.md: only a forester mounts (the district manager would get 403)
  const canMount = user.role === 'forester' && unmountedSensors.length > 0

  // after any change the pins load again at once, not after REFRESH_MS
  const reloadSensors = () => setSensorsKey((k) => k + 1)

  function handleMounted(sensor: Sensor) {
    setNotice(t(moving ? 'mount.moved' : 'mount.saved', { name: sensor.name ?? sensor.id }))
    closeMount()
    reloadSensors()
  }

  // no server when saving: the change waits on the phone, the pin moves already
  function handleQueued(sensorId: string, mount: SensorMount) {
    queueMount(user.login, sensorId, mount)
    setQueued(queuedMounts(user.login))
    setNotice(t('outbox.queued', { name: mount.name }))
    closeMount()
  }

  function retryQueued(sensorId: string) {
    retryMount(user.login, sensorId)
    setQueued(queuedMounts(user.login))
    void sendQueue()
  }

  function dropQueued(sensorId: string) {
    dropMount(user.login, sensorId)
    setQueued(queuedMounts(user.login))
  }

  function startMove(sensor: Sensor) {
    setNotice(null)
    setMoving(sensor)
  }

  function startRelease(sensor: Sensor) {
    setNotice(null)
    setReleasing(sensor)
  }

  function handleReleased(release: Release) {
    const name = releasing?.name ?? release.sensor_name ?? release.sensor_id
    setNotice(t('release.saved', { name, time: formatDateTime(release.ends_at, i18n.language) }))
    setReleasing(null)
    reloadSensors()
  }

  function startEndRelease(sensor: Sensor) {
    setNotice(null)
    setEndingRelease(sensor)
  }

  function handleReleaseEnded() {
    if (endingRelease) setNotice(t('release.ended', { name: endingRelease.name ?? endingRelease.id }))
    setEndingRelease(null)
    reloadSensors()
  }

  function closeMount() {
    setMountOpen(false)
    setMoving(null)
  }
  const counts = LEGEND.map((status) => ({
    status,
    count: mounted.filter((s) => statusOf(s) === status).length,
  })).filter(({ count }) => count > 0)
  // sensors with an alarm that waits for the forester; refreshed together with the map
  const openAlarms = (shown ?? []).filter((s) => s.open_alarm_id !== null).length
  // a sensor is muted only while a release lasts, so this is the number of ongoing releases
  const ongoingReleases = (shown ?? []).filter((s) => s.muted_until !== null).length
  // three labels do not fit a narrow phone: there only the open view keeps its label,
  // the others show the icon (the screen reader still reads the whole name)
  const label = (of: View) => cn(view !== of && 'max-sm:sr-only')

  return (
    <div className="flex h-svh flex-col">
      <header className="flex h-14 shrink-0 items-center gap-2 border-b bg-background px-3">
        <img src="/logo.svg" alt="" className="size-7 rounded" />
        {/* on phones the view buttons already say where we are */}
        <h1 className="truncate font-semibold max-sm:sr-only">{t(TITLE[view])}</h1>
        <nav aria-label={t('map.views')} className="flex flex-1 items-center gap-1 sm:justify-center">
          <Button
            variant={view === 'map' ? 'secondary' : 'ghost'}
            aria-current={view === 'map' ? 'page' : undefined}
            className={VIEW_BUTTON}
            onClick={() => setView('map')}
          >
            <MapIcon />
            <span className={label('map')}>{t('map.viewMap')}</span>
          </Button>
          <Button
            variant={view === 'alarms' ? 'secondary' : 'ghost'}
            aria-current={view === 'alarms' ? 'page' : undefined}
            aria-label={openAlarms > 0 ? t('map.viewAlarmsOpen', { count: openAlarms }) : t('map.viewAlarms')}
            className={VIEW_BUTTON}
            onClick={() => setView('alarms')}
          >
            <Bell />
            <span className={label('alarms')}>{t('map.viewAlarms')}</span>
            {openAlarms > 0 && (
              <span className="min-w-6 rounded-full bg-red-600 px-1.5 text-sm leading-6 text-white tabular-nums">
                {openAlarms}
              </span>
            )}
          </Button>
          <Button
            variant={view === 'releases' ? 'secondary' : 'ghost'}
            aria-current={view === 'releases' ? 'page' : undefined}
            aria-label={
              ongoingReleases > 0 ? t('map.viewReleasesOngoing', { count: ongoingReleases }) : t('map.viewReleases')
            }
            className={VIEW_BUTTON}
            onClick={() => setView('releases')}
          >
            <Truck />
            <span className={label('releases')}>{t('map.viewReleases')}</span>
            {ongoingReleases > 0 && (
              // blue like a muted pin, so it is not taken for an alarm
              <span className="min-w-6 rounded-full bg-sky-600 px-1.5 text-sm leading-6 text-white tabular-nums">
                {ongoingReleases}
              </span>
            )}
          </Button>
          {canReport && (
            <Button
              variant={view === 'reports' ? 'secondary' : 'ghost'}
              aria-current={view === 'reports' ? 'page' : undefined}
              aria-label={t('map.viewReports')}
              className={VIEW_BUTTON}
              onClick={() => setView('reports')}
            >
              <ChartColumn />
              <span className={label('reports')}>{t('map.viewReports')}</span>
            </Button>
          )}
        </nav>
        <span className="hidden truncate text-sm text-muted-foreground lg:inline">
          {user.full_name}
          {user.range && ` · ${user.range.name}`}
        </span>
        <Button variant="ghost" size="icon" aria-label={t('map.menu')} className="size-11 [&_svg]:size-6!" onClick={() => setMenuOpen(true)}>
          <Menu />
        </Button>
      </header>

      <main className="relative min-h-0 flex-1">
        {view === 'reports' ? (
          <ReportsPage onOpenSensor={openSensor} />
        ) : view === 'releases' ? (
          <ReleasesPage
            // a new release from the address starts the page again
            key={shownRoute.releaseId ?? 'list'}
            focusId={shownRoute.releaseId ?? null}
            sensors={shown ?? []}
            canEnd={user.role === 'forester'}
            onEnded={reloadSensors}
          />
        ) : view === 'alarms' ? (
          <AlarmsPage
            // a new alarm from the address starts the list again
            key={shownRoute.alarmId ?? 'list'}
            focusId={shownRoute.alarmId}
            canRespond={user.role === 'forester'}
            onAnswered={() => setSensorsKey((k) => k + 1)}
          />
        ) : sensors === null && !error ? (
          <p role="status" className="flex h-full items-center justify-center text-muted-foreground">
            {t('app.loading')}
          </p>
        ) : (
          <SensorMap
            sensors={shown ?? []}
            focusId={focusId}
            pendingIds={pendingIds}
            // api.md: a forester moves and mutes sensors of their range (the district manager would get 403)
            onMove={user.role === 'forester' ? startMove : undefined}
            onRelease={user.role === 'forester' ? startRelease : undefined}
            onEndRelease={user.role === 'forester' ? startEndRelease : undefined}
          />
        )}

        {/* messages float over the map; the map stays usable under them */}
        {view === 'map' && (
          <div className="pointer-events-none absolute inset-x-0 top-0 z-10 flex flex-col items-center gap-2 p-3">
            {passwordChanged && (
              <p role="status" className="rounded-lg bg-card px-3 py-2 text-sm shadow ring-1 ring-foreground/10">
                {t('home.passwordChanged')}
              </p>
            )}
            {focusMissing && (
              <p role="status" className="rounded-lg bg-card px-3 py-2 text-sm shadow ring-1 ring-foreground/10">
                {t('map.sensorNotFound', { id: focusId })}
              </p>
            )}
            {notice && (
              <p role="status" className="rounded-lg bg-card px-3 py-2 text-sm shadow ring-1 ring-foreground/10">
                {notice}
              </p>
            )}
            {dataFrom && (
              <p
                role="status"
                className="rounded-lg bg-amber-100 px-3 py-2 text-sm font-medium text-amber-900 shadow ring-1 ring-amber-600/30 dark:bg-amber-950 dark:text-amber-200"
              >
                {t('map.offline', { time: formatDateTime(dataFrom, i18n.language) })}
              </p>
            )}
            {waiting > 0 && (
              <p
                role="status"
                className="rounded-lg bg-amber-100 px-3 py-2 text-sm font-medium text-amber-900 shadow ring-1 ring-amber-600/30 dark:bg-amber-950 dark:text-amber-200"
              >
                {t('outbox.waiting', { count: waiting })}
              </p>
            )}
            {rejected.map((entry) => (
              <div
                key={entry.sensorId}
                role="alert"
                className="pointer-events-auto flex max-w-md flex-col gap-2 rounded-lg bg-card px-3 py-2 text-sm shadow ring-1 ring-destructive/40"
              >
                <p className="text-destructive">
                  {t('outbox.rejected', { name: entry.mount.name, message: entry.rejected })}
                </p>
                <div className="flex gap-2">
                  <Button className="h-11 px-3 text-base" variant="outline" onClick={() => retryQueued(entry.sensorId)}>
                    {t('outbox.retry')}
                  </Button>
                  <Button className="h-11 px-3 text-base" variant="ghost" onClick={() => dropQueued(entry.sensorId)}>
                    {t('outbox.drop')}
                  </Button>
                </div>
              </div>
            ))}
            {error && (
              <p role="alert" className="rounded-lg bg-card px-3 py-2 text-sm text-destructive shadow ring-1 ring-foreground/10">
                {error}
              </p>
            )}
          </div>
        )}

        {view === 'map' && shown && (
          <section
            aria-label={t('map.legend')}
            className="absolute bottom-6 left-3 z-10 flex flex-col gap-1 rounded-lg bg-card/95 p-3 text-sm shadow ring-1 ring-foreground/10"
          >
            {counts.length === 0 && <p className="text-muted-foreground">{t('map.noSensors')}</p>}
            <ul className="flex flex-col gap-1">
              {counts.map(({ status, count }) => (
                <li key={status} className="flex items-center gap-2">
                  <span aria-hidden className={cn('size-2.5 rounded-full', STATUS_DOT[status])} />
                  <span className="flex-1">{t(`sensors.status.${status}`)}</span>
                  <span className="font-medium tabular-nums">{count}</span>
                </li>
              ))}
            </ul>
            {unmountedSensors.length > 0 && (
              <p className="border-t pt-1 text-xs text-muted-foreground">
                {t('map.unmounted', { count: unmountedSensors.length })}
              </p>
            )}
            {canMount && (
              <Button
                className="mt-1 h-11 text-base [&_svg]:size-5!"
                onClick={() => {
                  setNotice(null)
                  setMountOpen(true)
                }}
              >
                <LocateFixed />
                {t('mount.open')}
              </Button>
            )}
          </section>
        )}
      </main>

      <Sheet open={mountOpen || moving !== null} onOpenChange={(open) => !open && closeMount()}>
        <SheetContent closeLabel={t('mount.close')}>
          <SheetHeader>
            <SheetTitle>{t(moving ? 'mount.moveTitle' : 'mount.title')}</SheetTitle>
            <SheetDescription>{t(moving ? 'mount.moveDescription' : 'mount.description')}</SheetDescription>
          </SheetHeader>
          {/* the form starts empty each time the panel opens */}
          {moving ? (
            <MountSensorForm
              key={moving.id}
              sensors={[moving]}
              onMounted={handleMounted}
              near={near}
              moving
              offline={dataFrom !== null}
              onQueued={handleQueued}
            />
          ) : (
            mountOpen && (
              <MountSensorForm
                sensors={unmountedSensors}
                onMounted={handleMounted}
                near={near}
                offline={dataFrom !== null}
                onQueued={handleQueued}
              />
            )
          )}
        </SheetContent>
      </Sheet>

      <Sheet open={releasing !== null} onOpenChange={(open) => !open && setReleasing(null)}>
        <SheetContent closeLabel={t('mount.close')}>
          <SheetHeader>
            <SheetTitle>{t('release.title')}</SheetTitle>
            <SheetDescription>{t('release.description')}</SheetDescription>
          </SheetHeader>
          {releasing && <ReleaseForm key={releasing.id} sensor={releasing} onReleased={handleReleased} />}
        </SheetContent>
      </Sheet>

      <Sheet open={endingRelease !== null} onOpenChange={(open) => !open && setEndingRelease(null)}>
        <SheetContent closeLabel={t('mount.close')}>
          <SheetHeader>
            <SheetTitle>{t('release.endTitle')}</SheetTitle>
            <SheetDescription>{t('release.endDescription')}</SheetDescription>
          </SheetHeader>
          {endingRelease && (
            <EndReleaseConfirm
              key={endingRelease.id}
              sensor={endingRelease}
              onEnded={handleReleaseEnded}
              onCancel={() => setEndingRelease(null)}
            />
          )}
        </SheetContent>
      </Sheet>

      <Sheet
        open={menuOpen}
        onOpenChange={(open) => {
          setMenuOpen(open)
          setConfirmLogout(false)
        }}
      >
        <SheetContent closeLabel={t('admin.closeMenu')}>
          <SheetHeader>
            <SheetTitle>{user.full_name}</SheetTitle>
            <SheetDescription>
              {t(`role.${user.role}`)}
              {user.range && ` · ${user.range.name}`}
            </SheetDescription>
          </SheetHeader>
          <div className="flex flex-col gap-2">
            {/* api.md: pushes are only for foresters */}
            {user.role === 'forester' && <PushButton />}
            <Button
              variant="ghost"
              className="justify-start"
              onClick={() => {
                setMenuOpen(false)
                onChangePassword()
              }}
            >
              <KeyRound />
              {t('home.changePassword')}
            </Button>
            {confirmLogout ? (
              <div role="alert" className="flex flex-col gap-2 rounded-lg bg-destructive/10 p-2 text-sm">
                <p>{t('outbox.logoutWarning', { count: queued.length })}</p>
                <div className="flex gap-2">
                  <Button variant="destructive" className="h-11 px-3 text-base" onClick={onLogout}>
                    {t('outbox.logoutAnyway')}
                  </Button>
                  <Button variant="ghost" className="h-11 px-3 text-base" onClick={() => setConfirmLogout(false)}>
                    {t('outbox.cancel')}
                  </Button>
                </div>
              </div>
            ) : (
              <Button
                variant="ghost"
                className="justify-start"
                // what waits on the phone is lost at logout, so first a warning
                onClick={() => (queued.length > 0 ? setConfirmLogout(true) : onLogout())}
              >
                <LogOut />
                {t('home.logout')}
              </Button>
            )}
            <div className="flex flex-wrap items-center justify-between gap-1 border-t px-1 pt-2">
              <ThemeSwitcher />
              <LanguageSwitcher />
            </div>
            <InstallButton />
          </div>
        </SheetContent>
      </Sheet>
    </div>
  )
}
