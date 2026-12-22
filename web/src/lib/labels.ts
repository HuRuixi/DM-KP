/* ==================== 中文标签与格式化工具 ==================== */

import type { CheckRequest, CheckResult, SpeakerStrategy } from '../api/types'

export const RULESET_LABELS: Record<string, string> = {
  coc7: 'CoC 7e',
  dnd5e: 'D&D 5e-lite',
  cpred: 'Cyberpunk RED',
  cpred2049: '赛博朋克 RED（2049）',
  freeform: '自由跑团',
}

export const GM_TITLES: Record<string, string> = {
  coc7: 'KP',
  dnd5e: 'DM',
  cpred: 'GM',
  cpred2049: 'GM',
  freeform: '主持人',
}

export const CHECK_KIND_LABELS: Record<CheckRequest['kind'], string> = {
  skill: '技能检定',
  attribute: '属性检定',
  save: '豁免检定',
  attack: '攻击检定',
  sanity: '理智检定',
  luck: '幸运检定',
  damage: '伤害掷骰',
  custom: '自定义掷骰',
}

export const DIFFICULTY_LABELS: Record<CheckRequest['difficulty'], string> = {
  regular: '常规',
  hard: '困难',
  extreme: '极难',
}

export const ADVANTAGE_LABELS: Record<CheckRequest['advantage'], string> = {
  none: '',
  advantage: '优势',
  disadvantage: '劣势',
  bonus: '奖励骰',
  penalty: '惩罚骰',
}

export const OUTCOME_LABELS: Record<CheckResult['outcome'], string> = {
  critical: '大成功',
  extreme: '极难成功',
  hard: '困难成功',
  success: '成功',
  failure: '失败',
  fumble: '大失败',
}

export const OUTCOME_BADGE_CLASS: Record<CheckResult['outcome'], string> = {
  critical: 'badge-gold',
  extreme: 'badge-success',
  hard: 'badge-success',
  success: 'badge-info',
  failure: 'badge-danger',
  fumble: 'badge-danger',
}

export const STRATEGY_LABELS: Record<SpeakerStrategy, string> = {
  natural: '自然发言（点名优先+积极性掷骰）',
  list: '顺序轮流',
  pooled: '随机圆桌',
}

export const WIKI_CATEGORIES = ['概况', '角色', '地点', '规则', '科技', '组织', '事件', '概念']

export function resourceFillClass(name: string): string {
  const key = name.toUpperCase()
  if (key.includes('HP') || key.includes('生命')) return 'resource-fill--hp'
  if (key.includes('MP') || key.includes('魔') || key.includes('法力')) return 'resource-fill--mp'
  if (key.includes('SAN') || key.includes('理智')) return 'resource-fill--san'
  if (key.includes('LUCK') || key.includes('幸运')) return 'resource-fill--luck'
  return 'resource-fill--default'
}

export function formatRuleset(id?: string): string {
  if (!id) return '自由跑团'
  return RULESET_LABELS[id] ?? id
}

export function formatGmTitle(ruleset?: string): string {
  if (!ruleset) return 'DM'
  return GM_TITLES[ruleset] ?? 'DM'
}

export function formatShortTime(iso?: string): string {
  if (!iso) return ''
  try {
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) return iso.slice(0, 16)
    const pad = (n: number) => String(n).padStart(2, '0')
    return `${d.getMonth() + 1}/${d.getDate()} ${pad(d.getHours())}:${pad(d.getMinutes())}`
  } catch {
    return ''
  }
}

export function formatCheckSummary(req: CheckRequest): string {
  const parts: string[] = []
  parts.push(CHECK_KIND_LABELS[req.kind] ?? req.kind)
  if (req.target) parts.push(`· ${req.target}`)
  if (req.difficulty && req.difficulty !== 'regular') {
    parts.push(`（${DIFFICULTY_LABELS[req.difficulty]}）`)
  }
  if (req.dc != null) parts.push(`DC ${req.dc}`)
  if (req.dice) parts.push(`[${req.dice}]`)
  if (req.modifier) parts.push(req.modifier > 0 ? `+${req.modifier}` : `${req.modifier}`)
  if (req.advantage && req.advantage !== 'none') {
    parts.push(ADVANTAGE_LABELS[req.advantage])
  }
  return parts.join(' ')
}
