import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { deleteSession, getHealth, listSessions } from '../api/client'
import type { HealthResponse, SessionSummary } from '../api/types'
import { formatRuleset, formatShortTime } from '../lib/labels'

export default function LobbyPage() {
  const navigate = useNavigate()
  const [sessions, setSessions] = useState<SessionSummary[]>([])
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [sessList, healthInfo] = await Promise.all([
        listSessions(),
        getHealth().catch(() => null),
      ])
      setSessions(Array.isArray(sessList) ? sessList : [])
      setHealth(healthInfo)
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法加载跑团大厅数据')
    } finally {
      setLoading(false)
    }
  }, [])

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
              支持 CoC 7e（KP）、D&amp;D 5e-lite（DM）与自由跑团规则。流式叙事主持、确定性掷骰检定、AI 同伴协作与世界 Wiki 持续记忆。
            </p>
          </div>
          <div className="row-wrap" style={{ gap: 10 }}>
            <Link to="/new" className="btn btn-primary btn-lg">
              🎲 开启新冒险
            </Link>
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
    </main>
  )
}
