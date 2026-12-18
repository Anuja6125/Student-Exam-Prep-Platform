import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { mockTestApi } from '../api/mockTestClient'
import type {
  MockTestAnswerInput,
  MockTestAvailabilityResponse,
  MockTestResultResponse,
  MockTestSessionResponse,
} from '../types/mockTest'

interface DraftAnswer {
  selectedOptions: string[]
  numericalInput: string
}

function formatClock(totalSeconds: number): string {
  const clamped = Math.max(0, totalSeconds)
  const mins = Math.floor(clamped / 60)
  const secs = clamped % 60
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
}

export default function MockTestView() {
  const [availability, setAvailability] = useState<MockTestAvailabilityResponse | null>(null)
  const [loadingAvail, setLoadingAvail] = useState(true)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const [subject, setSubject] = useState('')
  const [chapter, setChapter] = useState<string>('ALL')
  const [questionCount, setQuestionCount] = useState<number>(5)
  const [starting, setStarting] = useState(false)

  const [session, setSession] = useState<MockTestSessionResponse | null>(null)
  const [currentIdx, setCurrentIdx] = useState(0)
  const [drafts, setDrafts] = useState<Record<string, DraftAnswer>>({})
  const [remainingSeconds, setRemainingSeconds] = useState<number>(0)
  const [submitting, setSubmitting] = useState(false)
  const [result, setResult] = useState<MockTestResultResponse | null>(null)
  const [failedAssets, setFailedAssets] = useState<Record<string, boolean>>({})

  const deadlineMsRef = useRef<number | null>(null)
  const submittedOnceRef = useRef(false)

  const loadAvailability = useCallback(async () => {
    setLoadingAvail(true)
    setErrorMsg(null)
    try {
      const data = await mockTestApi.getAvailable()
      setAvailability(data)
      if (data.subjects.length > 0) {
        const preferred =
          data.subjects.find((s) => s.eligible_questions > 0) ?? data.subjects[0]
        setSubject(preferred.subject)
        setChapter('ALL')
        if (preferred.eligible_questions > 0) {
          setQuestionCount(Math.min(5, preferred.eligible_questions))
        }
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to load mock test availability.')
    } finally {
      setLoadingAvail(false)
    }
  }, [])

  useEffect(() => {
    const match = window.location.hash.match(/^#mock-test\/results\/([0-9a-f-]+)$/i)
    if (!match) return
    mockTestApi
      .getResults(match[1])
      .then((res) => setResult(res))
      .catch(() => {})
  }, [])

  useEffect(() => {
    void loadAvailability()
  }, [loadAvailability])

  const selectedSubjectInfo = useMemo(
    () => availability?.subjects.find((s) => s.subject === subject) ?? null,
    [availability, subject],
  )

  const maxEligibleForFilter = useMemo(() => {
    if (!selectedSubjectInfo) return 0
    if (chapter === 'ALL') return selectedSubjectInfo.eligible_questions
    const ch = selectedSubjectInfo.chapters.find((c) => c.chapter === chapter)
    return ch?.eligible_questions ?? 0
  }, [selectedSubjectInfo, chapter])

  const handleSubjectChange = (nextSubject: string) => {
    setSubject(nextSubject)
    setChapter('ALL')
    const info = availability?.subjects.find((s) => s.subject === nextSubject)
    if (info && info.eligible_questions > 0) {
      setQuestionCount(Math.min(5, info.eligible_questions))
    } else {
      setQuestionCount(1)
    }
  }

  const handleChapterChange = (nextChapter: string) => {
    setChapter(nextChapter)
    if (!selectedSubjectInfo) return
    const eligible =
      nextChapter === 'ALL'
        ? selectedSubjectInfo.eligible_questions
        : selectedSubjectInfo.chapters.find((c) => c.chapter === nextChapter)?.eligible_questions ?? 0
    if (eligible > 0) {
      setQuestionCount((prev) => Math.min(Math.max(1, prev), eligible))
    } else {
      setQuestionCount(1)
    }
  }

  const handleStartTest = async () => {
    if (!subject) return
    setStarting(true)
    setErrorMsg(null)
    try {
      const generated = await mockTestApi.generateTest({
        subject,
        chapter: chapter === 'ALL' ? null : chapter,
        question_count: Math.max(1, questionCount),
      })
      const activeTest = await mockTestApi.getTest(generated.test_id)
      setSession(activeTest)
      setCurrentIdx(0)
      setDrafts({})
      setResult(null)
    if (window.location.hash.startsWith('#mock-test/results/')) {
      window.history.replaceState({ tab: 'mock-test' }, '', '#mock-test')
    }
      submittedOnceRef.current = false
      deadlineMsRef.current = Date.now() + activeTest.duration_seconds * 1000
      setRemainingSeconds(activeTest.duration_seconds)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not start mock test.')
    } finally {
      setStarting(false)
    }
  }

  const handleSubmitTest = useCallback(async () => {
    if (!session || submittedOnceRef.current) return
    submittedOnceRef.current = true
    setSubmitting(true)
    setErrorMsg(null)

    const payload: MockTestAnswerInput[] = session.questions.map((q) => {
      const d = drafts[q.question_id]
      if (!d) return { question_id: q.question_id }
      if (q.question_type === 'numerical') {
        return {
          question_id: q.question_id,
          numerical_answer: d.numericalInput.trim() === '' ? null : d.numericalInput.trim(),
        }
      }
      return {
        question_id: q.question_id,
        selected_options: d.selectedOptions,
      }
    })

    try {
      await mockTestApi.submitTest(session.test_id, payload)
      const fetchedResult = await mockTestApi.getResults(session.test_id)
      setResult(fetchedResult)
      window.history.replaceState({ tab: 'mock-test' }, '', `#mock-test/results/${fetchedResult.test_id}`)
      deadlineMsRef.current = null
    } catch (err) {
      submittedOnceRef.current = false
      setErrorMsg(err instanceof Error ? err.message : 'Submission failed.')
    } finally {
      setSubmitting(false)
    }
  }, [session, drafts])

  // Reliable deadline-based countdown timer active only during test-taking
  useEffect(() => {
    const match = window.location.hash.match(/^#mock-test\/results\/([0-9a-f-]+)$/i)
    if (!match) return
    mockTestApi
      .getResults(match[1])
      .then((res) => setResult(res))
      .catch(() => {})
  }, [])

  useEffect(() => {
    if (!session || result || deadlineMsRef.current === null) return

    const tick = () => {
      if (deadlineMsRef.current === null) return
      const secsLeft = Math.max(0, Math.ceil((deadlineMsRef.current - Date.now()) / 1000))
      setRemainingSeconds(secsLeft)
      if (secsLeft <= 0 && !submittedOnceRef.current) {
        void handleSubmitTest()
      }
    }

    tick()
    const id = window.setInterval(tick, 1000)
    return () => window.clearInterval(id)
  }, [session, result, handleSubmitTest])

  const updateOptionSelection = (qid: string, label: string, isMultiple: boolean) => {
    setDrafts((prev) => {
      const existing = prev[qid]?.selectedOptions ?? []
      let next: string[]
      if (isMultiple) {
        next = existing.includes(label)
          ? existing.filter((x) => x !== label)
          : [...existing, label]
      } else {
        next = [label]
      }
      return {
        ...prev,
        [qid]: { selectedOptions: next, numericalInput: prev[qid]?.numericalInput ?? '' },
      }
    })
  }

  const updateNumerical = (qid: string, val: string) => {
    setDrafts((prev) => ({
      ...prev,
      [qid]: { selectedOptions: prev[qid]?.selectedOptions ?? [], numericalInput: val },
    }))
  }

  const clearResponse = (qid: string) => {
    setDrafts((prev) => {
      const next = { ...prev }
      delete next[qid]
      return next
    })
  }

  const handleReset = () => {
    setSession(null)
    setResult(null)
    if (window.location.hash.startsWith('#mock-test/results/')) {
      window.history.replaceState({ tab: 'mock-test' }, '', '#mock-test')
    }
    setDrafts({})
    deadlineMsRef.current = null
    submittedOnceRef.current = false
    void loadAvailability()
  }

  if (errorMsg && !session) {
    return (
      <section className="card">
        <div className="notice notice-error" role="alert">
          <span>{errorMsg}</span>
          <button type="button" className="btn" onClick={() => setErrorMsg(null)}>
            Dismiss
          </button>
        </div>
      </section>
    )
  }

  // Screen 3: Results & Explanations
  if (session && result) {
    return (
      <section className="stack">
        <div className="panel-header">
          <div>
            <h2 style={{ margin: '0 0 4px' }}>
              Test Results — {result.subject}
              {result.chapter ? ` (${result.chapter})` : ' (All Chapters)'}
            </h2>
            <p className="subtitle">
              Submitted at {new Date(result.submitted_at).toLocaleString()}
              {result.already_submitted ? ' • Duplicate submission returned saved score' : ''}
            </p>
          </div>
          <button type="button" className="btn btn-primary" onClick={handleReset}>
            New Mock Test
          </button>
        </div>

        <div className="cards-grid">
          <div className="card">
            <div className="metric-label">Score</div>
            <div className="metric-value">
              {result.score} / {result.max_score}
            </div>
            <div className="metric-meta">Accuracy (attempted): {result.accuracy_percent}%</div>
          </div>
          <div className="card">
            <div className="metric-label">Attempted</div>
            <div className="metric-value">
              {result.attempted_count} / {result.total_questions}
            </div>
            <div className="metric-meta">Unanswered: {result.unanswered_count}</div>
          </div>
          <div className="card">
            <div className="metric-label">Correct</div>
            <div className="metric-value" style={{ color: '#065f46' }}>
              {result.correct_count}
            </div>
            <div className="metric-meta">Positive marks applied</div>
          </div>
          <div className="card">
            <div className="metric-label">Incorrect</div>
            <div className="metric-value" style={{ color: '#991b1b' }}>
              {result.incorrect_count}
            </div>
            <div className="metric-meta">Negative marks deducted</div>
          </div>
        </div>

        <div className="stack">
          {result.question_feedback.map((item) => (
            <div key={item.question_id} className="card">
              <div className="panel-header">
                <strong>
                  Question {item.question_number} ({item.chapter ?? item.subject})
                </strong>
                <span className={`badge status-${item.status}`}>
                  {item.status.toUpperCase()} ({item.marks_awarded >= 0 ? '+' : ''}
                  {item.marks_awarded})
                </span>
              </div>
              <p className="question-stem">{item.stem_markdown}</p>

              {item.options.length > 0 && (
                <ul className="review-options">
                  {item.options.map((opt) => (
                    <li key={opt.option_label}>
                      <strong>{opt.option_label}.</strong> {opt.option_text}
                    </li>
                  ))}
                </ul>
              )}

              <div className="feedback-meta">
                <span>
                  <strong>Your Answer:</strong> {item.student_response ?? 'Unanswered'}
                </span>
                <span>
                  <strong>Validated Answer:</strong> {item.correct_answer}
                </span>
              </div>

              <div className="notice" style={{ marginTop: 10 }}>
                <strong>Explanation:</strong>{' '}
                {item.explanation_markdown ? (
                  <span>
                    {item.explanation_markdown}
                    {item.explanation_provenance ? ` (${item.explanation_provenance})` : ''}
                  </span>
                ) : (
                  <span>No explanation stored for this question in the database.</span>
                )}
              </div>
            </div>
          ))}
        </div>
      </section>
    )
  }

  // Screen 2: Active Test Taking
  if (session) {
    const q = session.questions[currentIdx]
    const draft = drafts[q.question_id] ?? { selectedOptions: [], numericalInput: '' }
    const answeredCount = session.questions.filter((item) => {
      const d = drafts[item.question_id]
      if (!d) return false
      return item.question_type === 'numerical'
        ? d.numericalInput.trim() !== ''
        : d.selectedOptions.length > 0
    }).length

    return (
      <section className="stack">
        {session.notice && <div className="notice notice-warn">{session.notice}</div>}
        {errorMsg && (
          <div className="notice notice-error" role="alert">
            <span>{errorMsg}</span>
          </div>
        )}

        <div className="card test-topbar">
          <div>
            <strong>
              {session.subject}
              {session.chapter ? ` — ${session.chapter}` : ' — All Chapters'}
            </strong>
            <div className="subtitle">
              Answered {answeredCount} of {session.question_count} • Question {currentIdx + 1} of{' '}
              {session.question_count}
            </div>
          </div>
          <div className="header-controls">
            <span
              className={`badge ${remainingSeconds <= 60 ? 'badge-warn' : ''}`}
              data-testid="countdown-timer"
            >
              Time Left: {formatClock(remainingSeconds)}
            </span>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void handleSubmitTest()}
              disabled={submitting}
            >
              {submitting ? 'Submitting...' : 'Submit Test'}
            </button>
          </div>
        </div>

        <div className="test-layout">
          <div className="card stack">
            <div className="panel-header">
              <span>
                <strong>Q{q.question_number}</strong> • {q.chapter ?? q.subject}
              </span>
              <span className="badge">
                +{q.positive_marks} / -{q.negative_marks} marks
              </span>
            </div>

            {q.shared_context && (
              <div className="notice">
                {q.shared_context.title && <strong>{q.shared_context.title}: </strong>}
                {q.shared_context.body_markdown}
              </div>
            )}

            {q.assets && q.assets.length > 0 ? (
              <div style={{ marginBottom: 14 }}>
                {q.assets.map((asset) =>
                  failedAssets[asset.asset_id] ? (
                    <div key={asset.asset_id} className="error-banner" role="alert" style={{ marginBottom: 10 }}>
                      Question image could not be loaded (the temporary link may have expired). Please refresh or restart the test.
                    </div>
                  ) : (
                    <img
                      key={asset.asset_id}
                      src={asset.url}
                      alt={`Question ${q.question_number}`}
                      onError={() =>
                        setFailedAssets((prev) => ({ ...prev, [asset.asset_id]: true }))
                      }
                      style={{
                        maxWidth: '100%',
                        height: 'auto',
                        borderRadius: 6,
                        border: '1px solid #e2e8f0',
                        marginBottom: 10,
                      }}
                    />
                  ),
                )}
                <div className="item-list">
                  {(q.options.length > 0
                    ? q.options.map((o) => o.option_label)
                    : ['A', 'B', 'C', 'D']
                  ).map((label) => {
                    const checked = draft.selectedOptions.includes(label)
                    return (
                      <label
                        key={label}
                        className={`option-row ${checked ? 'selected' : ''}`}
                      >
                        <input
                          type="radio"
                          name={`q-${q.question_id}`}
                          checked={checked}
                          onChange={() => updateOptionSelection(q.question_id, label, false)}
                        />
                        <span>
                          <strong>{label}</strong>
                        </span>
                      </label>
                    )
                  })}
                </div>
              </div>
            ) : (
              <>
                <p className="question-stem">{q.stem_markdown}</p>

                {q.question_type === 'numerical' ? (
                  <div className="form-field">
                    <label htmlFor={`num-${q.question_id}`}>Numerical Answer:</label>
                    <input
                      id={`num-${q.question_id}`}
                      type="number"
                      step="any"
                      className="input"
                      placeholder="Enter numeric value"
                      value={draft.numericalInput}
                      onChange={(e) => updateNumerical(q.question_id, e.target.value)}
                    />
                  </div>
                ) : (
                  <div className="item-list">
                    {q.options.map((opt) => {
                      const isMultiple = q.question_type === 'mcq_multiple'
                      const checked = draft.selectedOptions.includes(opt.option_label)
                      return (
                        <label
                          key={opt.option_label}
                          className={`option-row ${checked ? 'selected' : ''}`}
                        >
                          <input
                            type={isMultiple ? 'checkbox' : 'radio'}
                            name={`q-${q.question_id}`}
                            checked={checked}
                            onChange={() =>
                              updateOptionSelection(q.question_id, opt.option_label, isMultiple)
                            }
                          />
                          <span>
                            <strong>{opt.option_label}.</strong> {opt.option_text}
                          </span>
                        </label>
                      )
                    })}
                  </div>
                )}
              </>
            )}

            <div className="test-nav">
              <div className="header-controls">
                <button
                  type="button"
                  className="btn"
                  disabled={currentIdx === 0}
                  onClick={() => setCurrentIdx((i) => Math.max(0, i - 1))}
                >
                  Previous
                </button>
                <button
                  type="button"
                  className="btn"
                  disabled={currentIdx >= session.questions.length - 1}
                  onClick={() =>
                    setCurrentIdx((i) => Math.min(session.questions.length - 1, i + 1))
                  }
                >
                  Next
                </button>
              </div>
              <button
                type="button"
                className="btn-link"
                onClick={() => clearResponse(q.question_id)}
              >
                Clear Response
              </button>
            </div>
          </div>

          <aside className="card">
            <h3 style={{ margin: '0 0 10px', fontSize: '0.95rem' }}>Questions</h3>
            <div className="q-pills">
              {session.questions.map((item, idx) => {
                const d = drafts[item.question_id]
                const isAns =
                  d &&
                  (item.question_type === 'numerical'
                    ? d.numericalInput.trim() !== ''
                    : d.selectedOptions.length > 0)
                return (
                  <button
                    key={item.question_id}
                    type="button"
                    className={`q-pill ${idx === currentIdx ? 'active' : ''} ${isAns ? 'answered' : ''}`}
                    onClick={() => setCurrentIdx(idx)}
                  >
                    {item.question_number}
                  </button>
                )
              })}
            </div>
          </aside>
        </div>
      </section>
    )
  }

  // Screen 1: Mock Test Setup
  return (
    <section className="stack">
      <div className="card">
        <div className="panel-header">
          <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Configure Practice Mock Test</h2>
          <button
            type="button"
            className="btn"
            onClick={() => void loadAvailability()}
            disabled={loadingAvail}
          >
            {loadingAvail ? 'Checking...' : 'Recheck Pool'}
          </button>
        </div>
        <p className="panel-sub">
          Only verified questions with validated answer keys are permitted in mock tests.
        </p>

        {loadingAvail ? (
          <div className="notice">Inspecting eligible question bank...</div>
        ) : !availability ? (
          <div className="notice">Unable to inspect question eligibility.</div>
        ) : (
          <div className="stack">
            <div
              className={`notice ${availability.eligible_questions === 0 ? 'notice-warn' : ''}`}
              data-testid="mock-availability-banner"
            >
              <strong>{availability.eligible_questions} eligible question(s)</strong> (out of{' '}
              {availability.total_questions_in_db} total in database). {availability.message}
            </div>

            {availability.eligible_questions === 0 &&
              Object.keys(availability.ineligibility_reasons).length > 0 && (
                <div className="notice">
                  <strong>Excluded reasons:</strong>{' '}
                  {Object.entries(availability.ineligibility_reasons)
                    .map(([k, v]) => `${k.replace(/_/g, ' ')}: ${v}`)
                    .join(' • ')}
                </div>
              )}

            <div className="form-grid">
              <div className="form-field">
                <label htmlFor="mock-subject">Subject</label>
                <select
                  id="mock-subject"
                  className="input"
                  value={subject}
                  onChange={(e) => handleSubjectChange(e.target.value)}
                  disabled={availability.subjects.length === 0}
                >
                  {availability.subjects.map((s) => (
                    <option key={s.subject} value={s.subject}>
                      {s.subject} ({s.eligible_questions} eligible / {s.total_questions} total)
                    </option>
                  ))}
                </select>
              </div>

              <div className="form-field">
                <label htmlFor="mock-chapter">Chapter</label>
                <select
                  id="mock-chapter"
                  className="input"
                  value={chapter}
                  onChange={(e) => handleChapterChange(e.target.value)}
                  disabled={!selectedSubjectInfo}
                >
                  <option value="ALL">
                    All chapters ({selectedSubjectInfo?.eligible_questions ?? 0} eligible)
                  </option>
                  {(selectedSubjectInfo?.chapters ?? []).map((c) => (
                    <option key={c.chapter} value={c.chapter}>
                      {c.chapter} ({c.eligible_questions} eligible / {c.total_questions} total)
                    </option>
                  ))}
                </select>
              </div>

              <div className="form-field">
                <label htmlFor="mock-count">Question Count</label>
                <input
                  id="mock-count"
                  type="number"
                  min={1}
                  max={Math.max(1, maxEligibleForFilter)}
                  className="input"
                  value={questionCount}
                  onChange={(e) => setQuestionCount(Math.max(1, Number(e.target.value) || 1))}
                />
              </div>
            </div>

            {errorMsg && (
              <div className="notice notice-error" role="alert">
                <span>{errorMsg}</span>
              </div>
            )}

            <div>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => void handleStartTest()}
                disabled={starting || maxEligibleForFilter === 0}
              >
                {starting ? 'Generating Test...' : 'Start Mock Test'}
              </button>
            </div>
          </div>
        )}
      </div>
    </section>
  )
}
