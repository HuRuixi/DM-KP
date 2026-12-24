/* ==================== 写作工坊 Studio API 客户端 ==================== */

export class StudioApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.name = 'StudioApiError'
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  const isForm = init?.body instanceof FormData
  if (init?.body && !isForm && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const resp = await fetch(path, { ...init, headers })
  if (!resp.ok) {
    let message = `请求失败 (${resp.status})`
    try {
      const data = await resp.json()
      if (typeof data?.detail === 'string') message = data.detail
      else if (typeof data?.message === 'string') message = data.message
    } catch {
      const text = await resp.text().catch(() => '')
      if (text) message = text.slice(0, 240)
    }
    throw new StudioApiError(resp.status, message)
  }
  return (await resp.json()) as T
}

/* -------------------- 类型定义 -------------------- */

export interface WorkEntry {
  id: string
  title: string
  created_at: string
  updated_at: string
}

export interface WorksListResponse {
  works: WorkEntry[]
  active_id: string
}

export interface WorkDocument {
  work_id: string
  title: string
  document_text: string
  setting_text: string
  word_count: number
  paragraph_count: number
  updated_at: string
  wiki_version: number
  has_wiki: boolean
  doc_stale: boolean
  doc_change_mode: string
  setting_stale: boolean
  understanding?: string
  has_reference?: boolean
  reference_title?: string
  active_style?: string
  trajectory_enabled?: boolean
  pacer_enabled?: boolean
  local_pacer_enabled?: boolean
  pacer_manual_s?: number | null
}

export interface SnapshotItem {
  name: string
  size: number
  created_at: string
  is_auto: boolean
}

export interface StudioWikiPage {
  page_id: string
  title: string
  category: string
  infobox: Record<string, unknown>
  content: string
  links: string[]
  updated_at: string
}

export interface StudioWikiStats {
  pages: number
  rules: number
  characters: number
  locations: number
  version: number
}

export interface StudioWiki {
  exists: boolean
  title: string
  version: number
  pages: StudioWikiPage[]
  log: string[]
  stats: StudioWikiStats
  categories: string[]
  index_markdown: string
  markdown: string
  doc_stale: boolean
  doc_change_mode: string
  setting_stale: boolean
  understanding?: string
  has_reference?: boolean
  reference_title?: string
  active_style?: string
  trajectory_enabled?: boolean
  pacer_enabled?: boolean
  local_pacer_enabled?: boolean
  pacer_manual_s?: number | null
}

export interface LintIssue {
  page_title: string
  issue: string
  suggestion: string
}

export interface LintReport {
  issues: LintIssue[]
  summary: string
}

export interface Violation {
  type: string
  description: string
  severity: '严重' | '中等' | '轻微'
  suggestion: string
  related_entities: string[]
}

export interface ContinuationResult {
  text: string
  violations: Violation[]
  iterations: number
  is_valid: boolean
  appended?: boolean
  replaced?: boolean
  match_count?: number
  document_text?: string
}

export interface ImagePromptItem {
  prompt: string
  negative_prompt: string
  target_model: 'midjourney' | 'gpt-image'
  aspect_ratio: string
  style_notes: string
}

export interface RedteamIssue {
  aspect: string
  description: string
  suggestion: string
}

export interface EditorReview {
  editor_role: string
  aspect: string
  overall_assessment: string
  score: number
  strengths: string[]
  issues: RedteamIssue[]
}

export interface CouncilReport {
  overall_assessment: string
  overall_score: number
  key_strengths: string[]
  prioritized_issues: RedteamIssue[]
  revision_guidance: string
  editor_reviews: EditorReview[]
}

const enc = encodeURIComponent

/* -------------------- 作品管理 -------------------- */

export const listWorks = () => request<WorksListResponse>('/api/studio/works')

export const createWork = (title: string) =>
  request<{ work: WorkEntry; id: string; title: string; active_id: string }>('/api/studio/works', {
    method: 'POST',
    body: JSON.stringify({ title }),
  })

