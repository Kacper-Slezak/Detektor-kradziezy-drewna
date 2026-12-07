import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { setToken } from '@/api/client'
import type { Sensor } from '@/api/types'
import { getPosition, GPS_TIMEOUT_MS, GPS_TIMEOUT_OFFLINE_MS, PositionFailure } from '@/lib/geolocation'

import { MountSensorForm } from './MountSensorForm'

// the phone's GPS is faked; the rest of geolocation.ts stays real
vi.mock('@/lib/geolocation', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/geolocation')>()),
  getPosition: vi.fn(),
}))

// saving goes to the mock, unless a test takes the internet away
vi.mock('@/api/sensors', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/api/sensors')>()
  return { ...original, mountSensor: vi.fn(original.mountSensor) }
})
const { mountSensor } = await import('@/api/sensors')

const unmounted: Sensor = {
  id: '70B3D57ED005A1B2',
  name: null,
  lat: null,
  lon: null,
  range_id: 1,
  active: false,
  state: 'inactive',
  battery_pct: null,
  last_seen: null,
  muted_until: null,
  open_alarm_id: null,
}

// "Skład przy paśniku" from the mock, already standing by a stack
const mounted: Sensor = {
  ...unmounted,
  id: '70B3D57ED0052345',
  name: 'Skład przy paśniku',
  lat: 50.0598,
  lon: 19.9605,
  active: true,
  state: 'ok',
}

function renderForm(
  sensors: Sensor[] = [unmounted],
  moving = false,
  { offline = false, near = null }: { offline?: boolean; near?: { lat: number; lon: number } | null } = {},
) {
  const onMounted = vi.fn()
  const onQueued = vi.fn()
  render(
    <MountSensorForm
      sensors={sensors}
      onMounted={onMounted}
      moving={moving}
      offline={offline}
      onQueued={onQueued}
      near={near}
    />,
  )
  return { user: userEvent.setup(), onMounted, onQueued }
}

beforeEach(() => {
  // the forester of Dąbrowa
  setToken('mock-3')
  vi.mocked(getPosition).mockClear().mockResolvedValue({ lat: 50.061234, lon: 19.951234, accuracy: 8.4 })
  vi.mocked(mountSensor).mockClear()
})

