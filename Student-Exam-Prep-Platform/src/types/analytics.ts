export interface RollingWindowBounds {
  window_size_years: number
  start_year: number | null
  end_year: number | null
  available_years_in_window: number[]
}

export interface AnalyticsOverviewResponse {
  status: 'success' | 'partial_single_year' | 'empty'
  total_papers: number
  total_questions: number
  total_marks: number
  total_subjects: number
  catalog_subjects: number
  total_chapters: number
  catalog_chapters: number
  total_micro_concepts: number
  catalog_micro_concepts: number
  available_years: number[]
  rolling_window: RollingWindowBounds
  trends_available: boolean
  trends_message: string | null
}

export interface SubjectBreakdownItem {
  subject: string
  questions: number
  marks: number
  question_share: number
  marks_share: number
  papers: number
  active_chapters: number
  catalog_chapters: number
  active_micro_concepts: number
}

export interface SubjectsDistributionResponse {
  status: 'success' | 'partial_single_year' | 'empty'
  total_questions: number
  total_marks: number
  subjects: SubjectBreakdownItem[]
}

export interface ChapterDistributionItem {
  chapter: string
  subject: string | null
  questions: number
  marks: number
  question_share: number
  marks_share: number
  papers: number
  micro_concepts_count: number
  question_types: Record<string, number>
}

export interface ChaptersDistributionResponse {
  status: 'success' | 'partial_single_year' | 'empty'
  subject: string | null
  total_questions: number
  total_marks: number
  total_papers: number
  catalog_chapters_count: number
  chapters: ChapterDistributionItem[]
}

export interface MicroConceptDistributionItem {
  micro_concept: string
  chapter: string | null
  subject: string | null
  questions: number
  question_share: number
  years: number[]
}

export interface MicroConceptsDistributionResponse {
  status: 'success' | 'partial_single_year' | 'empty'
  subject: string | null
  chapter: string | null
  total_questions: number
  total_concepts: number
  concepts: MicroConceptDistributionItem[]
}

export interface HistoricalTrendsResponse {
  status: 'success' | 'partial_single_year' | 'empty'
  exam_code: string | null
  subject: string | null
  available: boolean
  minimum_years_required: number
  distinct_years_found: number[]
  rolling_window: RollingWindowBounds
  reason: string | null
  trends: {
    years?: number[]
    changes?: Array<{
      topic: string
      questions?: number
      total_questions?: number
      first_year?: number
      first_count?: number
      last_year?: number
      last_count?: number
      delta?: number
      series?: number[]
      by_year?: Record<string, { questions?: number; share?: number }>
    }>
    topics?: Array<{
      topic: string
      questions?: number
      total_questions?: number
      first_year?: number
      last_year?: number
      delta?: number
      series?: number[]
      by_year?: Record<string, { questions?: number; share?: number }>
    }>
  } | null
}
