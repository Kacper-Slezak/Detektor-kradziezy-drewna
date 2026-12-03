import { useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { LocateFixed, MapPin } from 'lucide-react'
import { cn } from 'cn'

import { ApiError } from '@/api/client'
import { mountSensor } from '@/api/sensors'
import type { Sensor, SensorMount } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PickLocationMap } from '@/components/PickLocationMap'
import { getPosition, GPS_TIMEOUT_MS, GPS_TIMEOUT_OFFLINE_MS, PositionFailure } from '@/lib/geolocation'
import { isOffline } from '@/lib/offline'
import { SELECT_CLASS } from '@/lib/select'

// big enough to hit with a thumb in the forest
const BIG = 'h-12 text-base [&_svg]:size-5!'

// worse than this the pin may land on the wrong stack, so we warn (saving is still allowed)
const POOR_ACCURACY_M = 50

// the place to save: from GPS with its accuracy, or pointed on the map (accuracy null)
interface Place {
  lat: number
  lon: number
  accuracy: number | null
}

interface MountSensorFormProps {
  // sensors of the forester's range without a location yet (or the one being moved)
  sensors: Sensor[]
  onMounted: (sensor: Sensor) => void
  // moving one sensor that is already mounted: the new location overwrites the old one
  moving?: boolean
  // the map shows saved data: no server now, so the GPS gets more time and a note says
  // the change will wait on the phone
  offline?: boolean
  // no answer from the server when saving: the page keeps the change and sends it later
  onQueued?: (sensorId: string, mount: SensorMount) => void
  // where the map for pointing starts when there is no better place, e.g. the middle of the range
  near?: { lat: number; lon: number } | null
}

// The forester stands by the timber stack, picks the sensor, names it and takes the phone's location
export function MountSensorForm({
  sensors,
  onMounted,
  moving = false,
  offline = false,
  onQueued,
  near = null,
}: MountSensorFormProps) {
  const { t } = useTranslation()
  const ids = { sensor: useId(), name: useId(), hint: useId() }
  // with a single sensor to mount there is nothing to choose
  const [sensorId, setSensorId] = useState(sensors.length === 1 ? sensors[0].id : '')
  const [name, setName] = useState(sensors.length === 1 ? (sensors[0].name ?? '') : '')
  const [position, setPosition] = useState<Place | null>(null)
  const [locating, setLocating] = useState(false)
  // the small map for pointing at the place is open
  const [picking, setPicking] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // where the sensor stands now, so the forester sees what gets overwritten
  const current = moving ? sensors.find((s) => s.id === sensorId) : undefined
  // the map starts at the best place we know: the one chosen just now, where the sensor stands, its range
  const pickStart =
    position ?? (current?.lat != null && current.lon != null ? { lat: current.lat, lon: current.lon } : near)

  function pick(place: { lat: number; lon: number }) {
    setPosition({ ...place, accuracy: null })
    setPicking(false)
    setError(null)
  }

  function chooseSensor(id: string) {
    setSensorId(id)
    // the admin may have named it already
    setName(sensors.find((s) => s.id === id)?.name ?? '')
  }

  async function locate() {
    setLocating(true)
    setError(null)
    try {
      setPosition(await getPosition(offline || !navigator.onLine ? GPS_TIMEOUT_OFFLINE_MS : GPS_TIMEOUT_MS))
    } catch (err) {
      setError(t(`mount.errors.${err instanceof PositionFailure ? err.reason : 'unavailable'}`))
    } finally {
      setLocating(false)
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    if (!sensorId || !name.trim() || !position) return
    setSaving(true)
    setError(null)
    const mount: SensorMount = { name: name.trim(), lat: position.lat, lon: position.lon }
    let saved: Sensor
    try {
      saved = await mountSensor(sensorId, mount)
    } catch (err) {
      if (onQueued && isOffline(err)) {
        onQueued(sensorId, mount)
        return
      }
      setError(err instanceof ApiError ? err.message : t('errors.network'))
      setSaving(false)
      return
    }
    // outside the try: once the server has it, nothing may put it in the queue again
    onMounted(saved)
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <Label htmlFor={ids.sensor}>{t('mount.sensor')}</Label>
        <select
          id={ids.sensor}
          className={cn(SELECT_CLASS, 'h-12 font-mono text-base md:text-base')}
          value={sensorId}
          onChange={(e) => chooseSensor(e.target.value)}
          required
        >
          {sensors.length > 1 && <option value="">–</option>}
          {sensors.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name ? `${s.name} (${s.id})` : s.id}
            </option>
          ))}
        </select>
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor={ids.name}>{t('mount.name')}</Label>
        <Input
          id={ids.name}
          value={name}
          onChange={(e) => setName(e.target.value)}
          aria-describedby={ids.hint}
          maxLength={100}
          className="h-12 text-base md:text-base"
          required
        />
        <p id={ids.hint} className="text-xs text-muted-foreground">
          {t('mount.nameHint')}
        </p>
      </div>

      <div role="group" aria-label={t('mount.location')} className="flex flex-col gap-2">
        <p className="text-sm font-medium">{t('mount.location')}</p>
        {current?.lat != null && current.lon != null && (
          <p className="text-sm text-muted-foreground tabular-nums">
            {t('mount.current', { lat: current.lat.toFixed(5), lon: current.lon.toFixed(5) })}
          </p>
        )}
        {position && (
          <p className="tabular-nums">
            {position.lat.toFixed(5)}, {position.lon.toFixed(5)}
            {' · '}
            {position.accuracy === null
              ? t('mount.picked')
              : t('mount.accuracy', { meters: Math.round(position.accuracy) })}
          </p>
        )}
        {position?.accuracy != null && position.accuracy > POOR_ACCURACY_M && (
          <p className="rounded-lg bg-amber-500/10 p-2 text-sm font-medium text-amber-800 dark:text-amber-300">
            {t('mount.poorAccuracy')}
          </p>
        )}
        {picking ? (
          <PickLocationMap start={pickStart} onPick={pick} onCancel={() => setPicking(false)} />
        ) : (
          <>
            <Button type="button" variant="outline" className={BIG} disabled={locating || saving} onClick={locate}>
              <LocateFixed />
              {t(locating ? 'mount.locating' : position?.accuracy != null ? 'mount.relocate' : 'mount.locate')}
            </Button>
            {/* when GPS is weak, or to correct a place from the office */}
            <Button
              type="button"
              variant="outline"
              className={BIG}
              disabled={locating || saving}
              onClick={() => setPicking(true)}
            >
              <MapPin />
              {t('mount.pickOnMap')}
            </Button>
          </>
        )}
      </div>

      {offline && onQueued && (
        <p className="rounded-lg bg-amber-500/10 p-2 text-sm text-amber-800 dark:text-amber-300">{t('mount.offlineHint')}</p>
      )}

      {error && (
        <p role="alert" className="text-destructive">
          {error}
        </p>
      )}

      <Button type="submit" className={BIG} disabled={saving || locating || picking || !sensorId || !name.trim() || !position}>
        {t(saving ? 'mount.saving' : moving ? 'mount.saveMove' : 'mount.save')}
      </Button>
    </form>
  )
}