export const activateWork = (workId: string) =>
  request<{ ok: boolean; active_id: string }>(`/api/studio/works/${enc(workId)}/activate`, {
    method: 'POST',
  })

export const renameWork = (workId: string, title: string) =>
  request<{ ok: boolean; id: string; title: string }>(`/api/studio/works/${enc(workId)}`, {
    method: 'PATCH',
    body: JSON.stringify({ title }),
  })

export const deleteWork = (workId: string) =>
  request<{ ok: boolean; active_id: string }>(`/api/studio/works/${enc(workId)}`, {
    method: 'DELETE',
  })

/* -------------------- 主文本 / 设定文本 / .docx -------------------- */

export const getDocument = (workId: string) =>
  request<WorkDocument>(`/api/studio/works/${enc(workId)}/document`)

export const updateDocument = (
  workId: string,
  body: { document_text?: string; setting_text?: string; title?: string },
) =>
  request<WorkDocument>(`/api/studio/works/${enc(workId)}/document`, {
    method: 'PUT',
    body: JSON.stringify(body),
  })

export const uploadDocx = (workId: string, file: File, target: 'document' | 'setting') => {
  const form = new FormData()
  form.append('file', file)
  return request<{ ok: boolean; target: string; filename: string; text: string; document: WorkDocument }>(
    `/api/studio/works/${enc(workId)}/docx/upload?target=${target}`,
    {
      method: 'POST',
      body: form,
    },
  )
}

export const downloadDocxUrl = (workId: string, target: 'document' | 'setting') =>
  `/api/studio/works/${enc(workId)}/docx/download?target=${target}`

/* -------------------- 快照管理 -------------------- */

export const listSnapshots = (workId: string) =>
  request<{ snapshots: SnapshotItem[] }>(`/api/studio/works/${enc(workId)}/snapshots`)

export const createSnapshot = (workId: string, reason = 'manual') =>
  request<{ name: string; snapshots: SnapshotItem[] }>(
    `/api/studio/works/${enc(workId)}/snapshots`,
    {
      method: 'POST',
      body: JSON.stringify({ reason }),
    },
  )

export const restoreSnapshot = (workId: string, name: string) =>
  request<{ ok: boolean; name: string; document: WorkDocument }>(
    `/api/studio/works/${enc(workId)}/snapshots/${enc(name)}/restore`,
    { method: 'POST' },
  )

export const deleteSnapshot = (workId: string, name: string) =>
  request<{ ok: boolean; name: string }>(
    `/api/studio/works/${enc(workId)}/snapshots/${enc(name)}`,
    { method: 'DELETE' },
  )

/* -------------------- 世界 Wiki -------------------- */

export const getWiki = (workId: string) =>
  request<StudioWiki>(`/api/studio/works/${enc(workId)}/wiki`)

export const saveWikiMarkdown = (workId: string, markdown: string, title?: string) =>
  request<StudioWiki>(`/api/studio/works/${enc(workId)}/wiki/markdown`, {
    method: 'PUT',
    body: JSON.stringify({ markdown, title }),
  })

export const generateWiki = (workId: string, body: { source_text?: string; understanding?: string } = {}) =>
  request<{ wiki: StudioWiki; changed_count: number }>(
    `/api/studio/works/${enc(workId)}/wiki/generate`,
    { method: 'POST', body: JSON.stringify(body) },
  )

export const updateWikiFromDoc = (workId: string, forceText?: string) =>
  request<{ wiki: StudioWiki; changed: string[]; deleted: string[]; mode: string; message: string }>(
    `/api/studio/works/${enc(workId)}/wiki/update-from-doc`,
    { method: 'POST', body: JSON.stringify({ force_text: forceText }) },
  )

