import { useCallback, useEffect, useState } from 'react'
import {
  deleteCard,
  forgeCardFromText,
  importCardFromText,
  listCards,
  listRulesets,
  randomSheet,
  saveCard,
} from '../api/client'
import type { CharacterCard, RulesetInfo } from '../api/types'
import { SheetEditor } from '../components/SheetEditor'

function emptyCard(): CharacterCard {
  return {
    name: '',
    description: '',
    personality: '',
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
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const [editing, setEditing] = useState<CharacterCard | null>(null)
  const [originalName, setOriginalName] = useState<string | null>(null)
  const [tagsText, setTagsText] = useState('')
  const [showSheet, setShowSheet] = useState(false)
  const [sheetRuleset, setSheetRuleset] = useState('coc7')

  const [toolMode, setToolMode] = useState<'none' | 'import' | 'forge'>('none')
  const [toolText, setToolText] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [cardList, rsList] = await Promise.all([
        listCards(),
        listRulesets().catch(() => []),
      ])
      setCards(Array.isArray(cardList) ? cardList : [])
      setRulesets(Array.isArray(rsList) ? rsList : [])
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载角色卡失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const openEditor = (card: CharacterCard, existingName: string | null) => {
    setEditing({ ...card })
    setOriginalName(existingName)
    setTagsText((card.tags ?? []).join('、'))
    setShowSheet(Boolean(card.sheet))
    if (card.sheet?.ruleset) setSheetRuleset(card.sheet.ruleset)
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
        tags: tagsText
          .split(/[,，、]/)
          .map((s) => s.trim())
          .filter(Boolean),
      }
      await saveCard(trimmedName, payload)
      if (originalName && originalName !== trimmedName) {
        await deleteCard(originalName).catch(() => {})
      }
      setEditing(null)
      setOriginalName(null)
      setNotice(`已保存角色卡「${trimmedName}」`)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存角色卡失败')
    } finally {
      setBusy(false)
    }
  }

  const handleDelete = async (name: string) => {
    if (!window.confirm(`确定删除角色卡「${name}」吗？`)) return
    setBusy(true)
    setError(null)
    try {
      await deleteCard(name)
      setCards((prev) => prev.filter((c) => c.name !== name))
      setNotice(`已删除「${name}」`)
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除角色卡失败')
    } finally {
      setBusy(false)
    }
  }

  const handleImportOrForge = async () => {
    if (!toolText.trim()) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const card =
        toolMode === 'import'
          ? await importCardFromText(toolText.trim())
          : await forgeCardFromText(toolText.trim())
      setToolMode('none')
      setToolText('')
      openEditor(card, null)
      setNotice(
        toolMode === 'import'
          ? '已解析 SillyTavern 角色卡，请审阅后保存入库。'
          : '设定直出锻造完成，请审阅后保存入库。',
      )
    } catch (err) {
      setError(err instanceof Error ? err.message : '解析失败')
    } finally {
      setBusy(false)
    }
  }

  const handleGenerateSheet = async () => {
    if (!editing) return
    setBusy(true)
    setError(null)
    try {
      const sheet = await randomSheet(sheetRuleset, editing.name || '同伴')
      setEditing({ ...editing, sheet })
      setShowSheet(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : '生成角色表失败')
    } finally {
      setBusy(false)
    }
  }

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    const reader = new FileReader()
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        setToolText(reader.result)
      }
    }
    reader.readAsText(file, 'utf-8')
  }

  return (
    <main className="page-container">
      <div className="page-header">
        <div>
          <div className="page-eyebrow">CARDS // COMPANION LIBRARY</div>
          <h1 className="page-title">角色卡库</h1>
          <p className="page-desc">
            管理 AI 同伴与 NPC 角色卡，支持 SillyTavern V1/V2/V3 JSON 导入与自由文本「⚡设定直出」锻造。
          </p>
        </div>
        <div className="row-wrap">
          <button
            type="button"
            className="btn"
            onClick={() => {
              setToolMode('forge')
              setToolText('')
              setError(null)
            }}
          >
            ⚡ 设定直出锻造
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => {
              setToolMode('import')
              setToolText('')
              setError(null)
            }}
          >
            📥 导入 ST JSON
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => openEditor(emptyCard(), null)}
          >
            + 新建角色卡
          </button>
        </div>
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
          <div style={{ marginTop: 8 }}>读取角色卡库中...</div>
        </div>
      ) : cards.length === 0 ? (
        <div className="empty-state">
          <div className="empty-state-title">角色卡库为空</div>
          <p style={{ fontSize: 13 }}>可点击上方新建、导入 SillyTavern 角色卡，或用「设定直出」快速锻造。</p>
        </div>
      ) : (
        <div className="grid-auto">
          {cards.map((card) => (
            <div key={card.name} className="card stack" style={{ gap: 10 }}>
              <div className="row" style={{ justifyContent: 'space-between', alignItems: 'flex-start' }}>
                <div>
                  <div style={{ fontSize: 16, fontWeight: 700 }}>{card.name}</div>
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
                {card.sheet && <span className="badge badge-info">含角色表</span>}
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
                  编辑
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
          ))}
        </div>
      )}

      {/* 导入 / 锻造弹窗 */}
      {toolMode !== 'none' && (
        <div className="overlay" onClick={() => setToolMode('none')}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3 className="modal-title">
                {toolMode === 'import' ? '📥 导入 SillyTavern 角色卡' : '⚡ 设定直出锻造角色卡'}
              </h3>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setToolMode('none')}>
                关闭
              </button>
            </div>
            <div className="modal-body stack">
              {toolMode === 'import' ? (
                <>
                  <p className="field-hint" style={{ margin: 0 }}>
                    支持 V1 平铺 / V2 / V3 / Pygmalion JSON 格式。导入后将进入编辑器供你审阅修改（scenario 自动忽略）。
                  </p>
                  <input type="file" accept=".json,.txt" onChange={handleFileUpload} />
                </>
              ) : (
                <p className="field-hint" style={{ margin: 0 }}>
                  输入一段自由文本人物设定（外貌、性格、过往、口癖等），LLM 将自动锻造为结构化角色卡。
                </p>
              )}
              <textarea
                className={`textarea${toolMode === 'import' ? ' mono' : ''}`}
                style={{ minHeight: 240, fontSize: 12.5 }}
                value={toolText}
                onChange={(e) => setToolText(e.target.value)}
                placeholder={
                  toolMode === 'import'
                    ? '粘贴角色卡 JSON 内容...'
                    : '例如：林晚，28岁旧书店店主，戴金丝眼镜，性格冷静克制但对神秘学古籍异常执着，说话常引用冷门诗句...'
                }
              />
            </div>
            <div className="modal-footer">
              <button type="button" className="btn btn-ghost" onClick={() => setToolMode('none')}>
                取消
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || !toolText.trim()}
                onClick={handleImportOrForge}
              >
                {busy ? <span className="spinner" /> : null}
                {toolMode === 'import' ? '解析并审阅' : '开始锻造'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 角色卡编辑弹窗 */}
      {editing && (
        <div className="overlay" onClick={() => setEditing(null)}>
          <div className="modal" style={{ maxWidth: 780 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3 className="modal-title">
                {originalName ? `编辑角色卡：${originalName}` : '新建角色卡'}
              </h3>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditing(null)}>
                关闭
              </button>
            </div>
            <div className="modal-body stack" style={{ gap: 14 }}>
              <div className="grid-2">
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
                  <label className="field-label">
                    <span>发言积极性</span>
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

              <div className="field">
                <label className="field-label">开场白（first_mes）</label>
                <textarea
                  className="textarea"
                  style={{ minHeight: 68 }}
                  value={editing.first_mes}
                  onChange={(e) => setEditing({ ...editing, first_mes: e.target.value })}
                />
              </div>

              <div className="field">
                <label className="field-label">示例对话（mes_example，支持 {'{{char}}'}/{'{{user}}'}）</label>
                <textarea
                  className="textarea"
                  style={{ minHeight: 68 }}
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

              <details>
                <summary style={{ cursor: 'pointer', fontSize: 12, color: 'var(--text-secondary)' }}>
                  高级提示词覆盖（system_prompt / post_history_instructions）
                </summary>
                <div className="stack" style={{ marginTop: 10 }}>
                  <div className="field">
                    <label className="field-label">角色级主提示词</label>
                    <textarea
                      className="textarea"
                      style={{ minHeight: 64 }}
                      value={editing.system_prompt}
                      onChange={(e) => setEditing({ ...editing, system_prompt: e.target.value })}
                    />
                  </div>
                  <div className="field">
                    <label className="field-label">史后指令</label>
                    <textarea
                      className="textarea"
                      style={{ minHeight: 64 }}
                      value={editing.post_history_instructions}
                      onChange={(e) =>
                        setEditing({ ...editing, post_history_instructions: e.target.value })
                      }
                    />
                  </div>
                </div>
              </details>

              {/* 可选角色表 */}
              <div style={{ paddingTop: 10, borderTop: '1px solid var(--border-subtle)' }}>
                <div className="row-wrap" style={{ justifyContent: 'space-between', marginBottom: 10 }}>
                  <strong style={{ fontSize: 13 }}>同伴数值表（可选）</strong>
                  <div className="row">
                    <select
                      className="select input-sm"
                      style={{ width: 130 }}
                      value={sheetRuleset}
                      onChange={(e) => setSheetRuleset(e.target.value)}
                    >
                      {(rulesets.length > 0
                        ? rulesets
                        : [
                            { id: 'coc7', name: 'CoC 7e', gm_title: 'KP' },
                            { id: 'dnd5e', name: 'D&D 5e-lite', gm_title: 'DM' },
                            { id: 'cpred', name: '赛博朋克 RED（精简）', gm_title: 'GM' },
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
                {busy ? <span className="spinner" /> : null} 保存角色卡
              </button>
            </div>
          </div>
        </div>
      )}
    </main>
  )
}
