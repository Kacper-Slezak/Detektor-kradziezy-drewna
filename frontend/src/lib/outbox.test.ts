import { describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import type { Sensor, SensorMount } from '@/api/types'

import { clearOutbox, dropMount, queuedMounts, queueMount, retryMount, sendQueued, withQueued } from './outbox'

const here: SensorMount = { name: 'Skład przy drodze 5', lat: 50.0647, lon: 19.945 }
const there: SensorMount = { name: 'Skład przy paśniku', lat: 50.0598, lon: 19.9605 }

const sensor = { id: '70B3D57ED0051234', name: null, lat: null, lon: null } as Sensor
const other = { id: '70B3D57ED0052345', name: 'Stary', lat: 1, lon: 2 } as Sensor

const accepted = (id: string, mount: SensorMount) => Promise.resolve({ ...sensor, id, ...mount } as Sensor)

describe('the queue on the phone', () => {
  it('keeps a mount with the time it was saved', () => {
    queueMount('blazej', sensor.id, here, new Date('2026-12-01T13:05:00Z'))

    expect(queuedMounts('blazej')).toEqual([
      { login: 'blazej', sensorId: sensor.id, mount: here, at: '2026-12-01T13:05:00.000Z' },
    ])
  })

  it('keeps one entry per sensor: the newest location wins', () => {
    queueMount('blazej', sensor.id, here)
    queueMount('blazej', sensor.id, there)

    expect(queuedMounts('blazej').map((e) => e.mount)).toEqual([there])
  })

  it('never gives the entries of another user', () => {
    queueMount('blazej', sensor.id, here)
    expect(queuedMounts('ola')).toEqual([])
  })

  it('drops one entry, and all of them at logout', () => {
    queueMount('blazej', sensor.id, here)
    queueMount('blazej', other.id, there)

    dropMount('blazej', sensor.id)
    expect(queuedMounts('blazej').map((e) => e.sensorId)).toEqual([other.id])

    clearOutbox()
    expect(queuedMounts('blazej')).toEqual([])
  })

  it('treats a broken entry as none', () => {
    localStorage.setItem('offline.outbox', '{oops')
    expect(queuedMounts('blazej')).toEqual([])
  })
})

describe('withQueued', () => {
  it('puts the waiting locations and names over the server list', () => {
    queueMount('blazej', sensor.id, here)

    expect(withQueued([sensor, other], queuedMounts('blazej'))).toEqual([
      { ...sensor, name: here.name, lat: here.lat, lon: here.lon },
      other,
    ])
  })

  it('leaves a refused change out: the pin stays where the server has it', () => {
    const refused = { login: 'blazej', sensorId: other.id, mount: there, at: '2026-12-01T13:00:00.000Z', rejected: 'Brak uprawnień' }

    expect(withQueued([other], [refused])).toEqual([other])
  })
})

describe('sendQueued', () => {
  it('sends the entries in order and forgets the sent ones', async () => {
    queueMount('blazej', sensor.id, here)
    queueMount('blazej', other.id, there)
    const send = vi.fn(accepted)

    const sent = await sendQueued('blazej', send)

    expect(send.mock.calls).toEqual([
      [sensor.id, here],
      [other.id, there],
    ])
    expect(sent.map((s) => s.id)).toEqual([sensor.id, other.id])
    expect(queuedMounts('blazej')).toEqual([])
  })

  it.each([
    ['no network', new TypeError('Failed to fetch')],
    ['the server is out of reach', new ApiError(502, 'Bad Gateway')],
    ['the token expired', new ApiError(401, 'Nieprawidłowy token')],
  ])('stops and keeps everything when %s', async (_, err) => {
    queueMount('blazej', sensor.id, here)
    queueMount('blazej', other.id, there)
    const send = vi.fn().mockRejectedValue(err)

    expect(await sendQueued('blazej', send)).toEqual([])

    expect(send).toHaveBeenCalledTimes(1)
    expect(queuedMounts('blazej')).toHaveLength(2)
    expect(queuedMounts('blazej').every((e) => !e.rejected)).toBe(true)
  })

  it('marks a refused entry with the message, goes on, and does not send it again', async () => {
    queueMount('blazej', sensor.id, here)
    queueMount('blazej', other.id, there)
    const send = vi
      .fn()
      .mockRejectedValueOnce(new ApiError(403, 'Czujnik jest w innym leśnictwie'))
      .mockImplementation(accepted)

    await sendQueued('blazej', send)
    expect(queuedMounts('blazej')).toEqual([expect.objectContaining({ sensorId: sensor.id, rejected: 'Czujnik jest w innym leśnictwie' })])

    send.mockClear()
    await sendQueued('blazej', send)
    expect(send).not.toHaveBeenCalled()

    // "Try again" puts it back in the queue
    retryMount('blazej', sensor.id)
    await sendQueued('blazej', send)
    expect(send).toHaveBeenCalledWith(sensor.id, here)
    expect(queuedMounts('blazej')).toEqual([])
  })

  it('keeps a newer location saved while the older one was on its way', async () => {
    queueMount('blazej', sensor.id, here, new Date('2026-12-01T13:00:00Z'))
    const send = vi.fn(async (id: string, mount: SensorMount) => {
      // the forester moves it again before the server answers
      queueMount('blazej', sensor.id, there, new Date('2026-12-01T13:01:00Z'))
      return accepted(id, mount)
    })

    await sendQueued('blazej', send)

    expect(queuedMounts('blazej').map((e) => e.mount)).toEqual([there])
  })
})
