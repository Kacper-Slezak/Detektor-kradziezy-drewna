import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError, getToken, setToken } from '@/api/client'
import type { Sensor, User } from '@/api/types'
import { savedSensors, saveSensors, savedUser, saveUser } from '@/lib/offline'

// "no internet" is faked for the two requests the map needs; everything else is the mock
vi.mock('@/api/auth', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/api/auth')>()
  return { ...original, me: vi.fn(original.me) }
})
vi.mock('@/api/sensors', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/api/sensors')>()
  return { ...original, listSensors: vi.fn(original.listSensors) }
})

const { me } = await import('@/api/auth')
const { listSensors } = await import('@/api/sensors')
const { default: App } = await import('./App')

const noInternet = () => Promise.reject(new TypeError('Failed to fetch'))
const mapTimeout = { timeout: 3000 }

// the forester of Dąbrowa as the mock returns him
const blazej: User = {
  id: 3,
  login: 'blazej',
  full_name: 'Błażej Kowalski',
  role: 'forester',
  range: { id: 1, name: 'Leśnictwo Dąbrowa' },
  must_change_password: false,
}

const sensor = {
  id: '70B3D57ED0051234',
  name: 'Skład przy drodze 5',
  lat: 50.0647,
  lon: 19.945,
  range_id: 1,
  active: true,
  state: 'ok',
  battery_pct: 80,
  last_seen: '2026-12-01T12:00:00Z',
  muted_until: null,
  open_alarm_id: null,
} as Sensor

beforeEach(() => {
  window.history.replaceState(null, '', '/')
  vi.mocked(me).mockClear()
  vi.mocked(listSensors).mockClear()
})

describe('without the internet', () => {
  it('opens the map from the phone: the last user and the last sensors, with their time', async () => {
    setToken('mock-3')
    saveUser(blazej)
    saveSensors('blazej', [sensor], new Date('2026-12-01T13:05:00'))
    vi.mocked(me).mockImplementationOnce(noInternet)
    vi.mocked(listSensors).mockImplementationOnce(noInternet)

    render(<App />)

    expect(await screen.findByRole('heading', { name: 'Mapa czujników' }, mapTimeout)).toBeInTheDocument()
    expect(await screen.findByText(/^Brak internetu\. Dane z 1\.12\.2026, 13:05\.$/)).toBeInTheDocument()
    expect(screen.getByTitle('Skład przy drodze 5: Działa')).toBeInTheDocument()
    // the list from the phone, not an error
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows the login page when nobody used the app on this phone before', async () => {
    setToken('mock-3')
    vi.mocked(me).mockImplementationOnce(noInternet)

    render(<App />)

    expect(await screen.findByRole('button', { name: 'Zaloguj się' })).toBeInTheDocument()
  })

  it('says only that there is no connection when there is no saved list', async () => {
    setToken('mock-3')
    saveUser(blazej)
    vi.mocked(me).mockImplementationOnce(noInternet)
    vi.mocked(listSensors).mockImplementationOnce(noInternet)

    render(<App />)

    expect(await screen.findByRole('alert', {}, mapTimeout)).toHaveTextContent('Brak połączenia z serwerem')
  })
})

describe('when the internet comes back after starting without it', () => {
  async function startOffline() {
    setToken('mock-3')
    saveUser(blazej)
    saveSensors('blazej', [sensor])
    vi.mocked(me).mockImplementationOnce(noInternet)
    vi.mocked(listSensors).mockImplementationOnce(noInternet)
    render(<App />)
    await screen.findByRole('heading', { name: 'Mapa czujników' }, mapTimeout)
  }

  it('goes to the login page when the token expired in the meantime', async () => {
    await startOffline()
    vi.mocked(me).mockImplementationOnce(() => Promise.reject(new ApiError(401, 'Token wygasł')))

    act(() => {
      window.dispatchEvent(new Event('online'))
    })

    expect(await screen.findByRole('button', { name: 'Zaloguj się' })).toBeInTheDocument()
    expect(getToken()).toBeNull()
    expect(savedUser()).toBeNull()
  })

  it('stays on the map with the fresh user when the token is still good', async () => {
    await startOffline()

    act(() => {
      window.dispatchEvent(new Event('online'))
    })

    await vi.waitFor(() => expect(me).toHaveBeenCalledTimes(2))
    expect(screen.getByRole('heading', { name: 'Mapa czujników' })).toBeInTheDocument()
    expect(getToken()).toBe('mock-3')
  })
})

describe('with the internet', () => {
  it('saves the user and the sensors for the next time there is none', async () => {
    render(<App />)
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Login'), 'blazej')
    await user.type(screen.getByLabelText('Hasło'), 'tajne123')
    await user.click(screen.getByRole('button', { name: 'Zaloguj się' }))
    await screen.findByRole('heading', { name: 'Mapa czujników' }, mapTimeout)

    await vi.waitFor(() => expect(savedSensors('blazej')?.sensors.length).toBeGreaterThan(0))
    expect(savedUser()?.login).toBe('blazej')
  })

  it('forgets them at logout, so the next person on the phone does not see them', async () => {
    render(<App />)
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Login'), 'blazej')
    await user.type(screen.getByLabelText('Hasło'), 'tajne123')
    await user.click(screen.getByRole('button', { name: 'Zaloguj się' }))
    await vi.waitFor(() => expect(savedSensors('blazej')).not.toBeNull(), mapTimeout)

    await user.click(await screen.findByRole('button', { name: 'Menu' }))
    await user.click(await screen.findByRole('button', { name: 'Wyloguj' }))

    expect(savedUser()).toBeNull()
    expect(savedSensors('blazej')).toBeNull()
  })
})
