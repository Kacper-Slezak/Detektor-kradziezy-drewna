// What the app keeps on the phone so it opens without the internet (in the forest there often
// is none): the signed-in user and the last sensor list. The token stays where it always was.
// All of it goes away at logout, so the next person on this phone does not see it.

import { ApiError } from '@/api/client'
import type { Sensor, User } from '@/api/types'

const USER_KEY = 'offline.user'
const SENSORS_KEY = 'offline.sensors'

// no answer from the server: no network at all (fetch throws a TypeError), or the proxy in
// front of it cannot reach it (502, 503, 504). Any other answer means the server is there, and
// any other error (e.g. a bug in our code) is not "no internet" either.
export function isOffline(err: unknown): boolean {
  if (err instanceof TypeError) return true
  return err instanceof ApiError && (err.status === 502 || err.status === 503 || err.status === 504)
}

function read<T>(key: string): T | null {
  try {
    const text = localStorage.getItem(key)
    return text === null ? null : (JSON.parse(text) as T)
  } catch {
    // a broken entry is as good as none
    return null
  }
}

function write(key: string, value: unknown) {
  try {
    localStorage.setItem(key, JSON.stringify(value))
  } catch {
    // full storage or storage blocked: the app works on, only without the copy for no internet
  }
}

export function saveUser(user: User) {
  write(USER_KEY, user)
}

export function savedUser(): User | null {
  return read<User>(USER_KEY)
}

export interface SavedSensors {
  // whose list it is: a list of another user is never shown
  login: string
  // when it came from the server (ISO)
  at: string
  sensors: Sensor[]
}

export function saveSensors(login: string, sensors: Sensor[], at = new Date()) {
  const saved: SavedSensors = { login, at: at.toISOString(), sensors }
  write(SENSORS_KEY, saved)
}

export function savedSensors(login: string): SavedSensors | null {
  const saved = read<SavedSensors>(SENSORS_KEY)
  return saved?.login === login && Array.isArray(saved.sensors) ? saved : null
}

export function clearOffline() {
  localStorage.removeItem(USER_KEY)
  localStorage.removeItem(SENSORS_KEY)
}
