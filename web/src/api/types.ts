/* ==================== DM-KP 平台 API 类型定义（镜像 docs/PLATFORM_SPEC.md） ==================== */

export interface ExperimentalFeatures {
  phase_pacer_enabled: boolean
}

export interface PhasePacerPublicState {
  enabled: boolean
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
}

export interface HealthResponse {
  ok: boolean
  llm_configured: boolean
  model: string
  fake: boolean
  experimental_features?: ExperimentalFeatures
}

export interface LLMSettings {
  model_id: string
  base_url: string
  has_key: boolean
  key_masked: string
  fake: boolean
}

export interface LLMSettingsUpdate {
  model_id?: string
  base_url?: string
  api_key?: string
}

export interface RulesetInfo {
  id: string
  name: string
  gm_title: string
  description?: string
}

export interface Resource {
  current: number
  max: number
}

export interface CharacterSheet {
  name: string
  ruleset: string
  attributes: Record<string, number>
  skills: Record<string, number>
  resources: Record<string, Resource>
  derived: Record<string, number>
  inventory: string[]
  conditions: string[]
  notes: string
}

export interface Persona {
  name: string
  description: string
  sheet?: CharacterSheet | null
}

export type CharacterKind = 'pc' | 'companion' | 'npc' | 'any'
export type SessionPhase = 'idle' | 'awaiting_roll' | 'ended'
export type GateMode = 'soft' | 'strict'
export type PrepMode = 'structured' | 'open_world'
export type MemoryVisibility = 'public' | 'witnessed' | 'hearsay' | 'private' | 'ooc'
export type AssetCategory = 'weapon' | 'armor' | 'tool' | 'cyberware' | 'vehicle' | 'item' | 'document'

export interface ContextSectionMeta {
  key: string
  title: string
  role: 'system' | 'user'
  content: string
  chars: number
  priority: number
  truncated?: boolean
  redacted?: boolean
  source?: string
}

export interface ContextInspectionReport {
  total_chars: number
  estimated_tokens: number
  budget_chars: number
  sections: ContextSectionMeta[]
  warnings: string[]
  retrieved_wiki_titles: string[]
  retrieved_memory_count: number
  recent_message_count: number
  intent: string
  trimmed_sections: string[]
}

export interface ValidationIssueItem {
  category: 'check_request' | 'sheet_change' | 'state_change' | 'scene'
  severity: 'corrected' | 'rejected' | 'warning'
  message: string
  original?: unknown
  normalized?: unknown
}

export interface ValidationReport {
  issue_count: number
  corrected_count: number
  rejected_count: number
  warning_count: number
  valid_check_count: number
  valid_sheet_change_count: number
  valid_state_change_count: number
  issues: ValidationIssueItem[]
}

export interface MemoryEntryItem {
  id: string
  round_start: number
  round_end: number
  kind: 'summary' | 'fact' | 'event' | 'clue' | 'correction' | 'check'
  content: string
  entities: string[]
  keywords: string[]
  importance: number
  visibility?: MemoryVisibility
  witnesses?: string[]
  known_by?: string[]
  owner?: string
  source_note?: string
  created_at: string
}

/* ---------- 重要资产台账（ENH-001） ---------- */

export interface AssetChangeRecord {
  round: number
  field: string
  old_value: string
  new_value: string
  reason: string
  timestamp: string
}

export interface TrackedAsset {
  holder?: string
  holder_ref?: string
  owner_ref?: string
  asset_id: string
  name: string
  category: AssetCategory
  owner: string
  location: string
  status: string
  equipped: boolean
  aliases: string[]
  applicable_skills: string[]
  modifiers: Record<string, number>
  effect_key: string
  notes: string
  history: AssetChangeRecord[]
}


export interface CreateAssetRequest {
  holder?: string
  name: string
  category?: AssetCategory
  owner?: string
  location?: string
  status?: string
  equipped?: boolean
  aliases?: string[]
  applicable_skills?: string[]
  modifiers?: Record<string, number>
  effect_key?: string
  notes?: string
  reason?: string
}

