export interface ChapterAvailabilityItem {
  chapter: string
  eligible_questions: number
  total_questions: number
}

export interface SubjectAvailabilityItem {
  subject: string
  eligible_questions: number
  total_questions: number
  chapters: ChapterAvailabilityItem[]
}

export interface MockTestAvailabilityResponse {
  total_questions_in_db: number
  eligible_questions: number
  ineligible_questions: number
  ineligibility_reasons: Record<string, number>
  subjects: SubjectAvailabilityItem[]
  message: string
}

export interface MockTestGenerateRequest {
  subject: string
  chapter?: string | null
  question_count: number
}

export interface MockTestOptionPublic {
  option_label: string
  option_text: string
}

export interface MockTestSharedContextPublic {
  title: string | null
  body_markdown: string
  has_latex: boolean
}

export interface MockTestAssetPublic {
  asset_id: string
  role: string
  url: string
  display_order: number
}

export interface MockTestQuestionPublic {
  question_id: string
  question_number: number
  question_type: string
  subject: string
  chapter: string | null
  stem_markdown: string
  has_latex: boolean
  format_data: Record<string, unknown>
  shared_context: MockTestSharedContextPublic | null
  positive_marks: number
  negative_marks: number
  options: MockTestOptionPublic[]
  assets?: MockTestAssetPublic[]
}

export interface MockTestSessionResponse {
  test_id: string
  subject: string
  chapter: string | null
  requested_question_count: number
  question_count: number
  duration_seconds: number
  started_at: string
  submitted: boolean
  notice: string | null
  questions: MockTestQuestionPublic[]
}

export interface MockTestAnswerInput {
  question_id: string
  selected_options?: string[] | null
  numerical_answer?: number | string | null
}

export interface QuestionResultFeedback {
  question_id: string
  question_number: number
  question_type: string
  subject: string
  chapter: string | null
  stem_markdown: string
  options: MockTestOptionPublic[]
  status: 'correct' | 'incorrect' | 'unanswered'
  student_response: string | null
  correct_answer: string
  positive_marks: number
  negative_marks: number
  marks_awarded: number
  explanation_markdown: string | null
  explanation_provenance: string | null
}

export interface MockTestResultResponse {
  test_id: string
  subject: string
  chapter: string | null
  submitted_at: string
  already_submitted: boolean
  total_questions: number
  attempted_count: number
  correct_count: number
  incorrect_count: number
  unanswered_count: number
  score: number
  max_score: number
  accuracy_percent: number
  question_feedback: QuestionResultFeedback[]
}
