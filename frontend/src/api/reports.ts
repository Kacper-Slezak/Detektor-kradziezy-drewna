// Reports for the district manager (api.md, section 5): a summary of a period and a CSV for Excel.
// Only the district manager and the admin get them, a forester gets 403

import { USE_MOCK, apiDownload, apiFetch, getToken } from './client'
import { mockReportCsv, mockReportSummary } from './mock'
import type { ReportPeriod, ReportSummary } from './types'

const query = ({ from, to }: ReportPeriod) => `from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`

// 422 with a message when "to" is before "from" or the period is longer than 366 days
export function getReportSummary(period: ReportPeriod): Promise<ReportSummary> {
  if (USE_MOCK) return mockReportSummary(getToken(), period)
  return apiFetch<ReportSummary>(`/reports/summary?${query(period)}`)
}

// Alarms and releases of the period in one table (UTF-8 with BOM, ";"), as a file to save
export async function getReportCsv(period: ReportPeriod): Promise<{ blob: Blob; filename: string }> {
  const fallback = `raport-${period.from}_${period.to}.csv`
  if (USE_MOCK) return { blob: await mockReportCsv(getToken(), period), filename: fallback }
  const { blob, filename } = await apiDownload(`/reports/export.csv?${query(period)}`)
  return { blob, filename: filename ?? fallback }
}