export interface UpdateAssetRequest {
  holder?: string
  name?: string
  category?: AssetCategory
  owner?: string
  location?: string
  status?: string
  equipped?: boolean
  aliases?: string[]
  applicable_skills?: string[]
  modifiers?: Record<string, number>
  effect_key?: string
  notes?: string
  reason?: string
}

export interface SessionAssetsResponse {
  assets: TrackedAsset[]
  asset_seq?: number
  count: number
}

/* ---------- 统一游戏时钟与日程工程（FEAT-002） ---------- */

export interface ScheduledAppointment {
  id: string
  title: string
  due_minute: number
  location: string
  counterparty: string
  status: 'pending' | 'due' | 'completed' | 'missed' | 'cancelled'
  notes: string
}

export interface LongTermProject {
  id: string
  title: string
  required_minutes: number
  elapsed_minutes: number
  status: 'active' | 'paused' | 'completed'
  notes: string
}

export interface GameClock {
  start_date: string
  total_minutes: number
  default_turn_minutes: number
  appointments: ScheduledAppointment[]
  projects: LongTermProject[]
}

export interface GameClockSummary {
  start_date: string
  date: string
  time: string
  day_index: number
  total_minutes: number
  default_turn_minutes: number
  formatted: string
  upcoming_appointments?: (ScheduledAppointment & {
    due_formatted?: string
    minutes_until?: number
  })[]
  active_projects?: (LongTermProject & {
    progress_pct?: number
    remaining_minutes?: number
  })[]
  clock?: GameClock
}

export interface PatchGameClockRequest {
  advance_minutes?: number
  default_turn_minutes?: number
  start_date?: string
  total_minutes?: number
  add_appointment?: Partial<ScheduledAppointment> & { title: string; due_minute: number }
  update_appointment?: Partial<ScheduledAppointment> & { id: string }
  delete_appointment_id?: string
  add_project?: Partial<LongTermProject> & { title: string; required_minutes?: number }
  update_project?: Partial<LongTermProject> & { id: string }
  delete_project_id?: string
}

/* ---------- 个人终端与智能助理（FEAT-003） ---------- */

export interface TodoItem {
  id: string
  title: string
  detail: string
  priority: 'low' | 'normal' | 'high'
  done: boolean
  due_minute?: number | null
  created_at: string
}

export interface TerminalAssistantTurn {
  id: string
  question: string
  answer: string
  created_at: string
}

export interface TerminalDashboard {
  game_clock: GameClockSummary
  clock_brief?: string
  todos: TodoItem[]
  appointments: ScheduledAppointment[]
  projects: LongTermProject[]
  assets: TrackedAsset[]
  assistant_history: TerminalAssistantTurn[]
  scene?: SceneInfo
}

/* ---------- 规则模板与预算校验（FEAT-001） ---------- */

export interface RoleTemplateSummary {
  id: string
  name: string
  cn_name?: string
  role_ability?: string
  description?: string
  attributes?: Record<string, number>
  skills?: Record<string, number>
  attr_total?: number
  skill_total?: number
}

export interface BudgetValidationResult {
  valid: boolean
  mode?: string
  attr_total?: number
  attr_budget?: number | null
  skill_total?: number
  skill_budget_max?: number | null
  issues: string[]
  warnings: string[]
}

export interface ModifierBreakdownItem {
  source: string
  value: number
  effect_key?: string
  applied?: boolean
  note?: string
}

export interface PublicAdversaryClock {
  id: string
  display_name: string
  revealed: boolean
  name?: string
  goal?: string
  progress: number
  max_segments: number
  alertness_level: string
  status: 'active' | 'paused' | 'climax' | 'resolved'
  last_public_omen?: string
}

export interface AdversaryTickItem {
  clock_id: string
  display_name: string
  old_progress: number
  new_progress: number
  max_segments: number
  alertness_level: string
  crossed_milestone: boolean
  is_climax: boolean
  public_omen: string
}

export interface ObservableSnapshot {
  step: number
  tension_s: number
  involvement_x: number
  location: string
  mood: string
  note?: string
}

