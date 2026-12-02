import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { PickLocationMap } from './PickLocationMap'

describe('PickLocationMap', () => {
  it('takes the place under the cross, the middle of the map', async () => {
    const user = userEvent.setup()
    const onPick = vi.fn()
    render(<PickLocationMap start={{ lat: 50.0647, lon: 19.945 }} onPick={onPick} onCancel={() => {}} />)

    expect(screen.getByText('Przesuń mapę, aż skład będzie pod krzyżykiem.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Tu' }))

    const [place] = onPick.mock.calls[0]
    expect(place.lat).toBeCloseTo(50.0647, 4)
    expect(place.lon).toBeCloseTo(19.945, 4)
  })

  it('starts over the whole country, where "Tu" waits until the map is zoomed in', () => {
    const onPick = vi.fn()
    render(<PickLocationMap start={null} onPick={onPick} onCancel={() => {}} />)

    expect(screen.getByRole('button', { name: 'Tu' })).toBeDisabled()
    expect(screen.getByRole('status')).toHaveTextContent('Przybliż mapę, żeby wskazać skład.')
  })

  it('puts typed coordinates under the cross, then "Tu" takes them', async () => {
    const user = userEvent.setup()
    const onPick = vi.fn()
    render(<PickLocationMap start={null} onPick={onPick} onCancel={() => {}} />)

    await user.type(screen.getByLabelText('Albo wpisz współrzędne'), '50.0647N, 19.9450E')
    await user.click(screen.getByRole('button', { name: 'Pokaż' }))

    expect(screen.queryByText('Przybliż mapę, żeby wskazać skład.')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Tu' }))
    const [place] = onPick.mock.calls[0]
    expect(place.lat).toBeCloseTo(50.0647, 4)
    expect(place.lon).toBeCloseTo(19.945, 4)
  })

  it('shows the place on Enter without sending the mount form around it', async () => {
    const user = userEvent.setup()
    const onSubmit = vi.fn((e: Event) => e.preventDefault())
    render(
      <form onSubmit={(e) => onSubmit(e.nativeEvent)}>
        <PickLocationMap start={null} onPick={() => {}} onCancel={() => {}} />
      </form>,
    )

    await user.type(screen.getByLabelText('Albo wpisz współrzędne'), '50.0647, 19.945{Enter}')

    expect(onSubmit).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Tu' })).toBeEnabled()
  })

  it.each([
    ['skład przy drodze', 'Nie rozumiem tych współrzędnych'],
    ['52.52, 13.405', 'Te współrzędne są poza Polską'],
  ])('says why "%s" is not taken', async (text, message) => {
    const user = userEvent.setup()
    render(<PickLocationMap start={null} onPick={() => {}} onCancel={() => {}} />)

    await user.type(screen.getByLabelText('Albo wpisz współrzędne'), text)
    await user.click(screen.getByRole('button', { name: 'Pokaż' }))

    expect(screen.getByRole('alert')).toHaveTextContent(message)
    expect(screen.getByRole('button', { name: 'Tu' })).toBeDisabled()
  })

  it('gives up without a place', async () => {
    const user = userEvent.setup()
    const onPick = vi.fn()
    const onCancel = vi.fn()
    render(<PickLocationMap start={null} onPick={onPick} onCancel={onCancel} />)

    await user.click(screen.getByRole('button', { name: 'Anuluj' }))
    expect(onCancel).toHaveBeenCalledOnce()
    expect(onPick).not.toHaveBeenCalled()
  })
})
