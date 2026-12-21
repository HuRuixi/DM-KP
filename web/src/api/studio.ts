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