export interface SessionInspectorResponse {
  session_id: string
  gate_mode: GateMode
  phase: SessionPhase
  graph_trace: string[]
  context_report: ContextInspectionReport
  validation_report: Partial<ValidationReport>
  adversary_enabled?: boolean
  adversary_clocks?: PublicAdversaryClock[]
  trajectory_enabled?: boolean
  observable_trace?: ObservableSnapshot[]
  trajectory_strip?: string
  pacer_enabled?: boolean
  local_pacer_enabled?: boolean
  global_pacer_enabled?: boolean
  pacer?: PhasePacerPublicState
  pacer_prompt?: string
  memory_count: number
  recent_memories: MemoryEntryItem[]
}

export interface CharacterCard {
  id?: string
  name: string
  kind?: CharacterKind
  ruleset?: string
  aliases?: string[]
  species?: string
  status?: string
  description: string
  personality: string
  abilities?: string[]
  goals?: string[]
  affiliations?: string[]
  first_mes: string
  mes_example: string
  system_prompt: string
  post_history_instructions: string
  talkativeness: number
  depth_prompt: string
  tags: string[]
  sheet?: CharacterSheet | null
  source_format?: string
  updated_at?: string
}

export interface CheckRequest {
  id: string
  actor: string
  kind: 'skill' | 'attribute' | 'save' | 'attack' | 'sanity' | 'luck' | 'damage' | 'custom'
  target: string
  difficulty: 'regular' | 'hard' | 'extreme'
  dc?: number | null
  modifier: number
  advantage: 'none' | 'advantage' | 'disadvantage' | 'bonus' | 'penalty'
  dice?: string | null
  reason: string
}

export interface CheckResult {
  request: CheckRequest
  rolls: number[]
  total: number
  target_value?: number | null
  outcome: 'critical' | 'extreme' | 'hard' | 'success' | 'failure' | 'fumble'
  success: boolean
  detail: string
  applied: string[]
  modifier_breakdown?: ModifierBreakdownItem[]
}

export interface SceneInfo {
  location: string
  time: string
  mood: string
}

export type MessageKind = 'dm' | 'user' | 'character' | 'system'

export interface ChatMessage {
  id?: string
  name: string
  kind: MessageKind
  content: string
  timestamp: string
  meta?: Record<string, unknown>
}

export type SpeakerStrategy = 'natural' | 'list' | 'pooled'

/** 剥离 secrets 与 turn_snapshots 后的公开会话状态 */
export interface PublicSessionState {
  session_id: string
  title: string
  ruleset: string
  module_id: string
  scenario: string
  mode: '扮演' | '导演'
  persona: Persona
  characters: CharacterCard[]
  muted: string[]
  speaker_strategy: SpeakerStrategy
  variables: Record<string, unknown>
  round: number
  wiki_maintain_interval: number
  pending_wiki_notes: string[]
  summary: string
  summary_upto: number
  prep_done?: boolean
  prep_mode?: PrepMode
  phase?: SessionPhase
  gate_mode?: GateMode
  ended_reason?: string
  last_graph_trace?: string[]
  last_context_report?: Partial<ContextInspectionReport>
  last_validation_report?: Partial<ValidationReport>
  adversary_enabled?: boolean
  adversary_clocks?: PublicAdversaryClock[]
  last_adversary_ticks?: AdversaryTickItem[]
  trajectory_enabled?: boolean
  observable_trace?: ObservableSnapshot[]
  pacer_enabled?: boolean
  pacer_state?: Partial<PhasePacerPublicState>
  assets?: TrackedAsset[]
  asset_seq?: number
  game_clock?: GameClock
  terminal?: {
    todos: TodoItem[]
    assistant_history: TerminalAssistantTurn[]
  }
  scene: SceneInfo
  pending_checks: CheckRequest[]
  auto_roll: boolean
  suggested_actions: string[]
}

export interface SessionSummary {
  id?: string
  session_id?: string
  title: string
  ruleset?: string
  module_id?: string
  round?: number
  character_count?: number
  message_count?: number
  updated_at?: string
  scene?: SceneInfo
  persona_name?: string
}

