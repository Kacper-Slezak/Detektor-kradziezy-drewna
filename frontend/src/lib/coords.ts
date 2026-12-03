// Coordinates typed or pasted by the forester, e.g. from another map app that works offline.
// Accepted: "50.0647, 19.945", "50,0647 19,945" (Polish decimal comma), "50.0647N, 19.9450E"
// (mapy.cz), "N 50.0647 E 19.945", with or without "°". Degrees with minutes are not accepted.

export interface Coords {
  lat: number
  lon: number
}

// why the text is not taken, for the message
export type CoordsError = 'format' | 'outsidePoland'

// Poland with a margin; a sensor outside it is a typo
const POLAND = { south: 49, north: 55, west: 14, east: 24.2 }

// a number with an optional N/S/E/W before or after it
const PART = /([NSEW])?\s*(-?\d+(?:[.,]\d+)?)\s*([NSEW])?/g

function inPoland({ lat, lon }: Coords) {
  return lat >= POLAND.south && lat <= POLAND.north && lon >= POLAND.west && lon <= POLAND.east
}

export function parseCoords(text: string): Coords | CoordsError {
  const clean = text.toUpperCase().replace(/°/g, ' ').trim()
  const parts = [...clean.matchAll(PART)]
  // anything else than two numbers, letters, spaces and separators is not coordinates
  const rest = clean.replace(PART, '').replace(/[\s,;]/g, '')
  if (parts.length !== 2 || rest !== '') return 'format'

  const values = parts.map(([, before, number, after]) => {
    const letter = before ?? after
    const value = Number(number.replace(',', '.'))
    return { letter, value: letter === 'S' || letter === 'W' ? -value : value }
  })
  // "19.945E, 50.0647N": the letters say which one is which
  const swapped = values[0].letter === 'E' || values[0].letter === 'W'
  let coords: Coords = swapped
    ? { lat: values[1].value, lon: values[0].value }
    : { lat: values[0].value, lon: values[1].value }

  // without letters the order may be lon, lat (some apps give it so): take it when only that fits
  if (!inPoland(coords) && !values[0].letter && inPoland({ lat: coords.lon, lon: coords.lat })) {
    coords = { lat: coords.lon, lon: coords.lat }
  }
  return inPoland(coords) ? coords : 'outsidePoland'
}
