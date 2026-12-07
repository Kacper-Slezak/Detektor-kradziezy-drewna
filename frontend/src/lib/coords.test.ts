import { describe, expect, it } from 'vitest'

import { parseCoords } from './coords'

const krakow = { lat: 50.0647, lon: 19.945 }

describe('parseCoords', () => {
  it.each([
    ['a dot and a comma', '50.0647, 19.945'],
    ['Polish decimal commas', '50,0647 19,945'],
    ['a semicolon', '50.0647;19.945'],
    ['letters after (mapy.cz)', '50.0647N, 19.9450E'],
    ['letters before', 'N 50.0647 E 19.945'],
    ['degree signs', '50.0647° N, 19.945° E'],
    ['small letters and spaces around', '  50.0647n 19.945e  '],
    ['longitude first, with letters', '19.945E, 50.0647N'],
    ['longitude first, without letters', '19.945, 50.0647'],
  ])('reads %s', (_, text) => {
    expect(parseCoords(text)).toEqual(krakow)
  })

  it.each([
    ['nothing', ''],
    ['one number', '50.0647'],
    ['three numbers', '50.0647, 19.945, 300'],
    ['words', 'skład przy drodze'],
    ['degrees with minutes', '50°3\'52.9"N 19°56\'42.0"E'],
  ])('does not take %s', (_, text) => {
    expect(parseCoords(text)).toBe('format')
  })

  it.each([
    ['Berlin', '52.52, 13.405'],
    ['the southern hemisphere', '50.0647S, 19.945E'],
    ['a typo', '5.0647, 19.945'],
  ])('says that %s is outside Poland', (_, text) => {
    expect(parseCoords(text)).toBe('outsidePoland')
  })
})
