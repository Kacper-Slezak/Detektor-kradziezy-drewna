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

  it('starts over the whole country when there is nothing to start from', async () => {
    const user = userEvent.setup()
    const onPick = vi.fn()
    render(<PickLocationMap start={null} onPick={onPick} onCancel={() => {}} />)

    await user.click(screen.getByRole('button', { name: 'Tu' }))
    expect(onPick).toHaveBeenCalledWith({ lat: 52.1, lon: 19.4 })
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
