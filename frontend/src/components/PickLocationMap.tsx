// Small map in the mount panel for when GPS is weak: the forester moves the map until the
// stack is under the cross in the middle and takes that place. Works with a finger, a mouse
// and the arrow keys (Leaflet moves a focused map with them). Without the internet the map stays
// grey, so the place can also be typed in, e.g. from another map app that works offline.

import 'leaflet/dist/leaflet.css'

import { useEffect, useId, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import type { Map as LeafletMap } from 'leaflet'
import { MapContainer, TileLayer } from 'react-leaflet'
import { Crosshair } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { parseCoords } from '@/lib/coords'
import { POLAND_CENTER, POLAND_ZOOM, TILE_ATTRIBUTION, TILE_URL } from '@/lib/map-tiles'

// close enough to tell one stack from another
const PICK_ZOOM = 17
// further out one cannot aim at a stack: "Tu" waits until the map is zoomed in
const MIN_PICK_ZOOM = 15

// big enough to hit with a thumb in the forest
const BIG = 'h-12 text-base [&_svg]:size-5!'

interface PickLocationMapProps {
  // where the map starts: the sensor's place, the last GPS fix or its range; null = all of Poland
  start: { lat: number; lon: number } | null
  onPick: (place: { lat: number; lon: number }) => void
  onCancel: () => void
}

export function PickLocationMap({ start, onPick, onCancel }: PickLocationMapProps) {
  const { t } = useTranslation()
  const ids = { coords: useId(), coordsHint: useId() }
  const [map, setMap] = useState<LeafletMap | null>(null)
  const [zoom, setZoom] = useState(start ? PICK_ZOOM : POLAND_ZOOM)
  const [coords, setCoords] = useState('')
  const [coordsError, setCoordsError] = useState<string | null>(null)
  const zoomedOut = zoom < MIN_PICK_ZOOM

  useEffect(() => {
    if (!map) return
    const onZoom = () => setZoom(map.getZoom())
    onZoom()
    map.on('zoomend', onZoom)
    return () => {
      map.off('zoomend', onZoom)
    }
  }, [map])

  // the typed place goes under the cross; the forester checks it and takes it with "Tu"
  function showCoords() {
    if (!map) return
    const parsed = parseCoords(coords)
    if (typeof parsed === 'string') {
      setCoordsError(t(`mount.coordsErrors.${parsed}`))
      return
    }
    setCoordsError(null)
    map.setView([parsed.lat, parsed.lon], Math.max(map.getZoom(), PICK_ZOOM), { animate: false })
  }

  // Enter in the field shows the place instead of sending the whole mount form
  function handleCoordsKey(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key !== 'Enter') return
    e.preventDefault()
    showCoords()
  }

  function pick() {
    if (!map || zoomedOut) return
    const { lat, lng } = map.getCenter()
    onPick({ lat, lon: lng })
  }

  return (
    <div className="flex flex-col gap-2">
      <p className="text-sm text-muted-foreground">{t('mount.pickHint')}</p>
      <div className="relative h-64 overflow-hidden rounded-lg ring-1 ring-foreground/10">
        <MapContainer
          ref={setMap}
          className="z-0 h-full w-full"
          center={start ? [start.lat, start.lon] : POLAND_CENTER}
          zoom={start ? PICK_ZOOM : POLAND_ZOOM}
          aria-label={t('mount.pickMap')}
        >
          <TileLayer attribution={TILE_ATTRIBUTION} url={TILE_URL} />
        </MapContainer>
        {/* the place that gets saved: always the middle of the map */}
        <Crosshair
          aria-hidden
          className="pointer-events-none absolute top-1/2 left-1/2 z-10 size-10 -translate-x-1/2 -translate-y-1/2 text-red-600 drop-shadow-[0_0_2px_white]"
        />
      </div>
      <div className="grid grid-cols-2 gap-2">
        <Button type="button" variant="outline" className={BIG} onClick={onCancel}>
          {t('mount.pickCancel')}
        </Button>
        <Button type="button" className={BIG} disabled={!map || zoomedOut} onClick={pick}>
          {t('mount.pickHere')}
        </Button>
      </div>
      {zoomedOut && (
        <p role="status" className="text-sm text-amber-800 dark:text-amber-300">
          {t('mount.pickZoomIn')}
        </p>
      )}

      <div className="flex flex-col gap-2 border-t pt-3">
        <Label htmlFor={ids.coords}>{t('mount.coords')}</Label>
        <div className="flex gap-2">
          <Input
            id={ids.coords}
            value={coords}
            onChange={(e) => setCoords(e.target.value)}
            onKeyDown={handleCoordsKey}
            placeholder="50.0647, 19.9450"
            inputMode="text"
            autoComplete="off"
            aria-describedby={ids.coordsHint}
            aria-invalid={coordsError !== null}
            className="h-12 text-base md:text-base"
          />
          <Button type="button" variant="outline" className={BIG} disabled={!map || !coords.trim()} onClick={showCoords}>
            {t('mount.coordsShow')}
          </Button>
        </div>
        <p id={ids.coordsHint} className="text-xs text-muted-foreground">
          {t('mount.coordsHint')}
        </p>
        {coordsError && (
          <p role="alert" className="text-sm text-destructive">
            {coordsError}
          </p>
        )}
      </div>
    </div>
  )
}
