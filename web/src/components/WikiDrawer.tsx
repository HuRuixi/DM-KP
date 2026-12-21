import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  exportSessionWikiToWork,
  getSessionWiki,
  importPresetWikiToSession,
  listPresetWikis,
  maintainSessionWiki,
  updateSessionWikiPage,
} from '../api/client'
import type { PresetWikiSummary, WikiPage, WikiResponse } from '../api/types'
import { WIKI_CATEGORIES } from '../lib/labels'
import { Markdown } from './Markdown'

interface WikiDrawerProps {
  sessionId: string
  sessionTitle: string
  open: boolean
  onClose: () => void
}

export function WikiDrawer({ sessionId, sessionTitle, open, onClose }: WikiDrawerProps) {
  const [wiki, setWiki] = useState<WikiResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const [categoryFilter, setCategoryFilter] = useState<string>('全部')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [editMode, setEditMode] = useState(false)
  const [draftTitle, setDraftTitle] = useState('')
  const [draftCategory, setDraftCategory] = useState('概念')
  const [draftContent, setDraftContent] = useState('')
  const [exportTitle, setExportTitle] = useState('')
  const [showExport, setShowExport] = useState(false)
  const [showImportPreset, setShowImportPreset] = useState(false)
  const [presetWikis, setPresetWikis] = useState<PresetWikiSummary[]>([])
  const [selectedPresetId, setSelectedPresetId] = useState('')
  const [importMode, setImportMode] = useState<'merge' | 'replace'>('merge')

  const loadWiki = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await getSessionWiki(sessionId)
      setWiki(data)
      if (!selectedId && data.pages.length > 0) {
        setSelectedId(data.pages[0].page_id)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '读取 Wiki 失败')
    } finally {
      setLoading(false)
    }
  }, [sessionId, selectedId])

  useEffect(() => {
    if (open) {
      loadWiki()
      listPresetWikis()
        .then((items) => {
          setPresetWikis(items)
          if (!selectedPresetId && items.length > 0) {
            setSelectedPresetId(items[0].id)
          }
        })
        .catch(() => {})
    }
  }, [open, loadWiki, selectedPresetId])

  const pages = useMemo(() => {
    const all = wiki?.pages ?? []
    if (categoryFilter === '全部') return all
    return all.filter((p) => p.category === categoryFilter)
  }, [wiki, categoryFilter])

  const selectedPage: WikiPage | null = useMemo(() => {
    if (!wiki) return null
    return wiki.pages.find((p) => p.page_id === selectedId) ?? pages[0] ?? null
  }, [wiki, selectedId, pages])

  const beginEdit = (page: WikiPage) => {
    setDraftTitle(page.title)
    setDraftCategory(page.category)
    setDraftContent(page.content)
    setEditMode(true)
    setNotice(null)
  }

  const handleSavePage = async () => {
    if (!selectedPage) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await updateSessionWikiPage(sessionId, selectedPage.page_id, {
        title: draftTitle,
        category: draftCategory,
        content: draftContent,
      })
      setEditMode(false)
      setNotice('页面已保存')
      await loadWiki()
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存页面失败')
    } finally {
      setBusy(false)
    }
  }

  const handleMaintain = async () => {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const res = await maintainSessionWiki(sessionId)
      setNotice(`Wiki 维护完成：变更 ${res.changed} 页，删除 ${res.deleted} 页（v${res.version}）`)
      await loadWiki()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Wiki 维护失败')
    } finally {
      setBusy(false)
    }
  }

  const handleExport = async () => {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const res = await exportSessionWikiToWork(sessionId, {
        title: exportTitle.trim() || `${sessionTitle}（跑团设定）`,
      })
      setShowExport(false)
      setNotice(`已沉淀至作品库：《${res.title}》`)
    } catch (err) {
      setError(err instanceof Error ? err.message : '导出至作品库失败')
    } finally {
      setBusy(false)
    }
  }

  const handleImportPreset = async () => {
    if (!selectedPresetId) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const res = await importPresetWikiToSession(sessionId, {
        preset_wiki_id: selectedPresetId,
        mode: importMode,
      })
      setShowImportPreset(false)
      setNotice(
        `已${res.mode === 'replace' ? '替换导入' : '合并导入'}预埋世界观：新增/写入 ${res.added} 页，共 ${res.total_pages} 页（v${res.version}）`,
      )
      await loadWiki()
    } catch (err) {
      setError(err instanceof Error ? err.message : '导入预埋 Wiki 失败')
    } finally {
      setBusy(false)
    }
  }

  if (!open) return null

  return (
    <div className="drawer-overlay" onClick={onClose}>
      <aside className="drawer" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div className="row" style={{ gap: 10 }}>
            <h2 className="modal-title">📚 世界 Wiki</h2>
            {wiki && (
              <span className="badge">
                {wiki.pages.length} 页 · v{wiki.version}
              </span>
            )}
          </div>
          <div className="row">
            <button
              type="button"
              className="btn btn-sm"
              disabled={busy}
              onClick={handleMaintain}
              title="将待处理的 DM 笔记与近期事件增量维护进 Wiki"
            >
              {busy ? <span className="spinner" /> : '🔄'} 增量维护
            </button>
            <button
              type="button"
              className="btn btn-sm"
              disabled={busy}
              onClick={() => {
                setShowImportPreset((v) => !v)
                setShowExport(false)
              }}
            >
              📥 导入预埋 Wiki
            </button>
            <button
              type="button"
              className="btn btn-sm"
              disabled={busy}
              onClick={() => {
                setExportTitle(`${sessionTitle}（跑团设定）`)
                setShowExport((v) => !v)
                setShowImportPreset(false)
              }}
            >
              📤 导出至作品库
            </button>
            <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
              关闭
            </button>
          </div>
        </div>

        {(error || notice || showExport || showImportPreset) && (
          <div style={{ padding: '10px 16px', borderBottom: '1px solid var(--border-subtle)' }} className="stack">
            {error && <div className="alert alert-error">{error}</div>}
            {notice && <div className="alert alert-success">{notice}</div>}
            {showImportPreset && (
              <div className="row-wrap" style={{ gap: 8 }}>
                <select
                  className="select"
                  style={{ flex: 1, minWidth: 220 }}
                  value={selectedPresetId}
                  onChange={(e) => setSelectedPresetId(e.target.value)}
                >
                  {presetWikis.map((pw) => (
                    <option key={pw.id} value={pw.id}>
                      {pw.title}（{pw.page_count} 页）
                    </option>
                  ))}
                </select>
                <select
                  className="select"
                  style={{ width: 150 }}
                  value={importMode}
                  onChange={(e) => setImportMode(e.target.value as 'merge' | 'replace')}
                >
                  <option value="merge">合并（保留已有页）</option>
                  <option value="replace">替换整个 Wiki</option>
                </select>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={busy || !selectedPresetId}
                  onClick={handleImportPreset}
                >
                  确认导入
                </button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setShowImportPreset(false)}>
                  取消
                </button>
              </div>
            )}
            {showExport && (
              <div className="row">
                <input
                  className="input input-sm"
                  placeholder="导出后的作品名称"
                  value={exportTitle}
                  onChange={(e) => setExportTitle(e.target.value)}
                />
                <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={handleExport}>
                  确认导出
                </button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setShowExport(false)}>
                  取消
                </button>
              </div>
            )}
          </div>
        )}

        <div style={{ padding: '8px 16px', borderBottom: '1px solid var(--border-subtle)' }} className="row-wrap">
          {['全部', ...WIKI_CATEGORIES].map((cat) => (
            <button
              key={cat}
              type="button"
              className={`chip${categoryFilter === cat ? ' badge-accent' : ''}`}
              onClick={() => setCategoryFilter(cat)}
            >
              {cat}
            </button>
          ))}
        </div>

        <div style={{ flex: 1, minHeight: 0, display: 'grid', gridTemplateColumns: '220px minmax(0, 1fr)' }}>
          {/* 左侧页面列表 */}
          <div
            style={{
              borderRight: '1px solid var(--border-subtle)',
              overflowY: 'auto',
              padding: 10,
              display: 'flex',
              flexDirection: 'column',
              gap: 4,
            }}
          >
            {loading && <div className="field-hint" style={{ padding: 8 }}>加载中...</div>}
            {!loading && pages.length === 0 && (
              <div className="field-hint" style={{ padding: 8 }}>暂无页面</div>
            )}
            {pages.map((p) => (
              <button
                key={p.page_id}
                type="button"
                onClick={() => {
                  setSelectedId(p.page_id)
                  setEditMode(false)
                }}
                style={{
                  textAlign: 'left',
                  padding: '7px 10px',
                  borderRadius: 'var(--radius-sm)',
                  border:
                    selectedPage?.page_id === p.page_id
                      ? '1px solid rgba(252,61,33,0.45)'
                      : '1px solid transparent',
                  background:
                    selectedPage?.page_id === p.page_id ? 'var(--accent-soft)' : 'transparent',
                  cursor: 'pointer',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 2,
                }}
              >
                <span style={{ fontSize: 13, fontWeight: 600 }}>{p.title}</span>
                <span className="mono" style={{ fontSize: 10, color: 'var(--text-muted)' }}>
                  {p.category}
                </span>
              </button>
            ))}
          </div>

          {/* 右侧详情/编辑 */}
          <div style={{ overflowY: 'auto', padding: 18 }}>
            {!selectedPage && (
              <div className="empty-state">
                <div className="empty-state-title">选择左侧条目浏览</div>
                <div>跑团过程中 DM 记录的线索与人物状态将自动汇聚于此。</div>
              </div>
            )}

            {selectedPage && !editMode && (
              <div className="stack" style={{ gap: 14 }}>
                <div className="row" style={{ justifyContent: 'space-between' }}>
                  <div>
                    <span className="badge badge-info" style={{ marginBottom: 6 }}>
                      {selectedPage.category}
                    </span>
                    <h3 style={{ margin: '4px 0 0', fontSize: 20 }}>{selectedPage.title}</h3>
                  </div>
                  <button type="button" className="btn btn-sm" onClick={() => beginEdit(selectedPage)}>
                    编辑页面
                  </button>
                </div>

                {selectedPage.infobox && Object.keys(selectedPage.infobox).length > 0 && (
                  <div
                    style={{
                      padding: 12,
                      borderRadius: 'var(--radius-md)',
                      background: 'var(--bg-elevated)',
                      border: '1px solid var(--border-subtle)',
                      display: 'grid',
                      gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))',
                      gap: '6px 14px',
                      fontSize: 12,
                    }}
                  >
                    {Object.entries(selectedPage.infobox).map(([k, v]) => (
                      <div key={k}>
                        <span className="mono" style={{ color: 'var(--text-muted)' }}>
                          {k}：
                        </span>
                        <span>{Array.isArray(v) ? v.join('、') : String(v)}</span>
                      </div>
                    ))}
                  </div>
                )}

                <Markdown text={selectedPage.content || '（暂无正文）'} />

                {selectedPage.links && selectedPage.links.length > 0 && (
                  <div className="row-wrap" style={{ paddingTop: 8, borderTop: '1px solid var(--border-subtle)' }}>
                    <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                      关联条目：
                    </span>
                    {selectedPage.links.map((link) => (
                      <button
                        key={link}
                        type="button"
                        className="chip"
                        onClick={() => {
                          const target = wiki?.pages.find((p) => p.title === link)
                          if (target) {
                            setSelectedId(target.page_id)
                            setEditMode(false)
                          }
                        }}
                      >
                        {link}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            {selectedPage && editMode && (
              <div className="stack" style={{ gap: 12 }}>
                <div className="grid-2">
                  <div className="field">
                    <label className="field-label">标题</label>
                    <input
                      className="input"
                      value={draftTitle}
                      onChange={(e) => setDraftTitle(e.target.value)}
                    />
                  </div>
                  <div className="field">
                    <label className="field-label">类别</label>
                    <select
                      className="select"
                      value={draftCategory}
                      onChange={(e) => setDraftCategory(e.target.value)}
                    >
                      {WIKI_CATEGORIES.map((c) => (
                        <option key={c} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
                <div className="field">
                  <label className="field-label">正文（Markdown，小节建议 ### 三级标题）</label>
                  <textarea
                    className="textarea mono"
                    style={{ minHeight: 340, fontSize: 12.5 }}
                    value={draftContent}
                    onChange={(e) => setDraftContent(e.target.value)}
                  />
                </div>
                <div className="row" style={{ justifyContent: 'flex-end' }}>
                  <button type="button" className="btn btn-ghost" onClick={() => setEditMode(false)}>
                    取消
                  </button>
                  <button type="button" className="btn btn-primary" disabled={busy} onClick={handleSavePage}>
                    {busy ? <span className="spinner" /> : null} 保存
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </aside>
    </div>
  )
}
