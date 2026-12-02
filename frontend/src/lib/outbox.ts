// Mounts and moves done without the internet: kept on the phone and sent when the server
// answers again. One entry per sensor, the newest location wins. Entries belong to a login,
// so another person on this phone neither sees nor sends them.

import { ApiError } from '@/api/client'
import { mountSensor } from '@/api/sensors'
import type { Sensor, SensorMount } from '@/api/types'
import { isOffline } from '@/lib/offline'

const OUTBOX_KEY = 'offline.outbox'

export interface QueuedMount {
  login: string
  sensorId: string
  mount: SensorMount
  // when the forester saved it (ISO)
  at: string
  // the server said no (e.g. 403/404: the sensor went to another range); not sent again
  // until the forester tries again, and shown with the server's message
  rejected?: string
}

function readAll(): QueuedMount[] {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(OUTBOX_KEY) ?? '[]')
    return Array.isArray(parsed) ? (parsed as QueuedMount[]) : []
  } catch {
    // a broken entry is as good as none
    return []
  }
}

function writeAll(entries: QueuedMount[]) {
  if (entries.length === 0) localStorage.removeItem(OUTBOX_KEY)
  else localStorage.setItem(OUTBOX_KEY, JSON.stringify(entries))
}

export function queuedMounts(login: string): QueuedMount[] {
  return readAll().filter((e) => e.login === login)
}

export function queueMount(login: string, sensorId: string, mount: SensorMount, at = new Date()) {
  const others = readAll().filter((e) => !(e.login === login && e.sensorId === sensorId))
  writeAll([...others, { login, sensorId, mount, at: at.toISOString() }])
}

export function dropMount(login: string, sensorId: string) {
  writeAll(readAll().filter((e) => !(e.login === login && e.sensorId === sensorId)))
}

// "Try again" after a refusal: the entry goes back to the queue
export function retryMount(login: string, sensorId: string) {
  writeAll(readAll().map((e) => (e.login === login && e.sensorId === sensorId ? { ...e, rejected: undefined } : e)))
}

function rejectMount(login: string, sensorId: string, message: string) {
  writeAll(readAll().map((e) => (e.login === login && e.sensorId === sensorId ? { ...e, rejected: message } : e)))
}

// at logout: what was not sent is lost (the page warns before)
export function clearOutbox() {
  localStorage.removeItem(OUTBOX_KEY)
}

// The sensors as the forester left them: queued locations and names over the server's list.
// A refused change is left out: the pin stays where the server has it
export function withQueued(sensors: Sensor[], queued: QueuedMount[]): Sensor[] {
  const waiting = queued.filter((e) => !e.rejected)
  if (waiting.length === 0) return sensors
  const byId = new Map(waiting.map((e) => [e.sensorId, e.mount]))
  return sensors.map((s) => {
    const mount = byId.get(s.id)
    return mount ? { ...s, name: mount.name, lat: mount.lat, lon: mount.lon } : s
  })
}

// Sends the waiting entries one by one, oldest first. Stops at the first sign of no internet
// and at 401 (the token expired: the entries wait for the next login); any other refusal
// marks the entry and goes on. Returns the sensors the server accepted.
export async function sendQueued(login: string, send = mountSensor): Promise<Sensor[]> {
  const sent: Sensor[] = []
  for (const entry of queuedMounts(login)) {
    if (entry.rejected) continue
    try {
      sent.push(await send(entry.sensorId, entry.mount))
      // only this entry: the forester may have moved the sensor again while it was on its way
      writeAll(readAll().filter((e) => !(e.login === login && e.sensorId === entry.sensorId && e.at === entry.at)))
    } catch (err) {
      if (isOffline(err) || (err instanceof ApiError && err.status === 401)) break
      rejectMount(login, entry.sensorId, err instanceof ApiError ? err.message : String(err))
    }
  }
  return sent
}
