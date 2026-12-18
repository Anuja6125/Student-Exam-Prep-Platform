import type { Session } from '@supabase/supabase-js'
import { useCallback, useEffect, useRef, useState } from 'react'
import { API_BASE_URL, analyticsApi } from './api/analyticsClient'
import AuthScreen from './components/AuthScreen'
import MockTestView from './components/MockTestView'
import { supabase } from './lib/supabase'
import type {
  AnalyticsOverviewResponse,
  ChaptersDistributionResponse,
  HistoricalTrendsResponse,
  MicroConceptsDistributionResponse,
  SubjectsDistributionResponse,
} from './types/analytics'

type TabId = 'analytics' | 'mock-test'

interface CapacitorListenerHandle {
  remove: () => Promise<void> | void
}

interface CapacitorGlobal {
  Plugins?: {
    App?: {
      addListener?: (
        eventName: 'backButton',
        listenerFunc: (data: { canGoBack: boolean }) => void,
      ) => Promise<CapacitorListenerHandle> | CapacitorListenerHandle
      exitApp?: () => Promise<void> | void
    }
  }
}

declare global {
  interface Window {
    Capacitor?: CapacitorGlobal
  }
}

function pct(share: number): string {
  return `${Math.round(share * 1000) / 10}%`
}

export default function App() {
  const [session, setSession] = useState<Session | null>(null)
  const [authLoading, setAuthLoading] = useState(true)
  const [activeTab, setActiveTab] = useState<TabId>(() =>
    window.location.hash.startsWith('#mock-test') ? 'mock-test' : 'analytics',
  )
  const activeTabRef = useRef<TabId>(activeTab)
  activeTabRef.current = activeTab

  const switchTab = useCallback((nextTab: TabId) => {
    setActiveTab((prev) => {
      if (prev === nextTab) return prev
      if (nextTab === 'mock-test') {
        window.history.pushState({ tab: 'mock-test' }, '', '#mock-test')
      } else if (window.location.hash === '#mock-test') {
        if (!window.location.hash.startsWith('#mock-test')) {
      window.history.replaceState({ tab: 'analytics' }, '', window.location.pathname + window.location.search)
    }
      }
      return nextTab
    })
  }, [])

  useEffect(() => {
    let mounted = true
    supabase.auth
      .getSession()
      .then(({ data }) => {
        if (mounted) {
          setSession(data.session ?? null)
          setAuthLoading(false)
        }
      })
      .catch(() => {
        if (mounted) setAuthLoading(false)
      })

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      if (mounted) {
        setSession(nextSession)
        setAuthLoading(false)
      }
    })

    return () => {
      mounted = false
      subscription.unsubscribe()
    }
  }, [])

  useEffect(() => {
    if (!window.location.hash.startsWith('#mock-test')) {
      window.history.replaceState({ tab: 'analytics' }, '', window.location.pathname + window.location.search)
    }

    const onPopState = (event: PopStateEvent) => {
      const stateTab = (event.state as { tab?: TabId } | null)?.tab
      if (stateTab === 'mock-test') {
        setActiveTab('mock-test')
      } else {
        setActiveTab('analytics')
      }
    }
    window.addEventListener('popstate', onPopState)

    // Capacitor-compatible Android hardware Back button interception
    let capHandle: CapacitorListenerHandle | null = null
    const capApp = window.Capacitor?.Plugins?.App
    if (capApp?.addListener) {
      Promise.resolve(
        capApp.addListener('backButton', () => {
          if (activeTabRef.current === 'mock-test') {
            setActiveTab('analytics')
            if (window.location.hash === '#mock-test') {
              window.history.replaceState(
                { tab: 'analytics' },
                '',
                window.location.pathname + window.location.search,
              )
            }
          } else {
            capApp.exitApp?.()
          }
        }),
      )
        .then((handle) => {
          capHandle = handle
        })
        .catch(() => {
          // Ignore if Capacitor bridge is not active in browser
        })
    }

    return () => {
      window.removeEventListener('popstate', onPopState)
      void capHandle?.remove?.()
    }
  }, [])
  const [overview, setOverview] = useState<AnalyticsOverviewResponse | null>(null)
  const [subjectsData, setSubjectsData] = useState<SubjectsDistributionResponse | null>(null)
  const [chaptersData, setChaptersData] = useState<ChaptersDistributionResponse | null>(null)
  const [conceptsData, setConceptsData] = useState<MicroConceptsDistributionResponse | null>(null)
  const [trendsData, setTrendsData] = useState<HistoricalTrendsResponse | null>(null)

  const [selectedSubject, setSelectedSubject] = useState<string | null>(null)
  const [selectedChapter, setSelectedChapter] = useState<string | null>(null)

  const [initialLoading, setInitialLoading] = useState(true)
  const [chaptersLoading, setChaptersLoading] = useState(false)
  const [conceptsLoading, setConceptsLoading] = useState(false)
  const [trendsLoading, setTrendsLoading] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const loadBaseDashboard = useCallback(async () => {
    setInitialLoading(true)
    setErrorMsg(null)
    setSelectedSubject(null)
    setSelectedChapter(null)
    try {
      const [ov, sub, ch, mc, tr] = await Promise.all([
        analyticsApi.getOverview(),
        analyticsApi.getSubjects(),
        analyticsApi.getChapters(),
        analyticsApi.getConcepts(),
        analyticsApi.getTrends(),
      ])
      setOverview(ov)
      setSubjectsData(sub)
      setChaptersData(ch)
      setConceptsData(mc)
      setTrendsData(tr)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to load analytics data.')
    } finally {
      setInitialLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadBaseDashboard()
  }, [loadBaseDashboard])

  const handleSelectSubject = async (subject: string | null) => {
    setSelectedSubject(subject)
    setSelectedChapter(null)
    setErrorMsg(null)
    setChaptersLoading(true)
    setConceptsLoading(true)
    setTrendsLoading(true)
    try {
      const [ch, mc, tr] = await Promise.all([
        analyticsApi.getChapters(subject ?? undefined),
        analyticsApi.getConcepts(undefined, subject ?? undefined),
        analyticsApi.getTrends(subject ?? undefined),
      ])
      setChaptersData(ch)
      setConceptsData(mc)
      setTrendsData(tr)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to filter by subject.')
    } finally {
      setChaptersLoading(false)
      setConceptsLoading(false)
      setTrendsLoading(false)
    }
  }

  const handleSelectChapter = async (chapter: string | null) => {
    setSelectedChapter(chapter)
    setErrorMsg(null)
    setConceptsLoading(true)
    try {
      const mc = await analyticsApi.getConcepts(chapter ?? undefined, selectedSubject ?? undefined)
      setConceptsData(mc)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to load chapter micro-concepts.')
    } finally {
      setConceptsLoading(false)
    }
  }

  if (authLoading) {
    return (
      <main className="page" style={{ maxWidth: 440, margin: '48px auto', textAlign: 'center' }}>
        <p className="subtitle">Checking session...</p>
      </main>
    )
  }

  if (!session) {
    return <AuthScreen />
  }

  return (
    <main className="page">
      <header className="header">
        <div>
          <h1>SEPP Student Platform MVP</h1>
          <p className="subtitle">
            {activeTab === 'analytics'
              ? 'Historical question breakdown & syllabus distribution'
              : 'Verified question practice & automated grading'}
            {import.meta.env.DEV ? ` (${API_BASE_URL})` : ''}
          </p>
        </div>
        <div className="header-controls">
          <div className="tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'analytics'}
              className={`tab-btn ${activeTab === 'analytics' ? 'active' : ''}`}
              onClick={() => switchTab('analytics')}
            >
              Trend Analytics
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'mock-test'}
              className={`tab-btn ${activeTab === 'mock-test' ? 'active' : ''}`}
              onClick={() => switchTab('mock-test')}
            >
              Mock Test
            </button>
          </div>
          {activeTab === 'analytics' && overview && (
            <span
              className={`badge ${overview.trends_available ? 'badge-ok' : 'badge-warn'}`}
            >
              {overview.available_years.length > 0
                ? `Years: ${overview.available_years.join(', ')}`
                : 'No ingested years'}
            </span>
          )}
          {activeTab === 'analytics' && (
            <button
              type="button"
              className="btn"
              onClick={() => void loadBaseDashboard()}
              disabled={initialLoading}
            >
              {initialLoading ? 'Loading...' : 'Refresh'}
            </button>
          )}
          <span className="badge" title={session.user.email ?? 'Signed in'}>
            {session.user.email ?? 'Student'}
          </span>
          <button
            type="button"
            className="btn"
            onClick={() => void supabase.auth.signOut()}
          >
            Logout
          </button>
        </div>
      </header>

      {activeTab === 'mock-test' ? (
        <MockTestView />
      ) : (
        <>

      {errorMsg && (
        <div className="notice notice-error" role="alert">
          <span>Unable to reach Analytics API: {errorMsg}</span>
          <button type="button" className="btn" onClick={() => void loadBaseDashboard()}>
            Retry
          </button>
        </div>
      )}

      {/* Overview Cards */}
      <section className="cards-grid" aria-label="Dataset Overview">
        <div className="card">
          <div className="metric-label">Total Questions</div>
          <div className="metric-value" data-testid="overview-questions">
            {initialLoading ? '—' : overview?.total_questions ?? 0}
          </div>
          <div className="metric-meta">
            {overview
              ? `${overview.total_papers} paper(s) • ${overview.total_marks} marks`
              : 'Loading summary'}
          </div>
        </div>

        <div className="card">
          <div className="metric-label">Subjects</div>
          <div className="metric-value" data-testid="overview-subjects">
            {initialLoading ? '—' : overview?.total_subjects ?? 0}
          </div>
          <div className="metric-meta">
            {overview
              ? `${overview.catalog_subjects} in syllabus catalog`
              : 'Loading subjects'}
          </div>
        </div>

        <div className="card">
          <div className="metric-label">Chapters</div>
          <div className="metric-value" data-testid="overview-chapters">
            {initialLoading ? '—' : overview?.total_chapters ?? 0}
          </div>
          <div className="metric-meta">
            {overview
              ? `${overview.catalog_chapters} in syllabus catalog`
              : 'Loading chapters'}
          </div>
        </div>

        <div className="card">
          <div className="metric-label">Micro-Concepts</div>
          <div className="metric-value" data-testid="overview-concepts">
            {initialLoading ? '—' : overview?.total_micro_concepts ?? 0}
          </div>
          <div className="metric-meta">
            {overview
              ? `${overview.catalog_micro_concepts} in syllabus catalog`
              : 'Loading micro-concepts'}
          </div>
        </div>
      </section>

      {/* Interactive Drilldown: Subject -> Chapter -> Micro-Concept */}
      <section className="explorer-grid" aria-label="Distribution Explorer">
        {/* Column 1: Subjects */}
        <div className="panel">
          <div className="panel-header">
            <h2>1. Subjects</h2>
            {selectedSubject && (
              <button
                type="button"
                className="btn-link"
                onClick={() => void handleSelectSubject(null)}
              >
                All Subjects
              </button>
            )}
          </div>
          <p className="panel-sub">Select a subject to inspect its chapters.</p>

          {initialLoading ? (
            <div className="notice">Loading subjects...</div>
          ) : !subjectsData || subjectsData.subjects.length === 0 ? (
            <div className="notice">No subjects found in database.</div>
          ) : (
            <div className="item-list">
              {subjectsData.subjects.map((item) => {
                const isSelected = selectedSubject === item.subject
                return (
                  <button
                    key={item.subject}
                    type="button"
                    className={`item-btn ${isSelected ? 'selected' : ''}`}
                    onClick={() =>
                      void handleSelectSubject(isSelected ? null : item.subject)
                    }
                  >
                    <div className="item-top">
                      <span>{item.subject}</span>
                      <span className="item-count">
                        {item.questions} q ({pct(item.question_share)})
                      </span>
                    </div>
                    <div className="bar-track">
                      <div
                        className="bar-fill"
                        style={{ width: `${Math.max(item.questions > 0 ? 4 : 0, item.question_share * 100)}%` }}
                      />
                    </div>
                    <div className="item-meta">
                      {item.active_chapters}/{item.catalog_chapters} chapters active •{' '}
                      {item.active_micro_concepts} concepts
                    </div>
                  </button>
                )
              })}
            </div>
          )}
        </div>

        {/* Column 2: Chapters */}
        <div className="panel">
          <div className="panel-header">
            <h2>2. Chapters</h2>
            {selectedSubject && <span className="badge">{selectedSubject}</span>}
          </div>
          <p className="panel-sub">
            {selectedSubject
              ? `Chapters with ingested questions in ${selectedSubject}.`
              : 'All chapters with ingested questions. Select a chapter to inspect micro-concepts.'}
          </p>

          {initialLoading || chaptersLoading ? (
            <div className="notice">Loading chapters...</div>
          ) : !chaptersData || chaptersData.chapters.length === 0 ? (
            <div className="notice">
              {selectedSubject
                ? `No ingested questions found for ${selectedSubject} (${chaptersData?.catalog_chapters_count ?? 0} catalog chapters seeded).`
                : 'No chapter data available yet.'}
            </div>
          ) : (
            <div className="item-list">
              {chaptersData.chapters.map((ch) => {
                const isSelected = selectedChapter === ch.chapter
                return (
                  <button
                    key={ch.chapter}
                    type="button"
                    className={`item-btn ${isSelected ? 'selected' : ''}`}
                    onClick={() =>
                      void handleSelectChapter(isSelected ? null : ch.chapter)
                    }
                  >
                    <div className="item-top">
                      <span>{ch.chapter}</span>
                      <span className="item-count">
                        {ch.questions} q ({pct(ch.question_share)})
                      </span>
                    </div>
                    <div className="bar-track">
                      <div
                        className="bar-fill"
                        style={{ width: `${Math.max(4, ch.question_share * 100)}%` }}
                      />
                    </div>
                    <div className="item-meta">
                      {ch.marks} marks • {ch.micro_concepts_count} tagged concept(s)
                    </div>
                  </button>
                )
              })}
            </div>
          )}
        </div>

        {/* Column 3: Micro-Concepts */}
        <div className="panel">
          <div className="panel-header">
            <h2>3. Micro-Concepts</h2>
            {selectedChapter && (
              <button
                type="button"
                className="btn-link"
                onClick={() => void handleSelectChapter(null)}
              >
                Clear chapter
              </button>
            )}
          </div>
          <p className="panel-sub">
            {selectedChapter
              ? `Tagged micro-concepts in ${selectedChapter}`
              : selectedSubject
                ? `All tagged micro-concepts in ${selectedSubject}`
                : 'All tagged micro-concepts across dataset'}
          </p>

          {initialLoading || conceptsLoading ? (
            <div className="notice">Loading micro-concepts...</div>
          ) : !conceptsData || conceptsData.concepts.length === 0 ? (
            <div className="notice">
              No tagged micro-concepts found for the selected filter.
            </div>
          ) : (
            <div className="item-list">
              {conceptsData.concepts.map((mc) => (
                <div
                  key={`${mc.chapter ?? 'none'}-${mc.micro_concept}`}
                  className="item-card"
                >
                  <div className="item-top">
                    <span>{mc.micro_concept}</span>
                    <span className="item-count">
                      {mc.questions} q ({pct(mc.question_share)})
                    </span>
                  </div>
                  <div className="item-meta">
                    {mc.chapter ?? 'Unassigned chapter'} • Years:{' '}
                    {mc.years.length > 0 ? mc.years.join(', ') : 'N/A'}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </section>

      {/* Historical Year-wise Trends */}
      <section className="card" aria-label="Year-wise Historical Trends">
        <div className="panel-header">
          <h2>Year-Wise Topic Trends</h2>
          {trendsData && (
            <span className="badge">
              Window: {trendsData.rolling_window.start_year ?? '—'}–
              {trendsData.rolling_window.end_year ?? '—'} (
              {trendsData.rolling_window.window_size_years}y)
            </span>
          )}
        </div>

        {initialLoading || trendsLoading ? (
          <div className="notice">Checking historical trend availability...</div>
        ) : !trendsData ? (
          <div className="notice">Trend status unavailable.</div>
        ) : !trendsData.available ? (
          <div className="notice notice-warn" data-testid="insufficient-trends-notice">
            <strong>Historical trend data unavailable:</strong>{' '}
            {trendsData.reason ||
              `At least ${trendsData.minimum_years_required} distinct examination years are required.`}
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Chapter / Topic</th>
                  {(trendsData.trends?.years ?? trendsData.distinct_years_found).map((yr) => (
                    <th key={yr}>{yr}</th>
                  ))}
                  <th>Total</th>
                  <th>Delta</th>
                </tr>
              </thead>
              <tbody>
                {(trendsData.trends?.changes ?? trendsData.trends?.topics ?? []).map((row) => (
                  <tr key={row.topic}>
                    <td>{row.topic}</td>
                    {(trendsData.trends?.years ?? trendsData.distinct_years_found).map((yr, idx) => (
                      <td key={yr}>
                        {row.series?.[idx] ?? row.by_year?.[String(yr)]?.questions ?? 0}
                      </td>
                    ))}
                    <td>{row.questions ?? row.total_questions ?? 0}</td>
                    <td>{row.delta !== undefined ? (row.delta > 0 ? `+${row.delta}` : row.delta) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
        </>
      )}
    </main>
  )
}
