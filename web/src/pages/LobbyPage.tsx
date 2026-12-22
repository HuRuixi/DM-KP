import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  createPresetWiki,
  deletePresetWiki,
  deleteSession,
  getHealth,
  listPresetWikis,
  listSessions,
  listWorksSafe,
} from '../api/client'
import type { HealthResponse, PresetWikiSummary, SessionSummary } from '../api/types'
import { formatRuleset, formatShortTime } from '../lib/labels'

type PresetInputMode = 'text' | 'json' | 'work'

export default function LobbyPage() {
  const navigate = useNavigate()
  const [sessions, setSessions] = useState<SessionSummary[]>([])
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [presetWikis, setPresetWikis] = useState<PresetWikiSummary[]>([])
  const [works, setWorks] = useState<{ id: string; title: string }[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)

  // 预埋 Wiki 弹窗状态
  const [showPresetModal, setShowPresetModal] = useState(false)
  const [presetMode, setPresetMode] = useState<PresetInputMode>('text')
  const [presetTitle, setPresetTitle] = useState('')
  const [presetRuleset, setPresetRuleset] = useState('coc7')
  const [presetDesc, setPresetDesc] = useState('')
  const [presetContent, setPresetContent] = useState('')
  const [presetJson, setPresetJson] = useState('')
  const [presetWorkId, setPresetWorkId] = useState('')
  const [presetUseLlm, setPresetUseLlm] = useState(false)
  const [presetBusy, setPresetBusy] = useState(false)
  const [presetNotice, setPresetNotice] = useState<string | null>(null)
  const [presetError, setPresetError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [sessList, healthInfo, pws, ws] = await Promise.all([
        listSessions(),
        getHealth().catch(() => null),
        listPresetWikis().catch(() => []),
        listWorksSafe(),
      ])
      setSessions(Array.isArray(sessList) ? sessList : [])
      setHealth(healthInfo)
      setPresetWikis(Array.isArray(pws) ? pws : [])
      setWorks(ws)
      if (!presetWorkId && ws.length > 0) setPresetWorkId(ws[0].id)
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法加载跑团大厅数据')
    } finally {
      setLoading(false)
    }
  }, [presetWorkId])

  useEffect(() => {
    load()
  }, [load])

  const handleDelete = async (s: SessionSummary) => {
    const sid = s.session_id ?? s.id ?? ''
    if (!sid) return
    if (!window.confirm(`确定删除存档《${s.title}》吗？删除后无法恢复。`)) return
    setDeletingId(sid)
    try {
      await deleteSession(sid)
      setSessions((prev) => prev.filter((item) => (item.session_id ?? item.id) !== sid))
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除存档失败')
    } finally {
      setDeletingId(null)
    }
  }

  const handleUploadPresetFile = async (file: File | null) => {
    if (!file) return
    try {
      const text = await file.text()
      if (file.name.toLowerCase().endsWith('.json')) {
        setPresetMode('json')
        setPresetJson(text)
      } else {
        setPresetMode('text')
        setPresetContent(text)
        if (!presetTitle.trim()) {
          setPresetTitle(file.name.replace(/\.[^.]+$/, ''))
        }
      }
      setPresetError(null)
    } catch {
      setPresetError('读取本地文件失败')
    }
  }

  const handleCreatePreset = async () => {
    setPresetBusy(true)
    setPresetError(null)
    setPresetNotice(null)
    try {
      let created: PresetWikiSummary
      if (presetMode === 'json') {
        if (!presetJson.trim()) throw new Error('请粘贴或上传预埋 Wiki 的 JSON 内容')
        created = await createPresetWiki({
          title: presetTitle.trim() || undefined,
          ruleset: presetRuleset,
          description: presetDesc.trim() || undefined,
          raw_json: presetJson,
        })
      } else if (presetMode === 'work') {
        if (!presetWorkId) throw new Error('请选择一个写作工坊作品')
        created = await createPresetWiki({
          title: presetTitle.trim() || undefined,
          ruleset: presetRuleset,
          description: presetDesc.trim() || undefined,
          work_id: presetWorkId,
        })
      } else {
        if (!presetTitle.trim()) throw new Error('请填写预埋世界观名称')
        if (!presetContent.trim()) throw new Error('请填写世界观设定文本或 Wiki Markdown')
        created = await createPresetWiki({
          title: presetTitle.trim(),
          ruleset: presetRuleset,
          description: presetDesc.trim() || undefined,
          content: presetContent,
          use_llm: presetUseLlm,
        })
      }
      setPresetNotice(`已添加预埋世界观《${created.title}》（${created.page_count} 页），开团或主桌 Wiki 抽屉立即可选！`)
      setPresetTitle('')
      setPresetDesc('')
      setPresetContent('')
      setPresetJson('')
      const latest = await listPresetWikis().catch(() => [])
      setPresetWikis(latest)
    } catch (err) {
      setPresetError(err instanceof Error ? err.message : '添加预埋 Wiki 失败')
    } finally {
      setPresetBusy(false)
    }
  }

  const handleDeletePreset = async (pw: PresetWikiSummary) => {
    if (pw.builtin) return
    if (!window.confirm(`确定删除自定义预埋世界观《${pw.title}》吗？`)) return
    setPresetBusy(true)
    setPresetError(null)
    try {
      await deletePresetWiki(pw.id)
      setPresetWikis((prev) => prev.filter((item) => item.id !== pw.id))
      setPresetNotice(`已删除预埋世界观《${pw.title}》`)
    } catch (err) {
      setPresetError(err instanceof Error ? err.message : '删除预埋 Wiki 失败')
    } finally {
      setPresetBusy(false)
    }
  }

  return (
    <main className="page-container">
      {/* 头部横幅 */}
      <div
        className="card"
        style={{
          marginBottom: 24,
          padding: '26px 28px',
          background:
            'linear-gradient(135deg, rgba(252,61,33,0.12) 0%, rgba(18,21,29,0.96) 55%, rgba(56,189,248,0.06) 100%)',
          borderColor: 'rgba(252,61,33,0.28)',
        }}
      >
        <div className="row-wrap" style={{ justifyContent: 'space-between', gap: 20 }}>
          <div style={{ maxWidth: 640 }}>
            <div className="page-eyebrow">DM-KP // SOLO TABLETOP PLATFORM</div>
            <h1 className="page-title" style={{ fontSize: 30, marginBottom: 8 }}>
              单人跑团大厅
            </h1>
            <p className="page-desc" style={{ fontSize: 14 }}>
              支持 CoC 7e（KP）、D&amp;D 5e-lite（DM）、Cyberpunk RED / RED（2049）（GM）与自由跑团规则。流式叙事主持、隐式备团、确定性掷骰检定、AI 同伴协作与世界 Wiki 持续记忆。
            </p>
          </div>
          <div className="row-wrap" style={{ gap: 10 }}>
            <Link to="/new" className="btn btn-primary btn-lg">
              🎲 开启新冒险
            </Link>
            <button
              type="button"
              className="btn btn-lg"
              onClick={() => {
                setPresetNotice(null)
                setPresetError(null)
                setShowPresetModal(true)
              }}
            >
              📚 添加预埋 Wiki
            </button>
            <Link to="/cards" className="btn btn-lg">
              角色卡库
            </Link>
          </div>
        </div>

        {/* 快捷入口与 LLM 状态 */}
        <div className="row-wrap" style={{ marginTop: 20, paddingTop: 14, borderTop: '1px solid var(--border-subtle)', gap: 10 }}>
          <span className="badge">
            引擎状态：
            {health?.fake
              ? '模拟引擎 (Offline Demo)'
              : health?.llm_configured
                ? `已就绪 · ${health.model}`
                : '未配置 API Key'}
          </span>
          <button
            type="button"
            className="chip"
            onClick={() => {
              setPresetNotice(null)
              setPresetError(null)
              setShowPresetModal(true)
            }}
          >
            📚 预埋世界观库（{presetWikis.length} 套）
          </button>
          <Link to="/studio" className="chip">
            ✍ 写作工坊 Studio
          </Link>
          <Link to="/cards" className="chip">
            🃏 管理同伴角色卡
          </Link>
          <Link to="/settings" className="chip">
            ⚙ 配置 LLM 连接
          </Link>
        </div>
      </div>

      {error && (
        <div className="alert alert-error" style={{ marginBottom: 16 }}>
          <span>{error}</span>
          <button type="button" className="btn btn-sm" onClick={load}>
            重试
          </button>
        </div>
      )}

      <div className="page-header" style={{ marginBottom: 14 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18 }}>存档会话</h2>
          <p className="page-desc">共 {sessions.length} 个冒险记录</p>
        </div>
        <button type="button" className="btn btn-sm" onClick={load} disabled={loading}>
          {loading ? <span className="spinner" /> : '↻'} 刷新
        </button>
      </div>

      {loading && sessions.length === 0 ? (
        <div className="empty-state">
          <span className="spinner" style={{ width: 24, height: 24, marginBottom: 10 }} />
          <div>正在读取存档列表...</div>
        </div>
      ) : sessions.length === 0 ? (
        <div className="empty-state">
          <div className="empty-state-title">还没有任何跑团存档</div>
          <p style={{ margin: '6px 0 18px', fontSize: 13 }}>
            从原创模组开始，或者自定义属于你的战役世界。
          </p>
          <Link to="/new" className="btn btn-primary">
            立即开团
          </Link>
        </div>
      ) : (
        <div className="grid-auto">
          {sessions.map((s) => {
            const sid = s.session_id ?? s.id ?? ''
            return (
              <div key={sid} className="card card-interactive stack" style={{ gap: 12 }} onClick={() => navigate(`/play/${encodeURIComponent(sid)}`)}>
                <div className="row" style={{ justifyContent: 'space-between', alignItems: 'flex-start' }}>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontSize: 16, fontWeight: 700, marginBottom: 4 }}>{s.title}</div>
                    <div className="row-wrap" style={{ gap: 6 }}>
                      <span className="badge badge-accent">{formatRuleset(s.ruleset)}</span>
                      {s.round != null && <span className="badge">第 {s.round} 回合</span>}
                      {s.message_count != null && <span className="badge">{s.message_count} 条记录</span>}
                    </div>
                  </div>
                </div>

                <div style={{ fontSize: 12, color: 'var(--text-secondary)' }} className="stack">
                  {s.persona_name && <div>主角：{s.persona_name}</div>}
                  {s.scene?.location && <div>当前地点：{s.scene.location}</div>}
                  {s.updated_at && (
                    <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                      更新于 {formatShortTime(s.updated_at)}
                    </div>
                  )}
                </div>

                <div className="row" style={{ marginTop: 'auto', paddingTop: 8, borderTop: '1px solid var(--border-subtle)' }}>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    style={{ flex: 1 }}
                    onClick={(e) => {
                      e.stopPropagation()
                      navigate(`/play/${encodeURIComponent(sid)}`)
                    }}
                  >
                    继续冒险
                  </button>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    disabled={deletingId === sid}
                    onClick={(e) => {
                      e.stopPropagation()
                      handleDelete(s)
                    }}
                  >
                    {deletingId === sid ? <span className="spinner" /> : '删除'}
                  </button>
                </div>
              </div>
            )
          })}
        </div>
      )}

      {/* 预埋基础世界观 Wiki 管理与添加弹窗 */}
      {showPresetModal && (
        <div className="modal-overlay" onClick={() => setShowPresetModal(false)}>
          <div
            className="modal"
            style={{ maxWidth: 780, width: '92vw', maxHeight: '88vh', display: 'flex', flexDirection: 'column' }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="modal-header">
              <div className="row" style={{ gap: 10 }}>
                <h2 className="modal-title">📚 预埋基础世界观 Wiki</h2>
                <span className="badge mono">{presetWikis.length} 套可用</span>
              </div>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setShowPresetModal(false)}>
                关闭
              </button>
            </div>

            <div className="modal-body stack" style={{ overflowY: 'auto', gap: 16 }}>
              {presetError && <div className="alert alert-error">{presetError}</div>}
              {presetNotice && <div className="alert alert-success">{presetNotice}</div>}

              {/* 添加新预埋 Wiki 表单 */}
              <div className="card stack" style={{ gap: 12, background: 'var(--bg-elevated)' }}>
                <div className="row-wrap" style={{ justifyContent: 'space-between', gap: 8 }}>
                  <div className="panel-title" style={{ margin: 0 }}>+ 添加自定义预埋 Wiki</div>
                  <div className="row" style={{ gap: 6 }}>
                    <button
                      type="button"
                      className={`btn btn-xs${presetMode === 'text' ? ' btn-primary' : ''}`}
                      onClick={() => setPresetMode('text')}
                    >
                      文本 / Markdown
                    </button>
                    <button
                      type="button"
                      className={`btn btn-xs${presetMode === 'json' ? ' btn-primary' : ''}`}
                      onClick={() => setPresetMode('json')}
                    >
                      JSON 导入
                    </button>
                    <button
                      type="button"
                      className={`btn btn-xs${presetMode === 'work' ? ' btn-primary' : ''}`}
                      onClick={() => setPresetMode('work')}
                    >
                      从写作工坊导入
                    </button>
                  </div>
                </div>

                <div className="row-wrap" style={{ gap: 10 }}>
                  <input
                    className="input input-sm"
                    style={{ flex: 2, minWidth: 180 }}
                    placeholder={presetMode === 'text' ? '世界观名称 *（如：克苏鲁现代都市）' : '可选：覆盖名称'}
                    value={presetTitle}
                    onChange={(e) => setPresetTitle(e.target.value)}
                  />
                  <select
                    className="select"
                    style={{ flex: 1, minWidth: 140 }}
                    value={presetRuleset}
                    onChange={(e) => setPresetRuleset(e.target.value)}
                  >
                    <option value="coc7">CoC 7e</option>
                    <option value="dnd5e">D&amp;D 5e-lite</option>
                    <option value="cpred">Cyberpunk RED</option>
                    <option value="cpred2049">赛博朋克 RED（2049）</option>
                    <option value="freeform">自由跑团</option>
                  </select>
                  <label className="btn btn-sm" style={{ cursor: 'pointer' }}>
                    📁 读取本地文件
                    <input
                      type="file"
                      accept=".json,.md,.txt"
                      style={{ display: 'none' }}
                      onChange={(e) => void handleUploadPresetFile(e.target.files?.[0] ?? null)}
                    />
                  </label>
                </div>

                <input
                  className="input input-sm"
                  placeholder="可选：一句话简介"
                  value={presetDesc}
                  onChange={(e) => setPresetDesc(e.target.value)}
                />

                {presetMode === 'text' && (
                  <>
                    <textarea
                      className="textarea"
                      rows={6}
                      placeholder="粘贴世界观设定正文，或整本 <!--wiki ...--> 可逆 Markdown……"
                      value={presetContent}
                      onChange={(e) => setPresetContent(e.target.value)}
                    />
                    <label className="checkbox-row" style={{ fontSize: 13 }}>
                      <input
                        type="checkbox"
                        checked={presetUseLlm}
                        onChange={(e) => setPresetUseLlm(e.target.checked)}
                      />
                      <span>使用 LLM 自动将纯文本拆分为多页结构化 Wiki（不勾选则保存为单页总览）</span>
                    </label>
                  </>
                )}

                {presetMode === 'json' && (
                  <textarea
                    className="textarea mono"
                    rows={6}
                    placeholder='粘贴包含 "pages": [...] 的标准预埋 Wiki JSON，或点击上方「读取本地文件」导入 .json'
                    value={presetJson}
                    onChange={(e) => setPresetJson(e.target.value)}
                  />
                )}

                {presetMode === 'work' && (
                  works.length === 0 ? (
                    <div className="field-hint">写作工坊暂无作品，请先在「写作工坊 Studio」创建作品并生成世界 Wiki。</div>
                  ) : (
                    <select
                      className="select"
                      value={presetWorkId}
                      onChange={(e) => setPresetWorkId(e.target.value)}
                    >
                      {works.map((w) => (
                        <option key={w.id} value={w.id}>
                          {w.title}
                        </option>
                      ))}
                    </select>
                  )
                )}

                <div className="row" style={{ justifyContent: 'flex-end' }}>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={presetBusy}
                    onClick={handleCreatePreset}
                  >
                    {presetBusy ? <span className="spinner" /> : '+'} 保存为预埋 Wiki
                  </button>
                </div>
              </div>

              {/* 现有预埋 Wiki 清单 */}
              <div className="stack" style={{ gap: 8 }}>
                <div className="panel-title" style={{ margin: 0 }}>已注册的预埋世界观</div>
                {presetWikis.map((pw) => (
                  <div
                    key={pw.id}
                    className="card row-wrap"
                    style={{ justifyContent: 'space-between', alignItems: 'center', gap: 10, padding: '12px 14px' }}
                  >
                    <div style={{ flex: 1, minWidth: 220 }}>
                      <div className="row-wrap" style={{ gap: 6, marginBottom: 4 }}>
                        <strong>{pw.title}</strong>
                        <span className="badge badge-accent">{formatRuleset(pw.ruleset)}</span>
                        <span className="badge mono">{pw.page_count} 页</span>
                        <span className="badge">{pw.builtin ? '内置' : '自定义'}</span>
                      </div>
                      {pw.description && (
                        <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{pw.description}</div>
                      )}
                    </div>
                    {!pw.builtin && (
                      <button
                        type="button"
                        className="btn btn-danger btn-xs"
                        disabled={presetBusy}
                        onClick={() => void handleDeletePreset(pw)}
                      >
                        删除
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
    </main>
  )
}
