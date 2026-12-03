import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { setToken } from '@/api/client'

import { ReportsPage } from './ReportsPage'

const loadTimeout = { timeout: 3000 }

beforeEach(() => {
  // only the clock is fake, so the presets give the same days every time; the mock alarms
  // are from 14-16 October 2026, so "this quarter" has them and "30 days" does not
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(2026, 11, 2, 12, 0))
  // bogdan, the district manager
  setToken('mock-4')
})

afterEach(() => {
  vi.useRealTimers()
})

async function openQuarter() {
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'Ten kwartał' }))
  await screen.findByText('kradzież 1 · fałszywe 1 · bez odpowiedzi 2', {}, loadTimeout)
  return user
}

describe('ReportsPage', () => {
  it('starts with the last 30 days', async () => {
    render(<ReportsPage />)

    expect(screen.getByRole('button', { name: '30 dni' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByLabelText('Od')).toHaveValue('2026-11-03')
    expect(screen.getByLabelText('Do')).toHaveValue('2026-12-02')
    expect(await screen.findByText('Brak alarmów w tym okresie.', {}, loadTimeout)).toBeInTheDocument()
  })

  it('sums up the quarter: alarms, releases and the sensors now', async () => {
    render(<ReportsPage />)
    await openQuarter()

    const tiles = screen.getAllByRole('definition')
    expect(screen.getByText('Alarmy', { selector: 'dt' }).nextSibling).toHaveTextContent('4')
    expect(tiles.some((d) => d.textContent === 'bez kontaktu 1 · słaba bateria 1')).toBe(true)
    expect(screen.getByLabelText('Od')).toHaveValue('2026-10-01')
  })

  it('lists the sensors with most alarms first', async () => {
    render(<ReportsPage />)
    await openQuarter()

    const table = screen.getByRole('table', { name: '' })
    const rows = within(table).getAllByRole('row').slice(1)
    expect(rows[0]).toHaveTextContent('Skład przy drodze 5')
    expect(within(rows[0]).getAllByRole('cell').map((c) => c.textContent)).toEqual([
      'Skład przy drodze 570B3D57ED0051234',
      '2',
      '0',
      '1',
      expect.any(String),
    ])
  })

  it('shows the alarms per week also as a table', async () => {
    render(<ReportsPage />)
    const user = await openQuarter()

    await user.click(screen.getByText('Pokaż jako tabelę'))
    const weeks = screen.getByRole('table', { name: 'Alarmy w tygodniach' })
    // 14-16 October are in the week of 12-18 October
    expect(within(weeks).getByRole('row', { name: '12.10–18.10 4 1' })).toBeInTheDocument()
    expect(screen.getByText('Kradzież', { selector: 'li' })).toBeInTheDocument()
  })

  it('opens a sensor on the map when the page has a map', async () => {
    const onOpenSensor = vi.fn()
    render(<ReportsPage onOpenSensor={onOpenSensor} />)
    const user = await openQuarter()

    await user.click(screen.getByRole('button', { name: 'Pokaż Skład przy drodze 5 na mapie' }))
    expect(onOpenSensor).toHaveBeenCalledWith('70B3D57ED0051234')
  })

  it('has no map buttons in the admin panel', async () => {
    render(<ReportsPage title />)
    await openQuarter()

    expect(screen.getByRole('heading', { level: 1, name: 'Raporty' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /na mapie/ })).not.toBeInTheDocument()
  })

  it.each([
    ['the end before the start', '2026-12-02', '2026-11-30', 'Data „Do” nie może być wcześniejsza niż „Od”.'],
    ['more than 366 days', '2025-01-01', '2026-12-02', 'Okres może mieć najwyżej 366 dni.'],
  ])('says what is wrong with %s, without asking the server', async (_, from, to, message) => {
    render(<ReportsPage />)
    await screen.findByText('Brak alarmów w tym okresie.', {}, loadTimeout)

    fireEvent.change(screen.getByLabelText('Od'), { target: { value: from } })
    fireEvent.change(screen.getByLabelText('Do'), { target: { value: to } })

    expect(screen.getByRole('alert')).toHaveTextContent(message)
    expect(screen.getByRole('button', { name: '30 dni' })).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: 'Pobierz CSV' })).toBeDisabled()
    expect(screen.queryByText('Brak alarmów w tym okresie.')).not.toBeInTheDocument()
  })

  it('shows the error of the server', async () => {
    // a forester
    setToken('mock-3')
    render(<ReportsPage />)

    expect(await screen.findByRole('alert', {}, loadTimeout)).toHaveTextContent('Brak uprawnień')
  })

  it('saves the CSV of the period as a file', async () => {
    const createObjectURL = vi.fn(() => 'blob:report')
    const revokeObjectURL = vi.fn()
    Object.assign(URL, { createObjectURL, revokeObjectURL })
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    render(<ReportsPage />)
    const user = await openQuarter()

    await user.click(screen.getByRole('button', { name: 'Pobierz CSV' }))

    await vi.waitFor(() => expect(click).toHaveBeenCalledOnce(), loadTimeout)
    const link = click.mock.contexts[0] as HTMLAnchorElement
    expect(link.download).toBe('raport-2026-10-01_2026-12-02.csv')
    const blob = (createObjectURL.mock.calls[0] as unknown as [Blob])[0]
    // the BOM, so Excel reads the Polish letters (text() drops it, the bytes keep it)
    expect([...new Uint8Array(await blob.arrayBuffer()).slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf])
    const text = await blob.text()
    expect(text.startsWith('typ;id;czujnik_id')).toBe(true)
    expect(text).toContain('alarm;41;70B3D57ED0051234')
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:report')
    click.mockRestore()
  })
})
