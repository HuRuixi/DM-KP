import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  deleteCharacter,
  importCharactersFile,
  importCharactersFromSource,
  importCharactersUnified,
  listCharacters,
  listModules,
  listRulesets,
  listSessions,
  listWorksSafe,
  randomSheet,
  saveCharacter,
} from '../api/client'
import type {
  CharacterCard,
  CharacterKind,
  ModuleSummary,
  RulesetInfo,
  SessionSummary,
} from '../api/types'
import { SheetEditor } from '../components/SheetEditor'
import { formatRuleset } from '../lib/labels'

const KIND_LABELS: Record<CharacterKind, string> = {
  pc: '主角 PC',
  companion: 'AI 同伴',
  npc: 'NPC',
  any: '通用角色',
}

function emptyCharacter(): CharacterCard {
  return {
    name: '',
    kind: 'any',
    ruleset: '',
    species: '人类',
    status: '存活',
    description: '',
    personality: '',
    abilities: [],
    goals: [],
    affiliations: [],
    first_mes: '',
    mes_example: '',
    system_prompt: '',
    post_history_instructions: '',
    talkativeness: 0.5,
    depth_prompt: '',
    tags: [],
    sheet: null,
  }
}

export default function CardsPage() {
  const [cards, setCards] = useState<CharacterCard[]>([])
  const [rulesets, setRulesets] = useState<RulesetInfo[]>([])
  const [modules, setModules] = useState<ModuleSummary[]>([])
  const [sessions, setSessions] = useState<SessionSummary[]>([])
  const [works, setWorks] = useState<{ id: string; title: string }[]>([])

  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  // 筛选器
  const [filterKind, setFilterKind] = useState<string>('all')
  const [filterRuleset, setFilterRuleset] = useState<string>('all')
  const [searchQuery, setSearchQuery] = useState<string>('')

  // 编辑器
  const [editing, setEditing] = useState<CharacterCard | null>(null)
  const [originalName, setOriginalName] = useState<string | null>(null)
  const [tagsText, setTagsText] = useState('')
  const [goalsText, setGoalsText] = useState('')
  const [abilitiesText, setAbilitiesText] = useState('')
  const [affiliationsText, setAffiliationsText] = useState('')
  const [showSheet, setShowSheet] = useState(false)
  const [sheetRuleset, setSheetRuleset] = useState('coc7')

  // 统一导入弹窗
  const [importOpen, setImportOpen] = useState(false)
  const [importTab, setImportTab] = useState<'paste' | 'file' | 'source'>('paste')
  const [importFormat, setImportFormat] = useState('auto')
  const [importKind, setImportKind] = useState<CharacterKind>('any')
  const [importRuleset, setImportRuleset] = useState('')
  const [importGenerateSheet, setImportGenerateSheet] = useState(false)
  const [importUseLlm, setImportUseLlm] = useState(false)
  const [importSaveImmediately, setImportSaveImmediately] = useState(true)
  const [importText, setImportText] = useState('')
  const [importFile, setImportFile] = useState<File | null>(null)
  const [sourceType, setSourceType] = useState<'module' | 'session' | 'work'>('module')
  const [sourceId, setSourceId] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [charList, rsList, modList, sessList, workList] = await Promise.all([
        listCharacters(),
        listRulesets().catch(() => []),
        listModules().catch(() => []),
        listSessions().catch(() => []),
        listWorksSafe(),
      ])
      setCards(Array.isArray(charList) ? charList : [])
      setRulesets(Array.isArray(rsList) ? rsList : [])
      setModules(Array.isArray(modList) ? modList : [])
      setSessions(Array.isArray(sessList) ? sessList : [])
      setWorks(workList)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载统一角色库失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  useEffect(() => {
    if (sourceType === 'module') setSourceId(modules[0]?.id ?? '')
    else if (sourceType === 'session') setSourceId(sessions[0]?.session_id ?? sessions[0]?.id ?? '')
    else setSourceId(works[0]?.id ?? '')
  }, [sourceType, modules, sessions, works])

  const filteredCards = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return cards.filter((c) => {
      const cKind = c.kind ?? 'any'
      if (filterKind !== 'all' && cKind !== filterKind && cKind !== 'any') return false
      if (filterRuleset !== 'all') {
        const rs = (c.ruleset || c.sheet?.ruleset || '').toLowerCase()
        if (rs !== filterRuleset) return false
      }
      if (q) {
        const blob = `${c.name} ${c.description} ${c.personality} ${(c.tags ?? []).join(' ')}`.toLowerCase()
        if (!blob.includes(q)) return false
      }
      return true
    })
  }, [cards, filterKind, filterRuleset, searchQuery])

  const splitList = (raw: string) =>
    raw
      .split(/[,，、;/\n]+/)
      .map((s) => s.trim())
      .filter(Boolean)

  const openEditor = (card: CharacterCard, existingName: string | null) => {
    setEditing({
      ...emptyCharacter(),
      ...card,
      kind: card.kind ?? 'any',
      species: card.species || '人类',
      status: card.status || '存活',
    })
    setOriginalName(existingName)
    setTagsText((card.tags ?? []).join('、'))
    setGoalsText((card.goals ?? []).join('、'))
    setAbilitiesText((card.abilities ?? []).join('、'))
    setAffiliationsText((card.affiliations ?? []).join('、'))
    setShowSheet(Boolean(card.sheet))
    if (card.sheet?.ruleset) setSheetRuleset(card.sheet.ruleset)
    else if (card.ruleset) setSheetRuleset(card.ruleset)
    setNotice(null)
    setError(null)
  }

  const handleSave = async () => {
    if (!editing) return
    const trimmedName = editing.name.trim()
    if (!trimmedName) {
      setError('角色名不能为空')
      return
    }
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const payload: CharacterCard = {
        ...editing,
        name: trimmedName,
        ruleset: editing.sheet?.ruleset || editing.ruleset || '',
        tags: splitList(tagsText),
        goals: splitList(goalsText),
        abilities: splitList(abilitiesText),
        affiliations: splitList(affiliationsText),
      }
      await saveCharacter(originalName || trimmedName, payload)
      setEditing(null)
      setOriginalName(null)
      setNotice(`已保存角色「${trimmedName}」至统一角色库`)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存角色失败')
    } finally {
      setBusy(false)
    }
  }

  const handleDelete = async (name: string) => {
    if (!window.confirm(`确定从统一角色库删除「${name}」吗？`)) return
    setBusy(true)
    setError(null)
    try {
      await deleteCharacter(name)
      setCards((prev) => prev.filter((c) => c.name !== name))
      setNotice(`已删除「${name}」`)
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除角色失败')
    } finally {
      setBusy(false)
    }
  }

  const handleUnifiedImport = async () => {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      let res
      if (importTab === 'file') {
        if (!importFile) throw new Error('请先选择要导入的角色文件（.json / .png / .md / .txt）')
        res = await importCharactersFile({
          file: importFile,
          format: importFormat,
          ruleset: importRuleset,
          kind: importKind,
          save: importSaveImmediately,
          use_llm: importUseLlm,
          generate_sheet: importGenerateSheet,
        })
      } else if (importTab === 'source') {
        if (!sourceId) throw new Error('请选择有效的导入来源')
        res = await importCharactersFromSource({
          source_type: sourceType,
          source_id: sourceId,
          save: true,
        })
      } else {
        if (!importText.trim()) throw new Error('请输入要导入的角色内容')
        res = await importCharactersUnified({
          content: importText.trim(),
          format: importFormat,
          ruleset: importRuleset,
          kind: importKind,
          save: importSaveImmediately,
          use_llm: importUseLlm,
          generate_sheet: importGenerateSheet,
        })
      }

      setImportOpen(false)
      setImportText('')
      setImportFile(null)

      if (!res.saved && res.imported.length === 1) {
        openEditor(res.imported[0], null)
        setNotice(`已识别格式 [${res.detected_format}]，请审阅后保存入库。`)
      } else {
        const names = res.imported.map((c) => c.name).join('、')
        setNotice(`成功导入 ${res.count} 名角色（格式：${res.detected_format}）：${names}`)
        await load()
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '导入失败')
    } finally {
      setBusy(false)
    }
  }

  const handleGenerateSheet = async () => {
    if (!editing) return
    setBusy(true)
    setError(null)
    try {
      const sheet = await randomSheet(sheetRuleset, editing.name || '角色')
      setEditing({ ...editing, sheet, ruleset: sheetRuleset })
      setShowSheet(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : '生成角色表失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="page-container">
      <div className="page-header">
        <div>
          <div className="page-eyebrow">CHARACTERS // UNIFIED LIBRARY</div>
          <h1 className="page-title">统一角色库</h1>
          <p className="page-desc">
            集中管理玩家主角（PC）、AI 同伴与 NPC，支持 ST JSON/PNG、骰娘 .st 录卡串、跑团数值表、Markdown、世界 Wiki、设定直出锻造及跨模块批量导入。
          </p>
        </div>
        <div className="row-wrap">
          <button
            type="button"
            className="btn"
            onClick={() => {
              setImportTab('paste')
              setImportFormat('forge')
              setImportSaveImmediately(false)
              setImportOpen(true)
              setError(null)
            }}
          >
            ⚡ 设定直出锻造
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => {
              setImportTab('paste')
              setImportFormat('auto')
              setImportSaveImmediately(true)
              setImportOpen(true)
              setError(null)
            }}
          >
            📥 统一角色导入
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => openEditor(emptyCharacter(), null)}
          >
            + 新建角色
          </button>
        </div>
      </div>

      {/* 筛选栏 */}
      <div className="card row-wrap" style={{ marginBottom: 18, padding: '12px 16px', gap: 10 }}>
        <input
          className="input input-sm"
          style={{ flex: 2, minWidth: 180 }}
          placeholder="搜索角色姓名、设定、性格或标签..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
        />
        <select
          className="select input-sm"
          style={{ width: 150 }}
          value={filterKind}
          onChange={(e) => setFilterKind(e.target.value)}
        >
          <option value="all">全部定位</option>
          <option value="pc">主角 PC</option>
          <option value="companion">AI 同伴</option>
          <option value="npc">NPC</option>
        </select>
        <select
          className="select input-sm"
          style={{ width: 165 }}
          value={filterRuleset}
          onChange={(e) => setFilterRuleset(e.target.value)}
        >
          <option value="all">全部规则集</option>
          <option value="coc7">CoC 7e</option>
          <option value="dnd5e">D&amp;D 5e-lite</option>
          <option value="cpred">Cyberpunk RED</option>
          <option value="freeform">自由跑团</option>
        </select>
        <span className="badge mono">共 {filteredCards.length} / {cards.length} 人</span>
      </div>

      {error && (
        <div className="alert alert-error" style={{ marginBottom: 16 }}>
          {error}
        </div>
      )}
      {notice && (
        <div className="alert alert-success" style={{ marginBottom: 16 }}>
          {notice}
        </div>
      )}

      {loading ? (
        <div className="empty-state">
          <span className="spinner" style={{ width: 22, height: 22 }} />
          <div style={{ marginTop: 8 }}>读取统一角色库中...</div>
        </div>
      ) : filteredCards.length === 0 ? (
        <div className="empty-state">
          <div className="empty-state-title">没有匹配的角色</div>
          <p style={{ fontSize: 13 }}>
            点击右上角「📥 统一角色导入」可导入 ST JSON/PNG、骰娘 .st 属性串、Markdown 或直接从内置模组批量提取角色。
          </p>
        </div>
      ) : (
        <div className="grid-auto">
          {filteredCards.map((card) => {
            const cKind = (card.kind ?? 'any') as CharacterKind
            const cRs = card.sheet?.ruleset || card.ruleset || ''
            return (
              <div key={card.id || card.name} className="card stack" style={{ gap: 10 }}>
                <div className="row" style={{ justifyContent: 'space-between', alignItems: 'flex-start' }}>
                  <div>
                    <div className="row-wrap" style={{ gap: 6 }}>
                      <span style={{ fontSize: 16, fontWeight: 700 }}>{card.name}</span>
                      <span className="badge badge-accent">{KIND_LABELS[cKind] || '通用'}</span>
                    </div>
                    {card.personality && (
                      <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 2 }}>
                        {card.personality}
                      </div>
                    )}
                  </div>
                  <span className="badge mono" title="发言积极性">
                    {Math.round((card.talkativeness ?? 0.5) * 100)}%
                  </span>
                </div>

                {card.description && (
                  <div
                    style={{
                      fontSize: 12.5,
                      color: 'var(--text-secondary)',
                      display: '-webkit-box',
                      WebkitLineClamp: 3,
                      WebkitBoxOrient: 'vertical',
                      overflow: 'hidden',
                    }}
                  >
                    {card.description}
                  </div>
                )}

                <div className="row-wrap" style={{ gap: 5 }}>
                  {cRs && <span className="badge">{formatRuleset(cRs)}</span>}
                  {card.sheet && <span className="badge badge-info">含角色表</span>}
                  {card.species && card.species !== '人类' && <span className="badge">{card.species}</span>}
                  {(card.tags ?? []).map((t) => (
                    <span key={t} className="badge">
                      {t}
                    </span>
                  ))}
                </div>

                <div className="row" style={{ marginTop: 'auto', paddingTop: 8, borderTop: '1px solid var(--border-subtle)' }}>
                  <button
                    type="button"
                    className="btn btn-sm"
                    style={{ flex: 1 }}
                    onClick={() => openEditor(card, card.name)}
                  >
                    编辑 / 查表
                  </button>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    disabled={busy}
                    onClick={() => handleDelete(card.name)}
                  >
                    删除
                  </button>
                </div>
              </div>
            )
          })}
        </div>
      )}

      {/* 统一角色导入弹窗 */}
      {importOpen && (
        <div className="overlay" onClick={() => setImportOpen(false)}>
          <div className="modal" style={{ maxWidth: 680 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3 className="modal-title">📥 统一角色导入接口</h3>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setImportOpen(false)}>
                关闭
              </button>
            </div>
            <div className="modal-body stack" style={{ gap: 12 }}>
              <div className="tabs">
                <button
                  type="button"
                  className={`tab-btn${importTab === 'paste' ? ' active' : ''}`}
                  onClick={() => setImportTab('paste')}
                >
                  粘贴文本 / JSON / .st
                </button>
                <button
                  type="button"
                  className={`tab-btn${importTab === 'file' ? ' active' : ''}`}
                  onClick={() => setImportTab('file')}
                >
                  上传文件（含 ST .png 卡）
                </button>
                <button
                  type="button"
                  className={`tab-btn${importTab === 'source' ? ' active' : ''}`}
                  onClick={() => setImportTab('source')}
                >
                  从模组 / 存档 / 工坊提取
                </button>
              </div>

              {importTab !== 'source' ? (
                <>
                  <div className="grid-3" style={{ gap: 8 }}>
                    <div className="field">
                      <label className="field-label">解析格式</label>
                      <select
                        className="select input-sm"
                        value={importFormat}
                        onChange={(e) => setImportFormat(e.target.value)}
                      >
                        <option value="auto">自动识别（推荐）</option>
                        <option value="sillytavern">SillyTavern JSON / PNG</option>
                        <option value="st_dice">骰娘 .st 录卡属性串</option>
                        <option value="trpg_sheet">跑团数值表 JSON</option>
                        <option value="markdown">Markdown 人物卡</option>
                        <option value="wiki">世界 Wiki 角色页</option>
                        <option value="forge">⚡ LLM 设定直出锻造</option>
                      </select>
                    </div>
                    <div className="field">
                      <label className="field-label">角色定位</label>
                      <select
                        className="select input-sm"
                        value={importKind}
                        onChange={(e) => setImportKind(e.target.value as CharacterKind)}
                      >
                        <option value="any">通用（PC / 同伴均可）</option>
                        <option value="pc">主角 PC</option>
                        <option value="companion">AI 同伴</option>
                        <option value="npc">NPC</option>
                      </select>
                    </div>
                    <div className="field">
                      <label className="field-label">关联规则集（可选）</label>
                      <select
                        className="select input-sm"
                        value={importRuleset}
                        onChange={(e) => setImportRuleset(e.target.value)}
                      >
                        <option value="">自动推断</option>
                        <option value="coc7">CoC 7e</option>
                        <option value="dnd5e">D&amp;D 5e-lite</option>
                        <option value="cpred">Cyberpunk RED</option>
                        <option value="freeform">自由跑团</option>
                      </select>
                    </div>
                  </div>

                  {importTab === 'file' ? (
                    <div className="card stack" style={{ padding: 16, background: 'var(--bg-elevated)' }}>
                      <p className="field-hint" style={{ margin: 0 }}>
                        支持 SillyTavern 角色卡图片（<code>.png</code> 含 chara/ccv3 块）、单条或批量角色 <code>.json</code>、<code>.md</code>、<code>.txt</code>。
                      </p>
                      <input
                        type="file"
                        accept=".png,.json,.md,.txt"
                        onChange={(e) => setImportFile(e.target.files?.[0] ?? null)}
                      />
                    </div>
                  ) : (
                    <textarea
                      className="textarea mono"
                      style={{ minHeight: 210, fontSize: 12.5 }}
                      value={importText}
                      onChange={(e) => setImportText(e.target.value)}
                      placeholder={
                        importFormat === 'st_dice'
                          ? '示例：\n.st 周明远 STR50 CON55 SIZ60 DEX60 POW60 HP11/11 SAN60/99 侦查65 聆听50'
                          : importFormat === 'forge'
                            ? '输入一段自由文本人物设定，LLM 将自动锻造为完整角色卡...'
                            : '粘贴 ST V1/V2/V3 JSON、跑团角色表 JSON、批量角色数组、骰娘 `.st 姓名 属性...`、或 `# 角色名` Markdown...'
                      }
                    />
                  )}

                  <div className="row-wrap" style={{ gap: 14 }}>
                    <label className="checkbox-row" style={{ fontSize: 12.5 }}>
                      <input
                        type="checkbox"
                        checked={importSaveImmediately}
                        onChange={(e) => setImportSaveImmediately(e.target.checked)}
                      />
                      <span>直接保存入库（取消勾选则先打开编辑器审阅）</span>
                    </label>
                    {importRuleset && importRuleset !== 'freeform' && (
                      <label className="checkbox-row" style={{ fontSize: 12.5 }}>
                        <input
                          type="checkbox"
                          checked={importGenerateSheet}
                          onChange={(e) => setImportGenerateSheet(e.target.checked)}
                        />
                        <span>若无数值表则自动按 {formatRuleset(importRuleset)} 随机补表</span>
                      </label>
                    )}
                    {importFormat === 'auto' && (
                      <label className="checkbox-row" style={{ fontSize: 12.5 }}>
                        <input
                          type="checkbox"
                          checked={importUseLlm}
                          onChange={(e) => setImportUseLlm(e.target.checked)}
                        />
                        <span>纯自由文本时允许回退 LLM 锻造</span>
                      </label>
                    )}
                  </div>
                </>
              ) : (
                <div className="stack" style={{ gap: 12 }}>
                  <p className="field-hint" style={{ margin: 0 }}>
                    一键将内置模组中的预置主角与同伴、进行中跑团存档的角色、或写作工坊作品世界 Wiki 中的「角色」条目批量提取至统一角色库。
                  </p>
                  <div className="field">
                    <label className="field-label">选择来源类型</label>
                    <select
                      className="select"
                      value={sourceType}
                      onChange={(e) => setSourceType(e.target.value as 'module' | 'session' | 'work')}
                    >
                      <option value="module">内置开团模组（提取主角 + 同伴）</option>
                      <option value="session">已有跑团存档（提取主角 + 队伍）</option>
                      <option value="work">写作工坊作品（提取世界 Wiki 角色页）</option>
                    </select>
                  </div>
                  <div className="field">
                    <label className="field-label">选择具体项目</label>
                    <select
                      className="select"
                      value={sourceId}
                      onChange={(e) => setSourceId(e.target.value)}
                    >
                      {sourceType === 'module' &&
                        modules.map((m) => (
                          <option key={m.id} value={m.id}>
                            《{m.title}》 · {formatRuleset(m.ruleset)}
                          </option>
                        ))}
                      {sourceType === 'session' &&
                        sessions.map((s) => {
                          const sid = s.session_id ?? s.id ?? ''
                          return (
                            <option key={sid} value={sid}>
                              {s.title}
                            </option>
                          )
                        })}
                      {sourceType === 'work' &&
                        works.map((w) => (
                          <option key={w.id} value={w.id}>
                            {w.title}
                          </option>
                        ))}
                    </select>
                  </div>
                </div>
              )}
            </div>
            <div className="modal-footer">
              <button type="button" className="btn btn-ghost" onClick={() => setImportOpen(false)}>
                取消
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy}
                onClick={handleUnifiedImport}
              >
                {busy ? <span className="spinner" /> : null} 执行导入
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 角色编辑弹窗 */}
      {editing && (
        <div className="overlay" onClick={() => setEditing(null)}>
          <div className="modal" style={{ maxWidth: 820 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3 className="modal-title">
                {originalName ? `编辑角色：${originalName}` : '新建统一角色'}
              </h3>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditing(null)}>
                关闭
              </button>
            </div>
            <div className="modal-body stack" style={{ gap: 14 }}>
              <div className="grid-3">
                <div className="field">
                  <label className="field-label">角色名 *</label>
                  <input
                    className="input"
                    value={editing.name}
                    onChange={(e) => setEditing({ ...editing, name: e.target.value })}
                    placeholder="必填"
                  />
                </div>
                <div className="field">
                  <label className="field-label">角色定位</label>
                  <select
                    className="select"
                    value={editing.kind ?? 'any'}
                    onChange={(e) => setEditing({ ...editing, kind: e.target.value as CharacterKind })}
                  >
                    <option value="any">通用角色（PC / 同伴均可）</option>
                    <option value="pc">主角 PC</option>
                    <option value="companion">AI 同伴</option>
                    <option value="npc">NPC</option>
                  </select>
                </div>
                <div className="field">
                  <label className="field-label">
                    <span>同伴发言积极性</span>
                    <span className="mono">{Math.round((editing.talkativeness ?? 0.5) * 100)}%</span>
                  </label>
                  <input
                    type="range"
                    min={0}
                    max={1}
                    step={0.05}
                    value={editing.talkativeness ?? 0.5}
                    onChange={(e) =>
                      setEditing({ ...editing, talkativeness: Number(e.target.value) })
                    }
                    style={{ accentColor: 'var(--accent)', marginTop: 8 }}
                  />
                </div>
              </div>

              <div className="grid-3">
                <div className="field">
                  <label className="field-label">种族 / 身份</label>
                  <input
                    className="input"
                    value={editing.species ?? '人类'}
                    onChange={(e) => setEditing({ ...editing, species: e.target.value })}
                  />
                </div>
                <div className="field">
                  <label className="field-label">当前状态</label>
                  <select
                    className="select"
                    value={editing.status ?? '存活'}
                    onChange={(e) => setEditing({ ...editing, status: e.target.value })}
                  >
                    <option value="存活">存活</option>
                    <option value="失踪">失踪</option>
                    <option value="未知">未知</option>
                    <option value="死亡">死亡</option>
                  </select>
                </div>
                <div className="field">
                  <label className="field-label">所属组织 / 阵营</label>
                  <input
                    className="input"
                    value={affiliationsText}
                    onChange={(e) => setAffiliationsText(e.target.value)}
                    placeholder="顿号分隔"
                  />
                </div>
              </div>

              <div className="field">
                <label className="field-label">性格摘要</label>
                <input
                  className="input"
                  value={editing.personality}
                  onChange={(e) => setEditing({ ...editing, personality: e.target.value })}
                  placeholder="一句话概括性格特征"
                />
              </div>

              <div className="field">
                <label className="field-label">角色核心定义（外貌 / 背景 / 设定）</label>
                <textarea
                  className="textarea"
                  value={editing.description}
                  onChange={(e) => setEditing({ ...editing, description: e.target.value })}
                />
              </div>

              <div className="grid-2">
                <div className="field">
                  <label className="field-label">能力 / 特长摘要（写作与 Wiki 互通）</label>
                  <input
                    className="input"
                    value={abilitiesText}
                    onChange={(e) => setAbilitiesText(e.target.value)}
                    placeholder="如：开锁、急救、电子安防"
                  />
                </div>
                <div className="field">
                  <label className="field-label">动机 / 目标（goals）</label>
                  <input
                    className="input"
                    value={goalsText}
                    onChange={(e) => setGoalsText(e.target.value)}
                    placeholder="如：查明旧档真相、偿还中间人债务"
                  />
                </div>
              </div>

              <div className="field">
                <label className="field-label">开场白（first_mes，作为同伴登场首句）</label>
                <textarea
                  className="textarea"
                  style={{ minHeight: 62 }}
                  value={editing.first_mes}
                  onChange={(e) => setEditing({ ...editing, first_mes: e.target.value })}
                />
              </div>

              <div className="field">
                <label className="field-label">示例对话（mes_example，支持 {'{{char}}'}/{'{{user}}'}）</label>
                <textarea
                  className="textarea"
                  style={{ minHeight: 62 }}
                  value={editing.mes_example}
                  onChange={(e) => setEditing({ ...editing, mes_example: e.target.value })}
                />
              </div>

              <div className="grid-2">
                <div className="field">
                  <label className="field-label">角色注（depth_prompt）</label>
                  <input
                    className="input"
                    value={editing.depth_prompt}
                    onChange={(e) => setEditing({ ...editing, depth_prompt: e.target.value })}
                  />
                </div>
                <div className="field">
                  <label className="field-label">标签（逗号/顿号分隔）</label>
                  <input
                    className="input"
                    value={tagsText}
                    onChange={(e) => setTagsText(e.target.value)}
                    placeholder="如：CoC, 调查员, 医生"
                  />
                </div>
              </div>

              {/* 角色数值表（PC 与同伴通用） */}
              <div style={{ paddingTop: 10, borderTop: '1px solid var(--border-subtle)' }}>
                <div className="row-wrap" style={{ justifyContent: 'space-between', marginBottom: 10 }}>
                  <strong style={{ fontSize: 13 }}>跑团数值表（PC 主角或同伴检定/战斗用）</strong>
                  <div className="row">
                    <select
                      className="select input-sm"
                      style={{ width: 150 }}
                      value={sheetRuleset}
                      onChange={(e) => setSheetRuleset(e.target.value)}
                    >
                      {(rulesets.length > 0
                        ? rulesets
                        : [
                            { id: 'coc7', name: 'CoC 7e', gm_title: 'KP' },
                            { id: 'dnd5e', name: 'D&D 5e-lite', gm_title: 'DM' },
                            { id: 'cpred', name: '赛博朋克 RED（精简）', gm_title: 'GM' },
                            { id: 'cpred2049', name: '赛博朋克 RED（2049）', gm_title: 'GM' },
                            { id: 'freeform', name: '自由跑团', gm_title: '主持人' },
                          ]
                      ).map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.name}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={busy}
                      onClick={handleGenerateSheet}
                    >
                      🎲 随机生成角色表
                    </button>
                    {editing.sheet && (
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={() => {
                          setEditing({ ...editing, sheet: null })
                          setShowSheet(false)
                        }}
                      >
                        移除
                      </button>
                    )}
                  </div>
                </div>
                {showSheet && editing.sheet && (
                  <SheetEditor
                    sheet={editing.sheet}
                    onChange={(next) => setEditing({ ...editing, sheet: next })}
                  />
                )}
              </div>
            </div>
            <div className="modal-footer">
              <button type="button" className="btn btn-ghost" onClick={() => setEditing(null)}>
                取消
              </button>
              <button type="button" className="btn btn-primary" disabled={busy} onClick={handleSave}>
                {busy ? <span className="spinner" /> : null} 保存至统一角色库
              </button>
            </div>
          </div>
        </div>
      )}
    </main>
  )
}
