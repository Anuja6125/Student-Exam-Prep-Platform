import { API_BASE_URL } from './analyticsClient'
import { supabase } from '../lib/supabase'
import type {
  MockTestAnswerInput,
  MockTestAvailabilityResponse,
  MockTestGenerateRequest,
  MockTestResultResponse,
  MockTestSessionResponse,
} from '../types/mockTest'

async function getAuthHeaders(): Promise<Record<string, string>> {
  const { data } = await supabase.auth.getSession()
  const token = data.session?.access_token
  return token ? { Authorization: `Bearer ${token}` } : {}
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const authHeaders = await getAuthHeaders()
  const response = await fetch(`${API_BASE_URL}/api/v1/mock-tests${path}`, {
    ...init,
    headers: {
      Accept: 'application/json',
      ...authHeaders,
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
      ...(init?.headers ?? {}),
    },
  })

  if (!response.ok) {
    let message = `HTTP ${response.status}: ${response.statusText}`
    try {
      const payload = (await response.json()) as { detail?: unknown }
      if (typeof payload.detail === 'string') {
        message = payload.detail
      } else if (payload.detail !== undefined) {
        message = JSON.stringify(payload.detail)
      }
    } catch {
      // keep status fallback
    }
    throw new Error(message)
  }

  return (await response.json()) as T
}

export const mockTestApi = {
  getAvailable: () => requestJson<MockTestAvailabilityResponse>('/available'),
  generateTest: (payload: MockTestGenerateRequest) =>
    requestJson<MockTestSessionResponse>('/generate', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getTest: (testId: string) => requestJson<MockTestSessionResponse>(`/${testId}`),
  submitTest: (testId: string, responses: MockTestAnswerInput[]) =>
    requestJson<MockTestResultResponse>(`/${testId}/submit`, {
      method: 'POST',
      body: JSON.stringify({ responses }),
    }),
  getResults: (testId: string) => requestJson<MockTestResultResponse>(`/${testId}/results`),
}
