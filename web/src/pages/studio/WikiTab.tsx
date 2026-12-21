import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  createWikiPage,
  deleteWikiPage,
  fixWikiIssues,
  generateWiki,
  getWiki,
  interveneWiki,
  lintWiki,
  refineWiki,
  saveWikiMarkdown,
  updateWikiFromDoc,
  updateWikiPage,
  type LintIssue,
  type LintReport,
  type StudioWiki,
  type StudioWikiPage,
} from '../../api/studio'
import { MarkdownView } from './MarkdownView'

interface WikiTabProps {
  workId: string
  settingText: string
  onRefreshDoc: () => Promise<void>
  onNotify: (kind: 'success' | 'error' | 'info', msg: string) => void
}

type WikiSubTab = 'pages' | 'markdown' | 'maintain'

export function WikiTab({ workId, settingText, onRefreshDoc, onNotify }: WikiTabProps) {
  const [wiki, setWiki] = useState<StudioWiki | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [subTab, setSubTab] = useState<WikiSubTab>('pages')
  const [categoryFilter, setCategoryFilter] = useState<string>('全部')
  const [selectedId, setSelectedId] = useState<string>('')

  // 页面编辑态
  const [editing, setEditing] = useState(false)
  const [creating, setCreating] = useState(false)
  const [draftTitle, setDraftTitle] = useState('')
  const [draftCategory, setDraftCategory] = useState('概念')
  const [draftContent, setDraftContent] = useState('')
  const [draftLinks, setDraftLinks] = useState('')
  const [draftInfobox, setDraftInfobox] = useState('{}')

  // 整本 Markdown 编辑态
  const [mdDraft, setMdDraft] = useState('')

  // 维护与体检
  const [refineInput, setRefineInput] = useState('')
  const [interveneText, setInterveneText] = useState(settingText)
  const [lintReport, setLintReport] = useState<LintReport | null>(null)
  const [checkedIssues, setCheckedIssues] = useState<Record<number, boolean>>({})

  useEffect(() => {
    setInterveneText(settingText)
  }, [settingText])

  const loadWiki = useCallback(async () => {
    setLoading(true)
    try {
      const data = await getWiki(workId)
      setWiki(data)
      setMdDraft(data.markdown)
      if (data.pages.length > 0) {
        setSelectedId((prev) =>
          data.pages.some((p) => p.page_id === prev) ? prev : data.pages[0].page_id,
        )
      } else {
        setSelectedId('')
      }
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '加载世界 Wiki 失败')
    } finally {
      setLoading(false)
    }
  }, [workId, onNotify])

  useEffect(() => {
    void loadWiki()
  }, [loadWiki])

  const categories = wiki?.categories ?? ['概况', '角色', '地点', '规则', '科技', '组织', '事件', '概念']

  const filteredPages = useMemo(() => {
    if (!wiki) return []
    if (categoryFilter === '全部') return wiki.pages
    return wiki.pages.filter((p) => p.category === categoryFilter)
  }, [wiki, categoryFilter])

  const selectedPage: StudioWikiPage | undefined = wiki?.pages.find(
    (p) => p.page_id === selectedId,
  )

  function beginEdit(page: StudioWikiPage) {
    setCreating(false)
    setEditing(true)
    setDraftTitle(page.title)
    setDraftCategory(page.category)
    setDraftContent(page.content)
    setDraftLinks(page.links.join('，'))
    setDraftInfobox(JSON.stringify(page.infobox ?? {}, null, 2))
  }

  function beginCreate() {
    setEditing(false)
    setCreating(true)
    setDraftTitle('')
    setDraftCategory('概念')
    setDraftContent('')
    setDraftLinks('')
    setDraftInfobox('{}')
  }

  async function handleSavePage() {
    if (!draftTitle.trim()) {
      onNotify('error', '页面标题不能为空。')
      return
    }
    let infobox: Record<string, unknown> = {}
    try {
      const parsed = JSON.parse(draftInfobox.trim() || '{}')
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        infobox = parsed as Record<string, unknown>
      } else {
        throw new Error('需为 JSON 对象')
      }
    } catch (e) {
      onNotify('error', `信息框 JSON 格式错误：${e instanceof Error ? e.message : ''}`)
      return
    }
    const links = draftLinks
      .replace(/，/g, ',')
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)

    setBusy('save_page')
    try {
      if (creating) {
        const res = await createWikiPage(workId, {
          title: draftTitle.trim(),
          category: draftCategory,
          infobox,
          content: draftContent,
          links,
        })
        setCreating(false)
        setSelectedId(res.page.page_id)
        onNotify('success', `已新建页面「${res.page.title}」。`)
      } else if (selectedPage) {
        await updateWikiPage(workId, selectedPage.page_id, {
          title: draftTitle.trim(),
          category: draftCategory,
          infobox,
          content: draftContent,
          links,
        })
        setEditing(false)
        onNotify('success', `已更新页面「${draftTitle.trim()}」。`)
      }
      await loadWiki()
      await onRefreshDoc()
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '保存页面失败')
    } finally {
      setBusy(null)
    }
  }

  async function handleDeletePage(page: StudioWikiPage) {
    if (!window.confirm(`确定删除 Wiki 页面「${page.title}」吗？`)) return
    setBusy('delete_page')
    try {
      await deleteWikiPage(workId, page.page_id)
      setEditing(false)
      onNotify('success', `已删除页面「${page.title}」。`)
      await loadWiki()
      await onRefreshDoc()
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '删除页面失败')
    } finally {
      setBusy(null)
    }
  }

  async function handleGenerate() {
    setBusy('generate')
    try {
      const res = await generateWiki(workId)
      setWiki(res.wiki)
      setMdDraft(res.wiki.markdown)
      if (res.wiki.pages.length > 0) setSelectedId(res.wiki.pages[0].page_id)
      await onRefreshDoc()
      onNotify('success', `已生成世界 Wiki，共 ${res.changed_count} 页。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '生成失败')
    } finally {
      setBusy(null)
    }
  }

  async function handleUpdateFromDoc() {
    setBusy('update_doc')
    try {
      const res = await updateWikiFromDoc(workId)
      setWiki(res.wiki)
      setMdDraft(res.wiki.markdown)
      await onRefreshDoc()
      onNotify('success', res.message || `已更新 ${res.changed.length} 页。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '增量更新失败')
    } finally {
      setBusy(null)
    }
  }

  async function handleIntervene() {
    setBusy('intervene')
    try {
      const res = await interveneWiki(workId, interveneText)
      setWiki(res.wiki)
      setMdDraft(res.wiki.markdown)
      await onRefreshDoc()
      onNotify('success', `天意干预完成，变更 ${res.changed.length} 页并已同步设定文本。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '天意干预失败')
    } finally {
      setBusy(null)
    }
  }

  async function handleRefine() {
    if (!refineInput.trim()) return
    setBusy('refine')
    try {
      const res = await refineWiki(workId, refineInput.trim())
      setWiki(res.wiki)
      setMdDraft(res.wiki.markdown)
      setRefineInput('')
      await onRefreshDoc()
      onNotify('success', `维护完成，变更 ${res.changed.length} 页。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '维护指令执行失败')
    } finally {
      setBusy(null)
    }
  }

  async function handleSaveMarkdown() {
    setBusy('save_md')
    try {
      const updated = await saveWikiMarkdown(workId, mdDraft)
      setWiki(updated)
      setMdDraft(updated.markdown)
      await onRefreshDoc()
      onNotify('success', '整本 Markdown 已保存。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '保存 Markdown 失败')
    } finally {
      setBusy(null)
    }
  }

  async function handleLint(full: boolean) {
    setBusy('lint')
    try {
      const report = await lintWiki(workId, full)
      setLintReport(report)
      const allChecked: Record<number, boolean> = {}
      report.issues.forEach((_, idx) => {
        allChecked[idx] = true
      })
      setCheckedIssues(allChecked)
      setSubTab('maintain')
      onNotify('info', report.summary || `体检完成，发现 ${report.issues.length} 个问题。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '体检失败')
    } finally {
      setBusy(null)
    }
  }

  async function handleFixSelected() {
    if (!lintReport) return
    const selected: LintIssue[] = lintReport.issues.filter((_, idx) => checkedIssues[idx])
    if (selected.length === 0) {
      onNotify('info', '请先勾选需要修复的问题。')
      return
    }
    setBusy('fix')
    try {
      const res = await fixWikiIssues(workId, selected)
      setWiki(res.wiki)
      setMdDraft(res.wiki.markdown)
      await onRefreshDoc()
      onNotify('success', `已修复选中问题（更新 ${res.changed.length} 页，删除 ${res.deleted.length} 页）。`)
      setLintReport(null)
      setCheckedIssues({})
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '批量修复失败')
    } finally {
      setBusy(null)
    }
  }

  if (loading && !wiki) {
    return (
      <div className="card row" style={{ color: 'var(--text-muted)' }}>
        <span className="spinner" /> 加载世界 Wiki…
      </div>
    )
  }

  return (
    <div className="stack">
      {/* 顶部操作栏 */}
      <div className="card stack" style={{ padding: '12px 16px' }}>
        <div className="row-wrap">
          <button
            className="btn btn-primary btn-sm"
            onClick={handleGenerate}
            disabled={busy !== null}
          >
            {busy === 'generate' && <span className="spinner" />}
            {wiki?.exists ? '重新生成 Wiki' : '生成初始 Wiki'}
          </button>
          <button
            className="btn btn-sm"
            onClick={handleUpdateFromDoc}
            disabled={busy !== null || !wiki?.exists}
          >
            {busy === 'update_doc' && <span className="spinner" />}
            按主文本更新
          </button>
          <button
            className="btn btn-sm"
            onClick={() => handleLint(false)}
            disabled={busy !== null || !wiki?.exists}
          >
            {busy === 'lint' && <span className="spinner" />}
            体检
          </button>
          <button className="btn btn-sm" onClick={beginCreate}>
            + 新建页面
          </button>
          <div className="spacer" />
          {wiki?.exists && (
            <>
              <span className="badge mono">v{wiki.version}</span>
              <span className="badge mono">{wiki.stats.pages} 页</span>
              <span className="badge mono">规则 {wiki.stats.rules}</span>
              <span className="badge mono">角色 {wiki.stats.characters}</span>
              {wiki.doc_stale && <span className="badge badge-warning">主文本有新增</span>}
              {wiki.setting_stale && <span className="badge badge-info">设定有变更</span>}
            </>
          )}
        </div>

        <div className="tabs">
          <button
            className={`tab-btn ${subTab === 'pages' ? 'active' : ''}`}
            onClick={() => setSubTab('pages')}
          >
            页面浏览与编辑
          </button>
          <button
            className={`tab-btn ${subTab === 'markdown' ? 'active' : ''}`}
            onClick={() => setSubTab('markdown')}
            disabled={!wiki?.exists}
          >
            整本 Markdown
          </button>
          <button
            className={`tab-btn ${subTab === 'maintain' ? 'active' : ''}`}
            onClick={() => setSubTab('maintain')}
          >
            天意干预 / 维护 / 体检
          </button>
        </div>
      </div>

      {/* 子视图 1：页面浏览与编辑 */}
      {subTab === 'pages' && (
        <>
          {!wiki?.exists && !creating ? (
            <div className="empty-state">
              <div className="empty-state-title">尚未创建世界 Wiki</div>
              <div style={{ marginBottom: 14 }}>
                可先在「编辑器」中填写设定甲板文本，再点击「生成初始 Wiki」，或手动新建页面。
              </div>
              <div className="row" style={{ justifyContent: 'center' }}>
                <button className="btn btn-primary btn-sm" onClick={handleGenerate} disabled={busy !== null}>
                  生成初始 Wiki
                </button>
                <button className="btn btn-sm" onClick={beginCreate}>
                  + 手动新建页面
                </button>
              </div>
            </div>
          ) : (
            <div className="studio-wiki-grid">
              <div className="card stack" style={{ padding: 12 }}>
                <select
                  className="select input-sm"
                  value={categoryFilter}
                  onChange={(e) => setCategoryFilter(e.target.value)}
                >
                  <option value="全部">全部类别（{wiki?.pages.length ?? 0}）</option>
                  {categories.map((cat) => (
                    <option key={cat} value={cat}>
                      {cat}（{wiki?.pages.filter((p) => p.category === cat).length ?? 0}）
                    </option>
                  ))}
                </select>
                <div className="studio-wiki-list">
                  {filteredPages.map((p) => (
                    <button
                      key={p.page_id}
                      className={`studio-wiki-item ${!creating && selectedId === p.page_id ? 'active' : ''}`}
                      onClick={() => {
                        setCreating(false)
                        setEditing(false)
                        setSelectedId(p.page_id)
                      }}
                    >
                      <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontSize: 12.5 }}>
                        {p.title}
                      </span>
                      <span className="badge" style={{ fontSize: 10, padding: '1px 5px' }}>
                        {p.category}
                      </span>
                    </button>
                  ))}
                  {filteredPages.length === 0 && (
                    <div className="field-hint" style={{ padding: 8 }}>
                      该类别下暂无页面
                    </div>
                  )}
                </div>
              </div>

              <div className="card stack">
                {editing || creating ? (
                  <>
                    <div className="panel-title">
                      <span>{creating ? '新建 Wiki 页面' : `编辑：${selectedPage?.title}`}</span>
                      <div className="row">
                        <button
                          className="btn btn-sm"
                          onClick={() => {
                            setEditing(false)
                            setCreating(false)
                          }}
                        >
                          取消
                        </button>
                        <button
                          className="btn btn-primary btn-sm"
                          onClick={handleSavePage}
                          disabled={busy !== null}
                        >
                          {busy === 'save_page' && <span className="spinner" />}
                          保存页面
                        </button>
                      </div>
                    </div>
                    <div className="grid-2">
                      <label className="field">
                        <span className="field-label">标题</span>
                        <input
                          className="input input-sm"
                          value={draftTitle}
                          onChange={(e) => setDraftTitle(e.target.value)}
                        />
                      </label>
                      <label className="field">
                        <span className="field-label">类别</span>
                        <select
                          className="select input-sm"
                          value={draftCategory}
                          onChange={(e) => setDraftCategory(e.target.value)}
                        >
                          {categories.map((cat) => (
                            <option key={cat} value={cat}>
                              {cat}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                    <label className="field">
                      <span className="field-label">交叉链接（逗号分隔页面标题）</span>
                      <input
                        className="input input-sm"
                        value={draftLinks}
                        onChange={(e) => setDraftLinks(e.target.value)}
                        placeholder="如：林朔，雾城世界"
                      />
                    </label>
                    <label className="field">
                      <span className="field-label">信息框 Infobox（JSON 对象）</span>
                      <textarea
                        className="textarea mono"
                        style={{ minHeight: 110, fontSize: 12 }}
                        value={draftInfobox}
                        onChange={(e) => setDraftInfobox(e.target.value)}
                      />
                    </label>
                    <label className="field">
                      <span className="field-label">Markdown 正文（小节自动归一为 ###）</span>
                      <textarea
                        className="textarea"
                        style={{ minHeight: 220 }}
                        value={draftContent}
                        onChange={(e) => setDraftContent(e.target.value)}
                      />
                    </label>
                  </>
                ) : selectedPage ? (
                  <>
                    <div className="row-wrap">
                      <h2 style={{ margin: 0, fontSize: 20 }}>{selectedPage.title}</h2>
                      <span className="badge badge-accent">{selectedPage.category}</span>
                      <div className="spacer" />
                      <button className="btn btn-sm" onClick={() => beginEdit(selectedPage)}>
                        编辑
                      </button>
                      <button
                        className="btn btn-danger btn-sm"
                        onClick={() => handleDeletePage(selectedPage)}
                        disabled={busy !== null}
                      >
                        删除
                      </button>
                    </div>

                    {Object.keys(selectedPage.infobox ?? {}).length > 0 && (
                      <div className="studio-infobox">
                        {Object.entries(selectedPage.infobox).map(([k, v]) => (
                          <div key={k} style={{ display: 'contents' }}>
                            <div className="studio-infobox-key">{k}</div>
                            <div className="studio-infobox-val">
                              {typeof v === 'string' ? v : JSON.stringify(v)}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}

                    <MarkdownView text={selectedPage.content} />

                    {selectedPage.links.length > 0 && (
                      <div className="row-wrap" style={{ paddingTop: 10, borderTop: '1px solid var(--border-subtle)' }}>
                        <span className="field-hint mono">链接：</span>
                        {selectedPage.links.map((title) => {
                          const target = wiki?.pages.find((p) => p.title === title)
                          return (
                            <button
                              key={title}
                              className="badge"
                              style={{ cursor: target ? 'pointer' : 'default' }}
                              onClick={() => {
                                if (target) setSelectedId(target.page_id)
                              }}
                            >
                              {title}
                            </button>
                          )
                        })}
                      </div>
                    )}
                  </>
                ) : (
                  <div className="field-hint">请从左侧选择一个页面查看或编辑。</div>
                )}
              </div>
            </div>
          )}
        </>
      )}

      {/* 子视图 2：整本 Markdown 编辑 */}
      {subTab === 'markdown' && wiki?.exists && (
        <div className="card stack">
          <div className="panel-title">
            <span>整本可逆 Markdown 编辑</span>
            <div className="row">
              <span className="field-hint">请保留 &lt;!--wiki &#123;...&#125;--&gt; 标记行</span>
              <button
                className="btn btn-primary btn-sm"
                onClick={handleSaveMarkdown}
                disabled={busy !== null}
              >
                {busy === 'save_md' && <span className="spinner" />}
                保存 Markdown
              </button>
            </div>
          </div>
          <textarea
            className="textarea studio-textarea-mono"
            value={mdDraft}
            onChange={(e) => setMdDraft(e.target.value)}
          />
        </div>
      )}

      {/* 子视图 3：天意干预 / 对话维护 / 体检与批量修复 */}
      {subTab === 'maintain' && (
        <div className="stack">
          <div className="card stack">
            <div className="panel-title">
              <span>⚡ 天意干预 / 设定直出</span>
              <span className="field-hint">设定文本视为不可违背的 canon，执行时同步写回设定甲板</span>
            </div>
            <textarea
              className="textarea"
              style={{ minHeight: 130 }}
              value={interveneText}
              onChange={(e) => setInterveneText(e.target.value)}
              placeholder="输入权威设定文本，将增量重构受影响的 Wiki 页面……"
            />
            <div className="row">
              <button
                className="btn btn-primary btn-sm"
                onClick={handleIntervene}
                disabled={busy !== null || !interveneText.trim()}
              >
                {busy === 'intervene' && <span className="spinner" />}
                执行天意干预
              </button>
            </div>
          </div>

          <div className="card stack">
            <div className="panel-title">
              <span>对话式维护（Refine）</span>
            </div>
            <div className="row">
              <input
                className="input input-sm"
                value={refineInput}
                onChange={(e) => setRefineInput(e.target.value)}
                placeholder="输入维护指令，如：把林朔的状态改为失踪，并新增雾核科技页……"
                disabled={!wiki?.exists}
              />
              <button
                className="btn btn-sm"
                onClick={handleRefine}
                disabled={busy !== null || !wiki?.exists || !refineInput.trim()}
              >
                {busy === 'refine' && <span className="spinner" />}
                执行指令
              </button>
            </div>
          </div>

          <div className="card stack">
            <div className="panel-title">
              <span>健康体检与批量修复</span>
              <div className="row">
                <button
                  className="btn btn-sm"
                  onClick={() => handleLint(false)}
                  disabled={busy !== null || !wiki?.exists}
                >
                  快速体检
                </button>
                <button
                  className="btn btn-sm"
                  onClick={() => handleLint(true)}
                  disabled={busy !== null || !wiki?.exists}
                >
                  深度全量体检
                </button>
              </div>
            </div>

            {!lintReport ? (
              <div className="field-hint">点击上方按钮运行体检，检查孤立页、坏链接、缺页与潜在设定矛盾。</div>
            ) : (
              <div className="stack">
                <div className="alert alert-info">
                  <span>{lintReport.summary || `共发现 ${lintReport.issues.length} 个问题`}</span>
                  {lintReport.issues.length > 0 && (
                    <button
                      className="btn btn-primary btn-xs"
                      onClick={handleFixSelected}
                      disabled={busy !== null}
                    >
                      {busy === 'fix' && <span className="spinner" />}
                      统一修复勾选项
                    </button>
                  )}
                </div>
                {lintReport.issues.map((item, idx) => (
                  <label
                    key={`${item.page_title}-${idx}`}
                    className="studio-snap-row"
                    style={{ cursor: 'pointer', justifyContent: 'flex-start' }}
                  >
                    <input
                      type="checkbox"
                      checked={Boolean(checkedIssues[idx])}
                      onChange={(e) =>
                        setCheckedIssues((prev) => ({ ...prev, [idx]: e.target.checked }))
                      }
                      style={{ accentColor: 'var(--accent)' }}
                    />
                    <div style={{ flex: 1 }}>
                      <div className="row-wrap">
                        <span className="badge badge-warning">
                          {item.page_title || '全局问题'}
                        </span>
                        <span style={{ fontSize: 13 }}>{item.issue}</span>
                      </div>
                      {item.suggestion && (
                        <div className="field-hint" style={{ marginTop: 3 }}>
                          建议：{item.suggestion}
                        </div>
                      )}
                    </div>
                  </label>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