export interface ModuleSummary {
  id: string
  title: string
  ruleset: string
  tagline: string
  persona_name?: string
  companion_count?: number
}

export interface ModuleDetail {
  id: string
  title: string
  ruleset: string
  tagline: string
  scenario: string
  opening_hook?: string
  persona: Persona
  companions: CharacterCard[]
  // 注意：前端绝不读取或展示 secrets
}

export interface PresetWikiSummary {
  id: string
  title: string
  ruleset: string
  description: string
  page_count: number
  categories: string[]
  builtin?: boolean
}

export interface CreatePresetWikiRequest {
  id?: string
  title?: string
  ruleset?: string
  description?: string
  content?: string
  raw_json?: string
  work_id?: string
  use_llm?: boolean
}

export interface CreateSessionRequest {
  title: string
  ruleset: string
  module_id?: string
  preset_wiki_id?: string
  scenario: string
  secrets?: string
  persona: Persona
  persona_character_id?: string
  save_persona_to_library?: boolean
  companions?: (string | CharacterCard)[]
  speaker_strategy?: SpeakerStrategy
  gate_mode?: GateMode
  prep_mode?: PrepMode
  adversary_enabled?: boolean
  trajectory_enabled?: boolean
  pacer_enabled?: boolean
  auto_roll?: boolean
  seed_wiki?: boolean
  import_work_id?: string
}

export interface CreateSessionResponse {
  state: PublicSessionState
  session_id: string
}

export interface SessionDetailResponse {
  state: PublicSessionState
  messages: ChatMessage[]
}

export interface SessionPatchRequest {
  title?: string
  speaker_strategy?: SpeakerStrategy
  gate_mode?: GateMode
  prep_mode?: PrepMode
  adversary_enabled?: boolean
  trajectory_enabled?: boolean
  pacer_enabled?: boolean
  auto_roll?: boolean
  muted?: string[]
  wiki_maintain_interval?: number
  persona?: Persona
  scene?: SceneInfo
}

export type TurnAction =
  | { type: 'start'; force?: boolean }
  | { type: 'say'; text: string }
  | { type: 'correct'; text: string }
  | { type: 'dismiss_checks' }
  | { type: 'continue' }
  | { type: 'roll'; check_ids?: string[] }
  | { type: 'regenerate' }
  | { type: 'speak'; character: string }
  | { type: 'reopen' }

export type SSEEvent =
  | { type: 'message_start'; id: string; name: string; kind: MessageKind }
  | { type: 'token'; id: string; text: string }
  | { type: 'message'; message: ChatMessage }
  | { type: 'check_result'; result: CheckResult }
  | { type: 'check_required'; checks: CheckRequest[] }
  | { type: 'gate_blocked'; code: string; action: string; phase: SessionPhase; gate_mode?: GateMode; message: string }
  | { type: 'gate_notice'; code: string; phase: SessionPhase; gate_mode?: GateMode; message: string }
  | { type: 'context_inspected'; report: ContextInspectionReport }
  | { type: 'validation_report'; report: ValidationReport }
  | { type: 'adversary_tick'; ticks: AdversaryTickItem[] }
  | { type: 'progress'; text: string }
  | { type: 'state'; state: PublicSessionState }
  | { type: 'wiki_updated'; changed: number; deleted: number }
  | { type: 'error'; message: string }
  | { type: 'done' }

export interface UnifiedCharacterImportResponse {
  imported: CharacterCard[]
  count: number
  detected_format: string
  warnings: string[]
  saved: boolean
}

export interface UndoResponse {
  ok: boolean
  state: PublicSessionState
  messages: ChatMessage[]
}

export interface DiceRollResponse {
  total: number
  detail: string
  message?: ChatMessage
}

export interface WikiPage {
  page_id: string
  title: string
  category: string
  infobox: Record<string, unknown>
  content: string
  links: string[]
  updated_at: string
}

export interface WikiResponse {
  title: string
  pages: WikiPage[]
  index_markdown?: string
  version: number
}

export interface WikiMaintainResponse {
  changed: number
  deleted: number
  version: number
}

export interface WikiExportResponse {
  work_id: string
  title: string
}