describe('MountSensorForm', () => {
  it('mounts the only sensor with a name and the phone location', async () => {
    const { user, onMounted } = renderForm()
    const save = screen.getByRole('button', { name: 'Zapisz' })

    // a single sensor is chosen already; saving waits for the name and the location
    expect(screen.getByLabelText('Czujnik')).toHaveValue('70B3D57ED005A1B2')
    expect(save).toBeDisabled()

    await user.type(screen.getByLabelText('Nazwa'), 'Skład przy brzozach')
    await user.click(screen.getByRole('button', { name: 'Pobierz pozycję' }))
    expect(await screen.findByText('50.06123, 19.95123 · ±8 m')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Pobierz ponownie' })).toBeInTheDocument()
    expect(screen.queryByText(/Słaba dokładność/)).not.toBeInTheDocument()

    await user.click(save)
    await vi.waitFor(() => expect(onMounted).toHaveBeenCalledOnce())
    expect(onMounted.mock.calls[0][0]).toMatchObject({
      id: '70B3D57ED005A1B2',
      name: 'Skład przy brzozach',
      lat: 50.061234,
      lon: 19.951234,
      active: true,
    })
  })

  it('warns about poor accuracy but still lets the forester save', async () => {
    vi.mocked(getPosition).mockResolvedValue({ lat: 50.06, lon: 19.95, accuracy: 120 })
    const { user } = renderForm()

    await user.type(screen.getByLabelText('Nazwa'), 'Skład')
    await user.click(screen.getByRole('button', { name: 'Pobierz pozycję' }))

    expect(await screen.findByText('Słaba dokładność, spróbuj ponownie na otwartym terenie')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Zapisz' })).toBeEnabled()
  })

  it('says why there is no location', async () => {
    vi.mocked(getPosition).mockRejectedValue(new PositionFailure('denied'))
    const { user } = renderForm()

    await user.click(screen.getByRole('button', { name: 'Pobierz pozycję' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Brak zgody na lokalizację')
    expect(screen.getByRole('button', { name: 'Zapisz' })).toBeDisabled()
  })

  it('takes the name the admin gave when choosing from several sensors', async () => {
    const { user } = renderForm([unmounted, { ...unmounted, id: '70B3D57ED0059ABC', name: 'Skład przy stawie' }])

    expect(screen.getByLabelText('Czujnik')).toHaveValue('')
    await user.selectOptions(screen.getByLabelText('Czujnik'), '70B3D57ED0059ABC')

    expect(screen.getByLabelText('Nazwa')).toHaveValue('Skład przy stawie')
  })

  it('moves a mounted sensor: shows where it stands now and saves the new location', async () => {
    const { user, onMounted } = renderForm([mounted], true)

    expect(screen.getByText('Obecna pozycja: 50.05980, 19.96050')).toBeInTheDocument()
    // the name stays, but can be changed while at it
    expect(screen.getByLabelText('Nazwa')).toHaveValue('Skład przy paśniku')
    expect(screen.queryByRole('button', { name: 'Zapisz' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Pobierz pozycję' }))
    await user.click(await screen.findByRole('button', { name: 'Zapisz nową pozycję' }))

    await vi.waitFor(() => expect(onMounted).toHaveBeenCalledOnce())
    expect(onMounted.mock.calls[0][0]).toMatchObject({
      id: '70B3D57ED0052345',
      name: 'Skład przy paśniku',
      lat: 50.061234,
      lon: 19.951234,
    })
  })

  it('does not show the current location when mounting for the first time', () => {
    renderForm([unmounted])
    expect(screen.queryByText(/Obecna pozycja/)).not.toBeInTheDocument()
  })

  it('shows the backend error', async () => {
    // a forester of another range
    setToken('mock-5')
    const { user, onMounted } = renderForm()

    await user.type(screen.getByLabelText('Nazwa'), 'Skład')
    await user.click(screen.getByRole('button', { name: 'Pobierz pozycję' }))
    await user.click(await screen.findByRole('button', { name: 'Zapisz' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Czujnik jest w innym leśnictwie')
    expect(onMounted).not.toHaveBeenCalled()
  })

  describe('pointing on the map', () => {
    it('mounts with a place pointed on the map instead of GPS', async () => {
      const { user, onMounted } = renderForm([unmounted], false, { near: { lat: 50.062, lon: 19.952 } })
      await user.type(screen.getByLabelText('Nazwa'), 'Skład przy brzozach')

      await user.click(screen.getByRole('button', { name: 'Wskaż na mapie' }))
      // while pointing, the place is not chosen yet
      expect(screen.getByRole('button', { name: 'Zapisz' })).toBeDisabled()
      await user.click(screen.getByRole('button', { name: 'Tu' }))

      // the map started in the middle of the range, so that is the place
      expect(screen.getByText('50.06200, 19.95200 · wskazane na mapie')).toBeInTheDocument()
      expect(screen.queryByText(/Słaba dokładność/)).not.toBeInTheDocument()
      expect(getPosition).not.toHaveBeenCalled()

      await user.click(screen.getByRole('button', { name: 'Zapisz' }))
      await vi.waitFor(() => expect(onMounted).toHaveBeenCalledOnce())
      expect(onMounted.mock.calls[0][0]).toMatchObject({ lat: 50.062, lon: 19.952 })
    })

    it('starts the map where the moved sensor stands now', async () => {
      const { user, onMounted } = renderForm([mounted], true, { near: { lat: 50.062, lon: 19.952 } })

      await user.click(screen.getByRole('button', { name: 'Wskaż na mapie' }))
      await user.click(screen.getByRole('button', { name: 'Tu' }))
      expect(screen.getByText('50.05980, 19.96050 · wskazane na mapie')).toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Zapisz nową pozycję' }))
      await vi.waitFor(() => expect(onMounted).toHaveBeenCalledOnce())
    })

    it('starts the map at the GPS fix, to correct it by a few metres', async () => {
      const { user } = renderForm()

      await user.click(screen.getByRole('button', { name: 'Pobierz pozycję' }))
      await screen.findByText('50.06123, 19.95123 · ±8 m')
      await user.click(screen.getByRole('button', { name: 'Wskaż na mapie' }))
      await user.click(screen.getByRole('button', { name: 'Tu' }))

      expect(screen.getByText('50.06123, 19.95123 · wskazane na mapie')).toBeInTheDocument()
      // the GPS button asks again from the start, not "again"
      expect(screen.getByRole('button', { name: 'Pobierz pozycję' })).toBeInTheDocument()
    })

    it('keeps the place it had when the forester cancels', async () => {
      const { user } = renderForm()
      await user.click(screen.getByRole('button', { name: 'Pobierz pozycję' }))
      await screen.findByText('50.06123, 19.95123 · ±8 m')

      await user.click(screen.getByRole('button', { name: 'Wskaż na mapie' }))
      await user.click(screen.getByRole('button', { name: 'Anuluj' }))

      expect(screen.getByText('50.06123, 19.95123 · ±8 m')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Wskaż na mapie' })).toBeInTheDocument()
    })
  })

  it('gives the GPS the usual time when there is internet', async () => {
    const { user } = renderForm()

    await user.click(screen.getByRole('button', { name: 'Pobierz pozycję' }))

    expect(getPosition).toHaveBeenCalledWith(GPS_TIMEOUT_MS)
    expect(screen.queryByText(/Brak internetu/)).not.toBeInTheDocument()
  })
})

describe('MountSensorForm without the internet', () => {
  it('gives the GPS more time and says the change will wait on the phone', async () => {
    const { user } = renderForm([unmounted], false, { offline: true })

    expect(screen.getByText(/^Brak internetu: zapis zostanie w telefonie/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Pobierz pozycję' }))

    expect(getPosition).toHaveBeenCalledWith(GPS_TIMEOUT_OFFLINE_MS)
  })

  it('hands the mount to the page to keep when the server does not answer', async () => {
    vi.mocked(mountSensor).mockRejectedValueOnce(new TypeError('Failed to fetch'))
    const { user, onMounted, onQueued } = renderForm()

    await user.type(screen.getByLabelText('Nazwa'), 'Skład przy brzozach')
    await user.click(screen.getByRole('button', { name: 'Pobierz pozycję' }))
    await user.click(await screen.findByRole('button', { name: 'Zapisz' }))

    await vi.waitFor(() => expect(onQueued).toHaveBeenCalledOnce())
    expect(onQueued).toHaveBeenCalledWith('70B3D57ED005A1B2', {
      name: 'Skład przy brzozach',
      lat: 50.061234,
      lon: 19.951234,
    })
    expect(onMounted).not.toHaveBeenCalled()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})