export const interveneWiki = (workId: string, settingText?: string) =>
  request<{ wiki: StudioWiki; changed: string[]; setting_text: string }>(
    `/api/studio/works/${enc(workId)}/wiki/intervene`,
    { method: 'POST', body: JSON.stringify({ setting_text: settingText }) },
  )

export const refineWiki = (workId: string, instruction: string) =>
  request<{ wiki: StudioWiki; changed: string[] }>(
    `/api/studio/works/${enc(workId)}/wiki/refine`,
    { method: 'POST', body: JSON.stringify({ instruction }) },
  )

export const lintWiki = (workId: string, full = false) =>
  request<LintReport>(`/api/studio/works/${enc(workId)}/wiki/lint`, {
    method: 'POST',
    body: JSON.stringify({ full }),
  })

export const fixWikiIssues = (workId: string, issues: LintIssue[]) =>
  request<{ wiki: StudioWiki; changed: string[]; deleted: string[] }>(
    `/api/studio/works/${enc(workId)}/wiki/fix`,
    { method: 'POST', body: JSON.stringify({ issues }) },
  )

export const createWikiPage = (
  workId: string,
  body: { title: string; category: string; infobox: Record<string, unknown>; content: string; links: string[] },
) =>
  request<{ page: StudioWikiPage; wiki_version: number }>(
    `/api/studio/works/${enc(workId)}/wiki/pages`,
    { method: 'POST', body: JSON.stringify(body) },
  )

export const updateWikiPage = (
  workId: string,
  pageId: string,
  body: Partial<{ title: string; category: string; infobox: Record<string, unknown>; content: string; links: string[] }>,
) =>
  request<{ page: StudioWikiPage; wiki_version: number }>(
    `/api/studio/works/${enc(workId)}/wiki/pages/${enc(pageId)}`,
    { method: 'PUT', body: JSON.stringify(body) },
  )

export const deleteWikiPage = (workId: string, pageId: string) =>
  request<{ ok: boolean; page_id: string; wiki_version: number }>(
    `/api/studio/works/${enc(workId)}/wiki/pages/${enc(pageId)}`,
    { method: 'DELETE' },
  )

/* -------------------- 写作工具 -------------------- */

export const runSettingFeedback = (workId: string, settingText?: string) =>
  request<{ feedback: string }>(`/api/studio/works/${enc(workId)}/tools/feedback`, {
    method: 'POST',
    body: JSON.stringify({ setting_text: settingText }),
  })

export const runContinue = (
  workId: string,
  body: { context?: string; temperature?: number; max_iterations?: number; append?: boolean },
) =>
  request<ContinuationResult>(`/api/studio/works/${enc(workId)}/tools/continue`, {
    method: 'POST',
    body: JSON.stringify(body),
  })

export const runOptimize = (
  workId: string,
  body: {
    selected_text: string
    use_document_context?: boolean
    temperature?: number
    max_iterations?: number
    replace?: boolean
  },
) =>
  request<ContinuationResult>(`/api/studio/works/${enc(workId)}/tools/optimize`, {
    method: 'POST',
    body: JSON.stringify(body),
  })

export const runImagePrompts = (
  workId: string,
  body: {
    text?: string
    image_type: '概念图' | '角色' | '场景' | '氛围板'
    target_model: 'midjourney' | 'gpt-image'
    count: number
  },
) =>
  request<{ prompts: ImagePromptItem[] }>(
    `/api/studio/works/${enc(workId)}/tools/image-prompts`,
    { method: 'POST', body: JSON.stringify(body) },
  )

export const runCouncil = (workId: string, text?: string) =>
  request<CouncilReport>(`/api/studio/works/${enc(workId)}/tools/council`, {
    method: 'POST',
    body: JSON.stringify({ text }),
  })

/* -------------------- 理解对齐 / 同人参考 / 二重身风格 -------------------- */

export interface ReferenceWork {
  title: string
  author: string
  genre: string
  summary: string
  characters: Array<Record<string, unknown>>
  world_rules: Array<Record<string, unknown>>
  tone: string
  sources: string[]
}

