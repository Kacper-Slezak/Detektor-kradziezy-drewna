import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError, getToken, setToken } from '@/api/client'
import type { Sensor, User } from '@/api/types'
import { savedSensors, saveSensors, savedUser, saveUser } from '@/lib/offline'
import { queuedMounts, queueMount } from '@/lib/outbox'

// "no internet" is faked for the two requests the map needs; everything else is the mock
vi.mock('@/api/auth', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/api/auth')>()
  return { ...original, me: vi.fn(original.me) }
})
vi.mock('@/api/sensors', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/api/sensors')>()
  return { ...original, listSensors: vi.fn(original.listSensors), mountSensor: vi.fn(original.mountSensor) }
})

const { me } = await import('@/api/auth')
const { listSensors, mountSensor } = await import('@/api/sensors')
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
  vi.mocked(mountSensor).mockClear()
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

describe('changes saved without the internet', () => {
  // a new place for the sensor from the saved list
  const moved = { name: 'Nowy skład', lat: 50.07, lon: 19.95 }
  // no such sensor in the mock, so the server refuses it (404)
  const unknownId = '70B3D57ED00FFFFF'

  it('shows the waiting move on the map, with how many changes wait', async () => {
    setToken('mock-3')
    saveUser(blazej)
    saveSensors('blazej', [sensor])
    queueMount('blazej', sensor.id, moved)
    vi.mocked(me).mockImplementationOnce(noInternet)
    vi.mocked(listSensors).mockImplementationOnce(noInternet)
    vi.mocked(mountSensor).mockImplementationOnce(noInternet)

    render(<App />)

    expect(await screen.findByTitle('Nowy skład: Działa (Czeka na wysłanie)', {}, mapTimeout)).toBeInTheDocument()
    expect(screen.getByText('1 zmiana czeka na wysłanie')).toBeInTheDocument()
    // tried at the start, still waiting
    expect(mountSensor).toHaveBeenCalledWith(sensor.id, moved)
    expect(queuedMounts('blazej')).toHaveLength(1)

  })

  it('sends them when the server answers again', async () => {
    setToken('mock-3')
    saveUser(blazej)
    queueMount('blazej', sensor.id, moved)

    render(<App />)

    expect(await screen.findByText('Wysłano 1 zapisaną zmianę', {}, mapTimeout)).toBeInTheDocument()
    expect(queuedMounts('blazej')).toEqual([])
    expect(screen.queryByText(/czeka na wysłanie/)).not.toBeInTheDocument()
  })

  it('shows a refused change with what the server said, and lets the forester discard it', async () => {
    setToken('mock-3')
    saveUser(blazej)
    queueMount('blazej', unknownId, moved)

    render(<App />)

    const refused = await screen.findByRole('alert', {}, mapTimeout)
    expect(refused).toHaveTextContent('Serwer nie przyjął zmiany „Nowy skład”: Nie ma czujnika 70B3D57ED00FFFFF')

    await userEvent.setup().click(screen.getByRole('button', { name: 'Odrzuć' }))

    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(queuedMounts('blazej')).toEqual([])
  })

  it('keeps the pin of a refused change where the server has it', async () => {
    setToken('mock-3')
    saveUser(blazej)
    saveSensors('blazej', [sensor])
    localStorage.setItem(
      'offline.outbox',
      JSON.stringify([{ login: 'blazej', sensorId: sensor.id, mount: moved, at: '2026-12-01T13:00:00.000Z', rejected: 'Brak uprawnień' }]),
    )
    vi.mocked(me).mockImplementationOnce(noInternet)
    vi.mocked(listSensors).mockImplementationOnce(noInternet)

    render(<App />)

    expect(await screen.findByTitle('Skład przy drodze 5: Działa', {}, mapTimeout)).toBeInTheDocument()
    expect(screen.queryByTitle(/Nowy skład/)).not.toBeInTheDocument()
    expect(screen.queryByText(/czeka na wysłanie/)).not.toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Serwer nie przyjął zmiany „Nowy skład”: Brak uprawnień')
  })

  it('warns before logging out when something was not sent', async () => {
    setToken('mock-3')
    saveUser(blazej)
    queueMount('blazej', unknownId, moved)
    render(<App />)
    const user = userEvent.setup()
    await screen.findByRole('alert', {}, mapTimeout)

    await user.click(screen.getByRole('button', { name: 'Menu' }))
    await user.click(await screen.findByRole('button', { name: 'Wyloguj' }))

    expect(await screen.findByText('1 zmiana nie została jeszcze wysłana. Po wylogowaniu przepadnie.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Anuluj' }))
    expect(queuedMounts('blazej')).toHaveLength(1)

    await user.click(screen.getByRole('button', { name: 'Wyloguj' }))
    await user.click(await screen.findByRole('button', { name: 'Wyloguj mimo to' }))

    expect(await screen.findByRole('button', { name: 'Zaloguj się' })).toBeInTheDocument()
    expect(queuedMounts('blazej')).toEqual([])
  })
})
