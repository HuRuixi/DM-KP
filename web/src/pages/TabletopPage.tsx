import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import type { ChatMessage, CheckResult, SpeakerStrategy } from '../api/types'
import { CheckCard } from '../components/CheckCard'
import { Markdown } from '../components/Markdown'
import { SheetView } from '../components/SheetEditor'
import { WikiDrawer } from '../components/WikiDrawer'
import {
  STRATEGY_LABELS,
  formatCheckSummary,
  formatGmTitle,
  formatRuleset,
  formatShortTime,
} from '../lib/labels'
import { useTabletopStore } from '../store/tabletop'

const QUICK_DICE = ['1d4', '1d6', '1d8', '1d10', '1d12', '1d20', '1d100', '2d6']

function extractCheckResult(msg: ChatMessage): CheckResult | null {
  const raw = msg.meta?.check
  if (!raw || typeof raw !== 'object') return null
  const c = raw as Partial<CheckResult>
  if (!c.request || !Array.isArray(c.rolls) || typeof c.total !== 'number') return null
  return c as CheckResult
}

export default function TabletopPage() {
  const { id } = useParams<{ id: string }>()
  const [searchParams, setSearchParams] = useSearchParams()
  const navigate = useNavigate()

  const {
    state,
    messages,
    streaming,
    isLoading,
    isStreaming,
    progressText,
    error,
    wikiBadge,
    lastRollId,
    loadSession,
    runAction,
    undo,
    freeRoll,
    updateSettings,
    clearError,
    clearWikiBadge,
  } = useTabletopStore()

  const [input, setInput] = useState('')
  const [sideTab, setSideTab] = useState<'sheet' | 'party' | 'summary'>('sheet')
  const [wikiOpen, setWikiOpen] = useState(false)
  const [mobileSideOpen, setMobileSideOpen] = useState(false)
  const [customDice, setCustomDice] = useState('1d20+3')

  const scrollRef = useRef<HTMLDivElement | null>(null)
  const autoStartedRef = useRef<string | null>(null)

  useEffect(() => {
    if (id) {
      autoStartedRef.current = null
      loadSession(id)
    }
  }, [id, loadSession])

  // 开团向导跳入时自动触发 start
  useEffect(() => {
    if (!id || isLoading || isStreaming || !state) return
    if (searchParams.get('autostart') !== '1') return
    if (autoStartedRef.current === id) return
    autoStartedRef.current = id
    const nextParams = new URLSearchParams(searchParams)
    nextParams.delete('autostart')
    setSearchParams(nextParams, { replace: true })
    if (messages.length === 0) {
      runAction({ type: 'start' })
    }
  }, [id, isLoading, isStreaming, state, messages.length, searchParams, setSearchParams, runAction])

  // 流式更新与新消息时自动滚到底部
  useEffect(() => {
    const el = scrollRef.current
    if (!el) return
    const distanceToBottom = el.scrollHeight - el.scrollTop - el.clientHeight
    if (distanceToBottom < 220 || isStreaming) {
      el.scrollTop = el.scrollHeight
    }
  }, [messages.length, streaming, isStreaming, state?.pending_checks?.length])

  const handleSend = () => {
    const text = input.trim()
    if (!text || isStreaming) return
    setInput('')
    runAction({ type: 'say', text })
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
    }
  }

  const toggleMute = (charName: string) => {
    if (!state) return
    const current = state.muted ?? []
    const next = current.includes(charName)
      ? current.filter((n) => n !== charName)
      : [...current, charName]
    updateSettings({ muted: next })
  }

  const handleFreeDice = (notation: string) => {
    const cleaned = notation.trim()
    if (!cleaned) return
    freeRoll(cleaned)
  }

  if (isLoading && !state) {
    return (
      <div
        style={{
          flex: 1,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          flexDirection: 'column',
          gap: 12,
        }}
      >
        <span className="spinner" style={{ width: 28, height: 28 }} />
        <div style={{ color: 'var(--text-secondary)' }}>正在展开跑团桌面...</div>
      </div>
    )
  }

  if (!state) {
    return (
      <main className="page-container">
        <div className="alert alert-error" style={{ marginBottom: 16 }}>
          {error || '未找到该跑团存档'}
        </div>
        <button type="button" className="btn" onClick={() => navigate('/')}>
          ← 返回大厅
        </button>
      </main>
    )
  }

  const gmTitle = formatGmTitle(state.ruleset)
  const pendingChecks = state.pending_checks ?? []
  const phase = state.phase ?? (pendingChecks.length > 0 ? 'awaiting_roll' : 'idle')
  const isRollLocked = phase === 'awaiting_roll' || pendingChecks.length > 0
  const isEndedLocked = phase === 'ended'
  const isActionGateLocked = isRollLocked || isEndedLocked
  const suggestedActions = state.suggested_actions ?? []
  const companions = state.characters ?? []
  const mutedList = state.muted ?? []

  return (
    <div className="tabletop-layout">
      {/* 左侧主叙事区 */}
      <section className="tabletop-main">
        {/* 场景顶栏 */}
        <div className="scene-bar">
          <div style={{ minWidth: 0 }}>
            <div className="row-wrap" style={{ gap: 8 }}>
              <h1 className="scene-title">{state.title}</h1>
              <span className="badge badge-accent">{formatRuleset(state.ruleset)}</span>
              <span className="badge">第 {state.round} 回合</span>
              {isEndedLocked ? (
                <span className="badge badge-danger" title="终局门禁已锁定">
                  🏁 终局门禁
                </span>
              ) : isRollLocked ? (
                <span className="badge badge-warning" title="LangGraph 待检定门禁锁定中">
                  🔒 待掷骰门禁
                </span>
              ) : (
                <span className="badge badge-info" title="LangGraph 状态机就绪">
                  ● 可行动
                </span>
              )}
            </div>
            {(state.scene?.location || state.scene?.time || state.scene?.mood) && (
              <div className="scene-meta" style={{ marginTop: 3 }}>
                {state.scene.location && <span>📍 {state.scene.location}</span>}
                {state.scene.time && <span>🕒 {state.scene.time}</span>}
                {state.scene.mood && <span>🌫 {state.scene.mood}</span>}
              </div>
            )}
          </div>

          <div className="row" style={{ gap: 6 }}>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setWikiOpen(true)}
            >
              📚 Wiki
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setMobileSideOpen((v) => !v)}
              title="展开/收起侧栏"
            >
              角色 / 队伍
            </button>
          </div>
        </div>

        {/* 错误与 Wiki 更新提示 */}
        {(error || wikiBadge) && (
          <div style={{ padding: '8px 20px 0' }} className="stack">
            {error && (
              <div className="alert alert-error">
                <span>{error}</span>
                <button type="button" className="btn btn-ghost btn-xs" onClick={clearError}>
                  关闭
                </button>
              </div>
            )}
            {wikiBadge && (
              <div className="alert alert-info">
                <span>{wikiBadge}</span>
                <div className="row" style={{ gap: 6 }}>
                  <button type="button" className="btn btn-xs" onClick={() => setWikiOpen(true)}>
                    查看
                  </button>
                  <button type="button" className="btn btn-ghost btn-xs" onClick={clearWikiBadge}>
                    知道了
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {/* 书籍式流式日志 */}
        <div className="narrative-scroll" ref={scrollRef}>
          <div className="narrative-column">
            {messages.length === 0 && streaming.length === 0 && !isStreaming && (
              <div className="empty-state" style={{ marginTop: 40 }}>
                <div className="empty-state-title">冒险尚未揭幕</div>
                <p style={{ fontSize: 13, marginBottom: 16 }}>
                  点击下方按钮让 {gmTitle} 为你铺开第一幕场景。
                </p>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => runAction({ type: 'start' })}
                >
                  🎬 开始第一幕
                </button>
              </div>
            )}

            {messages.map((msg, idx) => {
              const key = msg.id ?? `m-${idx}`
              const checkRes = extractCheckResult(msg)

              if (checkRes) {
                return (
                  <div key={key} className="msg">
                    <CheckCard result={checkRes} animated={checkRes.request.id === lastRollId} />
                  </div>
                )
              }

              if (msg.kind === 'dm') {
                return (
                  <article key={key} className="msg msg-dm">
                    <div className="msg-speaker">
                      <span className="msg-speaker-name">{msg.name || gmTitle}</span>
                      <span>{gmTitle}</span>
                      {msg.timestamp && (
                        <span style={{ marginLeft: 'auto' }}>{formatShortTime(msg.timestamp)}</span>
                      )}
                    </div>
                    <Markdown text={msg.content} className="msg-body" />
                  </article>
                )
              }

              if (msg.kind === 'character') {
                return (
                  <article key={key} className="msg msg-character">
                    <div className="msg-speaker">
                      <span className="msg-speaker-name">{msg.name}</span>
                      <span className="badge badge-info" style={{ padding: '0 6px', fontSize: 10 }}>
                        同伴
                      </span>
                      {msg.timestamp && (
                        <span style={{ marginLeft: 'auto' }}>{formatShortTime(msg.timestamp)}</span>
                      )}
                    </div>
                    <Markdown text={msg.content} className="msg-body" />
                  </article>
                )
              }

              if (msg.kind === 'user') {
                return (
                  <article key={key} className="msg msg-user">
                    <div className="msg-speaker">
                      {msg.timestamp && <span>{formatShortTime(msg.timestamp)}</span>}
                      <span className="msg-speaker-name">{msg.name || state.persona.name}</span>
                    </div>
                    <div className="msg-body">{msg.content}</div>
                  </article>
                )
              }

              return (
                <div key={key} className="msg msg-system">
                  {msg.content}
                </div>
              )
            })}

            {/* 流式中的消息气泡 */}
            {streaming.map((bubble) => {
              if (bubble.kind === 'character') {
                return (
                  <article key={bubble.id} className="msg msg-character">
                    <div className="msg-speaker">
                      <span className="msg-speaker-name">{bubble.name}</span>
                      <span className="badge badge-info" style={{ padding: '0 6px', fontSize: 10 }}>
                        输入中
                      </span>
                    </div>
                    <Markdown text={bubble.content || ' '} className="msg-body" streaming />
                  </article>
                )
              }
              return (
                <article key={bubble.id} className="msg msg-dm">
                  <div className="msg-speaker">
                    <span className="msg-speaker-name">{bubble.name || gmTitle}</span>
                    <span>正在叙事...</span>
                  </div>
                  <Markdown text={bubble.content || ' '} className="msg-body" streaming />
                </article>
              )
            })}

            {isStreaming && progressText && (
              <div className="progress-toast">
                <span className="spinner" />
                <span>{progressText}</span>
              </div>
            )}
          </div>
        </div>

        {/* 终局门禁横幅 */}
        {isEndedLocked && (
          <div className="pending-banner" style={{ borderColor: 'rgba(239,68,68,0.45)' }}>
            <div className="row-wrap" style={{ justifyContent: 'space-between', gap: 10 }}>
              <div style={{ fontSize: 13 }}>
                <strong style={{ color: '#fca5a5' }}>🏁 终局门禁已触发：</strong>
                <span>{state.ended_reason || '主角已阵亡或战役已进入终局阶段'}</span>
              </div>
              <div className="row" style={{ gap: 8 }}>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={isStreaming || messages.length === 0}
                  onClick={undo}
                >
                  ↶ 撤销至上一回合
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={isStreaming}
                  onClick={() => runAction({ type: 'reopen' })}
                >
                  🔓 解除终局锁（后日谈）
                </button>
              </div>
            </div>
          </div>
        )}

        {/* 待检定横幅 */}
        {pendingChecks.length > 0 && (
          <div className="pending-banner">
            <div className="row" style={{ justifyContent: 'space-between', flexWrap: 'wrap' }}>
              <strong style={{ fontSize: 13, color: '#fff' }}>
                🎲 {gmTitle} 请求检定（{pendingChecks.length} 项）— 请掷骰以继续回合
              </strong>
              {pendingChecks.length > 1 && (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={isStreaming}
                  onClick={() => runAction({ type: 'roll' })}
                >
                  🎲 全部掷骰
                </button>
              )}
            </div>
            {pendingChecks.map((req) => (
              <div key={req.id} className="pending-item">
                <div style={{ fontSize: 12.5 }}>
                  <strong style={{ color: 'var(--accent-hover)' }}>{req.actor}</strong>{' '}
                  <span className="mono">{formatCheckSummary(req)}</span>
                  {req.reason && (
                    <span style={{ color: 'var(--text-secondary)', marginLeft: 8 }}>
                      · {req.reason}
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={isStreaming}
                  onClick={() => runAction({ type: 'roll', check_ids: [req.id] })}
                >
                  🎲 掷骰
                </button>
              </div>
            ))}
          </div>
        )}

        {/* 输入区与行动建议 */}
        <div className="composer">
          {suggestedActions.length > 0 && (
            <div className="chips">
              {suggestedActions.map((act, idx) => (
                <button
                  key={idx}
                  type="button"
                  className="chip"
                  disabled={isStreaming || isActionGateLocked}
                  onClick={() => runAction({ type: 'say', text: act })}
                >
                  ✦ {act}
                </button>
              ))}
            </div>
          )}

          <div className="composer-row">
            <textarea
              className="composer-textarea"
              placeholder={
                isEndedLocked
                  ? '战役终局门禁已锁定，可点击上方「撤销」或「解除终局锁」...'
                  : isRollLocked
                    ? '待检定门禁锁定中：请先在上方点击 🎲 掷骰完成检定...'
                    : `以「${state.persona.name}」的视角描述你的行动或对话（Enter 发送，Shift+Enter 换行）`
              }
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              disabled={isStreaming || isActionGateLocked}
            />
            <button
              type="button"
              className="btn btn-primary"
              style={{ height: 44, padding: '0 20px' }}
              disabled={isStreaming || isActionGateLocked || !input.trim()}
              onClick={handleSend}
            >
              {isStreaming ? <span className="spinner" /> : '发送'}
            </button>
          </div>

          <div className="composer-actions">
            <div className="row-wrap" style={{ gap: 6 }}>
              <button
                type="button"
                className="btn btn-xs"
                disabled={isStreaming || isActionGateLocked}
                onClick={() => runAction({ type: 'continue' })}
                title="让 DM 继续推进剧情"
              >
                ▶ 继续叙事
              </button>
              <button
                type="button"
                className="btn btn-xs"
                disabled={isStreaming || isActionGateLocked || messages.length === 0}
                onClick={() => runAction({ type: 'regenerate' })}
                title="重新生成最后一条回复"
              >
                ↻ 重说
              </button>
              <button
                type="button"
                className="btn btn-xs"
                disabled={isStreaming || messages.length === 0}
                onClick={undo}
                title="撤销至上一回合快照"
              >
                ↶ 撤销回合
              </button>
            </div>

            <label className="checkbox-row" style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>
              <input
                type="checkbox"
                checked={Boolean(state.auto_roll)}
                onChange={(e) => updateSettings({ auto_roll: e.target.checked })}
              />
              <span>自动掷骰</span>
            </label>
          </div>
        </div>
      </section>

      {/* 右侧角色 / 队伍 / 摘要侧栏 + 自由骰盘 */}
      <aside className={`tabletop-side${mobileSideOpen ? ' mobile-open' : ''}`}>
        <div className="tabs">
          <button
            type="button"
            className={`tab-btn${sideTab === 'sheet' ? ' active' : ''}`}
            onClick={() => setSideTab('sheet')}
          >
            角色卡
          </button>
          <button
            type="button"
            className={`tab-btn${sideTab === 'party' ? ' active' : ''}`}
            onClick={() => setSideTab('party')}
          >
            队伍（{companions.length}）
          </button>
          <button
            type="button"
            className={`tab-btn${sideTab === 'summary' ? ' active' : ''}`}
            onClick={() => setSideTab('summary')}
          >
            摘要
          </button>
        </div>

        <div className="side-body">
          {sideTab === 'sheet' && (
            <div className="stack">
              <div
                style={{
                  padding: 12,
                  borderRadius: 'var(--radius-md)',
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border-subtle)',
                }}
              >
                <div style={{ fontSize: 15, fontWeight: 700, marginBottom: 4 }}>
                  {state.persona.name}
                </div>
                {state.persona.description && (
                  <div style={{ fontSize: 12, color: 'var(--text-secondary)', whiteSpace: 'pre-wrap' }}>
                    {state.persona.description}
                  </div>
                )}
              </div>

              {state.persona.sheet ? (
                <SheetView sheet={state.persona.sheet} />
              ) : (
                <div className="field-hint">当前角色未附带数值表（自由叙事模式）。</div>
              )}
            </div>
          )}

          {sideTab === 'party' && (
            <div className="stack">
              <div className="field">
                <label className="field-label">发言调度策略</label>
                <select
                  className="select input-sm"
                  value={state.speaker_strategy}
                  onChange={(e) =>
                    updateSettings({ speaker_strategy: e.target.value as SpeakerStrategy })
                  }
                >
                  {(Object.keys(STRATEGY_LABELS) as SpeakerStrategy[]).map((key) => (
                    <option key={key} value={key}>
                      {STRATEGY_LABELS[key]}
                    </option>
                  ))}
                </select>
              </div>

              {companions.length === 0 ? (
                <div className="empty-state" style={{ padding: 24, fontSize: 12.5 }}>
                  当前为纯单人冒险，无同行 AI 同伴。
                </div>
              ) : (
                companions.map((c) => {
                  const isMuted = mutedList.includes(c.name)
                  const isDead =
                    (c.sheet?.conditions ?? []).some((cond) => cond.includes('死亡'))
                  return (
                    <div
                      key={c.name}
                      style={{
                        padding: 10,
                        borderRadius: 'var(--radius-md)',
                        background: 'var(--bg-elevated)',
                        border: '1px solid var(--border-subtle)',
                        opacity: isMuted || isDead ? 0.65 : 1,
                      }}
                      className="stack"
                    >
                      <div className="row" style={{ justifyContent: 'space-between' }}>
                        <strong style={{ fontSize: 13.5 }}>{c.name}</strong>
                        <div className="row" style={{ gap: 4 }}>
                          {isDead && <span className="badge badge-danger">阵亡</span>}
                          <span className="badge mono">
                            {Math.round((c.talkativeness ?? 0.5) * 100)}%
                          </span>
                        </div>
                      </div>
                      {c.personality && (
                        <div style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>
                          {c.personality}
                        </div>
                      )}
                      {c.sheet?.resources && Object.keys(c.sheet.resources).length > 0 && (
                        <div className="row-wrap" style={{ gap: 6 }}>
                          {Object.entries(c.sheet.resources).map(([k, r]) => (
                            <span key={k} className="badge mono" style={{ fontSize: 10 }}>
                              {k} {r.current}/{r.max}
                            </span>
                          ))}
                        </div>
                      )}
                      <div className="row" style={{ gap: 6 }}>
                        <button
                          type="button"
                          className="btn btn-xs"
                          style={{ flex: 1 }}
                          disabled={isStreaming || isDead}
                          onClick={() => runAction({ type: 'speak', character: c.name })}
                        >
                          💬 点名发言
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost btn-xs"
                          onClick={() => toggleMute(c.name)}
                        >
                          {isMuted ? '取消静音' : '静音'}
                        </button>
                      </div>
                    </div>
                  )
                })
              )}
            </div>
          )}

          {sideTab === 'summary' && (
            <div className="stack">
              <div>
                <div className="panel-title">前情摘要</div>
                <div
                  style={{
                    fontSize: 12.5,
                    color: state.summary ? 'var(--text-primary)' : 'var(--text-muted)',
                    whiteSpace: 'pre-wrap',
                    lineHeight: 1.75,
                  }}
                >
                  {state.summary || '随着回合推进，较早的剧情将自动折叠整理至此。'}
                </div>
              </div>

              {state.variables && Object.keys(state.variables).length > 0 && (
                <div>
                  <div className="panel-title">世界状态变量</div>
                  <div className="stack" style={{ gap: 4 }}>
                    {Object.entries(state.variables).map(([k, v]) => (
                      <div
                        key={k}
                        className="row"
                        style={{
                          justifyContent: 'space-between',
                          fontSize: 12,
                          padding: '4px 8px',
                          background: 'var(--bg-elevated)',
                          borderRadius: 'var(--radius-sm)',
                        }}
                      >
                        <span className="mono" style={{ color: 'var(--text-muted)' }}>
                          {k}
                        </span>
                        <span style={{ textAlign: 'right', wordBreak: 'break-all' }}>
                          {typeof v === 'object' ? JSON.stringify(v) : String(v)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div>
                <div className="panel-title">战役公开设定</div>
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', whiteSpace: 'pre-wrap' }}>
                  {state.scenario || '无'}
                </div>
              </div>
            </div>
          )}
        </div>

        {/* 自由掷骰盘 */}
        <div className="dice-tray">
          <div className="panel-title" style={{ margin: 0 }}>
            <span>🎲 自由掷骰盘</span>
          </div>
          <div className="dice-btn-grid">
            {QUICK_DICE.map((d) => (
              <button
                key={d}
                type="button"
                className="dice-btn"
                onClick={() => handleFreeDice(d)}
                title={`掷 ${d}`}
              >
                {d}
              </button>
            ))}
          </div>
          <div className="row" style={{ gap: 6 }}>
            <input
              className="input input-sm mono"
              value={customDice}
              onChange={(e) => setCustomDice(e.target.value)}
              placeholder="如 2d6+3"
              onKeyDown={(e) => {
                if (e.key === 'Enter') handleFreeDice(customDice)
              }}
            />
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => handleFreeDice(customDice)}
            >
              掷
            </button>
          </div>
        </div>
      </aside>

      {/* Wiki 抽屉 */}
      <WikiDrawer
        sessionId={state.session_id}
        sessionTitle={state.title}
        open={wikiOpen}
        onClose={() => setWikiOpen(false)}
      />
    </div>
  )
}