export interface WritingStyleSkill {
  author: string
  style_summary: string
  language_traits: string[]
  narrative_prefs: string[]
  sentence_rhythm: string
  tone: string
  vocabulary: string[]
  exemplar_snippets: string[]
  source_note: string
}

export interface ResearchBrief {
  topic: string
  search_queries: string[]
  facts: string[]
  real_world_prototypes: string[]
  sources: string[]
}

export interface PlotOutline {
  plot_direction: string
  style_notes: string
  scene_beats: string[]
  characters_involved: string[]
}

export interface RedteamIssue {
  aspect: string
  description: string
  suggestion: string
}

export interface RedteamReport {
  issues: RedteamIssue[]
  revision_plan: string
  user_feedback: string
}

export interface AdversaryClockItem {
  id?: string
  name: string
  public_alias?: string
  revealed?: boolean
  goal?: string
  secret_agenda?: string
  progress: number
  max_segments: number
  charge?: number
  alertness?: number
  initiative?: number
  cooldown?: number
  status: 'active' | 'paused' | 'climax' | 'resolved'
  escalation_effect?: string
  public_omens?: string[]
  last_public_omen?: string
}

export interface SimulationBeat {
  event: {
    description: string
    location: string
    participants: string[]
    effects: string[]
  }
  state_changes: Array<{ target: string; field: string; value: string; reason: string }>
  dramatic_score: number
  rationale: string
  adversary_move?: string
}

export interface SimulationResult {
  beats: SimulationBeat[]
  depth: number
  lines_explored: number
  lines_pruned: number
  adversary_clocks?: AdversaryClockItem[]
}

export interface CollabLanguageResult {
  research_brief: ResearchBrief
  plot_outline: PlotOutline
  draft_text: string
  violations: Violation[]
  iterations: number
  is_valid: boolean
}

export interface CoCreationTurn {
  turn_index: number
  user_prompt: string
  generated_text: string
  edited_text: string
  final_text: string
  is_edited: boolean
  violations: Violation[]
  created_at: string
  edited_at: string
}

export interface CoCreationSessionData {
  base_context: string
  turns: CoCreationTurn[]
  story_text: string
  turn_count: number
}

export const generateUnderstanding = (workId: string, source: 'document' | 'setting' = 'document') =>
  request<{ understanding: string }>(`/api/studio/works/${enc(workId)}/understanding`, {
    method: 'POST',
    body: JSON.stringify({ source }),
  })

export const saveUnderstanding = (workId: string, understanding: string) =>
  request<{ understanding: string }>(`/api/studio/works/${enc(workId)}/understanding`, {
    method: 'PUT',
    body: JSON.stringify({ understanding }),
  })

export const getReference = (workId: string) =>
  request<{ reference: ReferenceWork | null; context: string }>(
    `/api/studio/works/${enc(workId)}/reference`,
  )

export const retrieveReference = (workId: string, work_title: string, hint = '') =>
  request<{ reference: ReferenceWork; context: string }>(
    `/api/studio/works/${enc(workId)}/reference/retrieve`,
    { method: 'POST', body: JSON.stringify({ work_title, hint }) },
  )

export const extractReference = (workId: string, text: string) =>
  request<{ reference: ReferenceWork; context: string }>(
    `/api/studio/works/${enc(workId)}/reference/extract`,
    { method: 'POST', body: JSON.stringify({ text }) },
  )

export const deleteReference = (workId: string) =>
  request<{ ok: boolean }>(`/api/studio/works/${enc(workId)}/reference`, { method: 'DELETE' })

export const listStyles = () =>
  request<{ authors: string[]; styles: WritingStyleSkill[] }>('/api/studio/styles')

