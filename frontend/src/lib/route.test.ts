import { describe, expect, it } from 'vitest'

import { parseRoute, routePath, type Route } from './route'

describe('parseRoute', () => {
  it.each<[string, Route]>([
    ['/', { view: 'map' }],
    ['/alarms', { view: 'alarms', alarmId: null }],
    ['/alarms/', { view: 'alarms', alarmId: null }],
    ['/alarms/41', { view: 'alarms', alarmId: 41 }],
    ['/releases', { view: 'releases' }],
    ['/releases/', { view: 'releases' }],
    ['/releases/7', { view: 'releases', releaseId: 7 }],
    ['/releases/7/', { view: 'releases', releaseId: 7 }],
    ['/sensors/70B3D57ED0051234', { view: 'map', sensorId: '70B3D57ED0051234' }],
    ['/sensors/70B3D57ED0051234/', { view: 'map', sensorId: '70B3D57ED0051234' }],
    ['/reports', { view: 'reports' }],
    ['/reports/', { view: 'reports' }],
  ])('reads %s', (path, route) => {
    expect(parseRoute(path)).toEqual(route)
  })

  // an old or mistyped link lands on the map instead of an empty screen
  it.each(['/releases/abc', '/releases/7/8', '/alarms/abc', '/nothing-here', '/sensors', '/sensors/%', '/sensors/a/b', '/reports/2026'])('opens the map for %s', (path) => {
    expect(parseRoute(path)).toEqual({ view: 'map' })
  })
})

describe('routePath', () => {
  it.each<Route>([
    { view: 'map' },
    { view: 'alarms', alarmId: null },
    { view: 'alarms', alarmId: 41 },
    { view: 'releases' },
    { view: 'releases', releaseId: 7 },
    { view: 'map', sensorId: '70B3D57ED0051234' },
    { view: 'reports' },
  ])('turns %o into an address that reads back the same', (route) => {
    expect(parseRoute(routePath(route))).toEqual(route)
  })
})
