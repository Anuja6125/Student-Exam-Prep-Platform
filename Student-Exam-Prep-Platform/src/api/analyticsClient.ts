import { supabase } from '../lib/supabase'
import type {
  AnalyticsOverviewResponse,
  ChaptersDistributionResponse,
  HistoricalTrendsResponse,
  MicroConceptsDistributionResponse,
  SubjectsDistributionResponse,
} from '../types/analytics'

const PROD_API_BASE_URL = 'https://sepp-backend-emo5.onrender.com'
const DEV_API_BASE_URL = 'http://127.0.0.1:8000'

function resolveApiBaseUrl(): string {
  const configured = (import.meta.env.VITE_API_BASE_URL || '').trim()
  if (import.meta.env.PROD) {
    // Never allow a production build to fall back to 127.0.0.1 or localhost
    if (!configured || /^(https?:\/\/)?(127\.0\.0\.1|localhost)(:\d+)?(\/|$)/i.test(configured)) {
      return PROD_API_BASE_URL
    }
    return configured
  }
  return configured || DEV_API_BASE_URL
}

export const API_BASE_URL = resolveApiBaseUrl().replace(/\/+$/, '')

async function fetchJson<T>(path: string, params?: Record<string, string | undefined>): Promise<T> {
  const url = new URL(`${API_BASE_URL}/api/v1/analytics${path}`)
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      if (v && v.trim()) {
        url.searchParams.set(k, v.trim())
      }
    }
  }

  const { data } = await supabase.auth.getSession()
  const token = data.session?.access_token
  const authHeaders: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {}

  const response = await fetch(url.toString(), {
    headers: {
      Accept: 'application/json',
      ...authHeaders,
    },
  })
  if (!response.ok) {
    const body = await response.text().catch(() => '')
    throw new Error(`HTTP ${response.status}: ${body || response.statusText}`)
  }
  return (await response.json()) as T
}

export const analyticsApi = {
  getOverview: () => fetchJson<AnalyticsOverviewResponse>('/overview'),
  getSubjects: () => fetchJson<SubjectsDistributionResponse>('/subjects'),
  getChapters: (subject?: string) =>
    fetchJson<ChaptersDistributionResponse>('/chapters', { subject }),
  getConcepts: (chapter?: string, subject?: string) =>
    fetchJson<MicroConceptsDistributionResponse>('/concepts', { chapter, subject }),
  getTrends: (subject?: string) =>
    fetchJson<HistoricalTrendsResponse>('/trends', { subject }),
}