export const distillStyle = (
  workId: string,
  body: {
    author: string
    source: 'document' | 'selected' | 'custom'
    text?: string
    source_note?: string
    activate?: boolean
  },
) =>
  request<{ skill: WritingStyleSkill; active_style: string }>(
    `/api/studio/works/${enc(workId)}/styles/distill`,
    { method: 'POST', body: JSON.stringify(body) },
  )

export const setActiveStyle = (workId: string, author: string) =>
  request<{ active_style: string }>(`/api/studio/works/${enc(workId)}/style/active`, {
    method: 'PUT',
    body: JSON.stringify({ author }),
  })

export const deleteStyle = (author: string) =>
  request<{ ok: boolean }>(`/api/studio/styles/${enc(author)}`, { method: 'DELETE' })

/* -------------------- 协作流水线与世界推演 -------------------- */

export const getWorkAdversary = (workId: string) =>
  request<{ enabled: boolean; clocks: AdversaryClockItem[] }>(
    `/api/studio/works/${enc(workId)}/adversary`,
  )

export const updateWorkAdversary = (
  workId: string,
  body: { enabled?: boolean; clocks?: AdversaryClockItem[] },
) =>
  request<{ enabled: boolean; clocks: AdversaryClockItem[] }>(
    `/api/studio/works/${enc(workId)}/adversary`,
    { method: 'PUT', body: JSON.stringify(body) },
  )

export const seedWorkAdversary = (workId: string) =>
  request<{ enabled: boolean; added: number; clocks: AdversaryClockItem[] }>(
    `/api/studio/works/${enc(workId)}/adversary/seed`,
    { method: 'POST' },
  )

export const collabSimulate = (
  workId: string,
  body: {
    context?: string
    research_brief?: ResearchBrief
    user_background?: string
    depth?: number
    branching?: number
    beam?: number
    adversary_enabled?: boolean
    trajectory_enabled?: boolean
    pacer_enabled?: boolean
    sync_clocks?: boolean
  },
) =>
  request<{ simulation: SimulationResult; context_text: string }>(
    `/api/studio/works/${enc(workId)}/collab/simulate`,
    { method: 'POST', body: JSON.stringify(body) },
  )

export const collabResearch = (
  workId: string,
  body: { context?: string; user_queries?: string[] },
) =>
  request<{ research_brief: ResearchBrief }>(`/api/studio/works/${enc(workId)}/collab/research`, {
    method: 'POST',
    body: JSON.stringify(body),
  })

export const collabPlot = (
  workId: string,
  body: {
    context?: string
    research_brief: ResearchBrief
    user_background?: string
    mode?: 'continue' | 'rewrite'
    simulation?: string
  },
) =>
  request<{ plot_outline: PlotOutline }>(`/api/studio/works/${enc(workId)}/collab/plot`, {
    method: 'POST',
    body: JSON.stringify(body),
  })

export const collabLanguage = (
  workId: string,
  body: {
    context?: string
    research_brief: ResearchBrief
    plot_outline: PlotOutline
    user_plot_guidance?: string
    mode?: 'continue' | 'rewrite'
  },
) =>
  request<CollabLanguageResult>(`/api/studio/works/${enc(workId)}/collab/language`, {
    method: 'POST',
    body: JSON.stringify(body),
  })

export const collabRedteam = (
  workId: string,
  body: { context?: string; draft: string; user_feedback: string },
) =>
  request<{ redteam_report: RedteamReport }>(`/api/studio/works/${enc(workId)}/collab/redteam`, {
    method: 'POST',
    body: JSON.stringify(body),
  })

export const collabRevise = (
  workId: string,
  body: {
    context?: string
    draft: string
    redteam_report: RedteamReport
    user_feedback?: string
  },
) =>
  request<{ draft_text: string; violations: Violation[]; is_valid: boolean }>(
    `/api/studio/works/${enc(workId)}/collab/revise`,
    { method: 'POST', body: JSON.stringify(body) },
  )

export const collabAppend = (workId: string, text: string) =>
  request<WorkDocument>(`/api/studio/works/${enc(workId)}/collab/append`, {
    method: 'POST',
    body: JSON.stringify({ text }),
  })

