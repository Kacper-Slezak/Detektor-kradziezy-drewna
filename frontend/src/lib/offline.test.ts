import { describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import type { Sensor, User } from '@/api/types'

import { clearOffline, isOffline, savedSensors, saveSensors, savedUser, saveUser } from './offline'

const user = { id: 3, login: 'blazej', full_name: 'Błażej Kowalski', role: 'forester' } as User
const sensors = [{ id: '70B3D57ED0051234', name: 'Skład przy drodze 5' }] as Sensor[]

describe('isOffline', () => {
  it.each([
    ['no network (fetch throws)', new TypeError('Failed to fetch')],
    ['the proxy cannot reach the server', new ApiError(502, 'Bad Gateway')],
    ['the server is down', new ApiError(503, 'Service Unavailable')],
    ['the server does not answer in time', new ApiError(504, 'Gateway Timeout')],
  ])('is true for %s', (_, err) => {
    expect(isOffline(err)).toBe(true)
  })

  it.each([401, 403, 404, 422, 500])('is false when the server answered %i', (status) => {
    expect(isOffline(new ApiError(status, '…'))).toBe(false)
  })

  it.each([
    ['a broken answer', new SyntaxError('Unexpected token')],
    ['a bug in our code', new Error('oops')],
  ])('is false for %s', (_, err) => {
    expect(isOffline(err)).toBe(false)
  })
})

describe('saved data', () => {
  it('keeps the user and the sensors with the time they came', () => {
    saveUser(user)
    saveSensors('blazej', sensors, new Date('2026-12-01T13:05:00Z'))

    expect(savedUser()).toEqual(user)
    expect(savedSensors('blazej')).toEqual({ login: 'blazej', at: '2026-12-01T13:05:00.000Z', sensors })
  })

  it('never gives the sensors of another user', () => {
    saveSensors('blazej', sensors)
    expect(savedSensors('ola')).toBeNull()
  })

  it('treats a broken entry as none', () => {
    localStorage.setItem('offline.user', '{oops')
    localStorage.setItem('offline.sensors', '"just text"')
    expect(savedUser()).toBeNull()
    expect(savedSensors('blazej')).toBeNull()
  })

  it('does not break the app when the phone storage is full', () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError')
    })
    try {
      expect(() => saveUser(user)).not.toThrow()
      expect(() => saveSensors('blazej', sensors)).not.toThrow()
    } finally {
      setItem.mockRestore()
    }
    expect(savedUser()).toBeNull()
  })

  it('forgets everything at logout', () => {
    saveUser(user)
    saveSensors('blazej', sensors)
    clearOffline()
    expect(savedUser()).toBeNull()
    expect(savedSensors('blazej')).toBeNull()
  })
})