/* -------------------- 低维状态延迟轨迹（Takens 观测） -------------------- */

export interface ObservableSnapshot {
  step: number
  tension_s: number
  involvement_x: number
  location: string
  mood: string
  note?: string
}

export interface StudioTrajectoryState {
  enabled: boolean
  source: 'document' | 'cocreation'
  segment_count: number
  snapshots: ObservableSnapshot[]
  strip: string
}

export const getWorkTrajectory = (
  workId: string,
  source: 'document' | 'cocreation' = 'document',
) =>
  request<StudioTrajectoryState>(
    `/api/studio/works/${enc(workId)}/trajectory?source=${source}`,
  )

export const updateWorkTrajectory = (workId: string, enabled: boolean) =>
  request<StudioTrajectoryState>(`/api/studio/works/${enc(workId)}/trajectory`, {
    method: 'PUT',
    body: JSON.stringify({ enabled }),
  })

/* -------------------- 相变节拍器（测试特性 Beta） -------------------- */

export interface StudioPacerState {
  enabled: boolean
  local_enabled: boolean
  global_enabled: boolean
  experimental?: boolean
  pressure_s: number
  auto_pressure_s: number
  regime: 'exploration' | 'bifurcation' | 'convergence'
  regime_label: string
  thresholds: [number, number]
  stagnant_steps: number
  stagnation_nudge: boolean
  manual_override: number | null
  last_delta: number
  updated_step: number
  source: 'document' | 'cocreation'
  segment_count: number
  prompt_preview: string
}

export const getWorkPacer = (
  workId: string,
  source: 'document' | 'cocreation' = 'document',
) =>
  request<StudioPacerState>(
    `/api/studio/works/${enc(workId)}/pacer?source=${source}`,
  )

export const updateWorkPacer = (
  workId: string,
  body: { enabled?: boolean; manual_s?: number; clear_manual?: boolean },
) =>
  request<StudioPacerState>(`/api/studio/works/${enc(workId)}/pacer`, {
    method: 'PUT',
    body: JSON.stringify(body),
  })

/* -------------------- 共创续写 -------------------- */

export const getCoCreation = (workId: string) =>
  request<CoCreationSessionData>(`/api/studio/works/${enc(workId)}/cocreation`)

export const resetCoCreation = (workId: string) =>
  request<CoCreationSessionData>(`/api/studio/works/${enc(workId)}/cocreation/reset`, {
    method: 'POST',
  })

export const runCoCreationTurn = (
  workId: string,
  body: { user_prompt: string; mode?: 'continue' | 'rewrite'; use_research?: boolean },
) =>
  request<{ turn: CoCreationTurn; session: CoCreationSessionData }>(
    `/api/studio/works/${enc(workId)}/cocreation/turn`,
    { method: 'POST', body: JSON.stringify(body) },
  )

export const editCoCreationTurn = (workId: string, turnIndex: number, edited_text: string) =>
  request<{ edited: boolean; session: CoCreationSessionData }>(
    `/api/studio/works/${enc(workId)}/cocreation/turns/${turnIndex}`,
    { method: 'PUT', body: JSON.stringify({ edited_text }) },
  )

export const regenerateCoCreationTurn = (
  workId: string,
  turnIndex: number,
  use_research = false,
) =>
  request<{ turn: CoCreationTurn; session: CoCreationSessionData }>(
    `/api/studio/works/${enc(workId)}/cocreation/turns/${turnIndex}/regenerate`,
    { method: 'POST', body: JSON.stringify({ use_research }) },
  )

export const applyCoCreation = (workId: string, clear_after = false) =>
  request<{ document: WorkDocument; session: CoCreationSessionData }>(
    `/api/studio/works/${enc(workId)}/cocreation/apply`,
    { method: 'POST', body: JSON.stringify({ clear_after }) },
  )
