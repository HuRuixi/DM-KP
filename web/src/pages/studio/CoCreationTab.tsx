import { useCallback, useEffect, useState } from 'react'
import {
  applyCoCreation,
  editCoCreationTurn,
  getCoCreation,
  regenerateCoCreationTurn,
  resetCoCreation,
  runCoCreationTurn,
  type CoCreationSessionData,
  type WorkDocument,
} from '../../api/studio'

interface CoCreationTabProps {
  workId: string
  onDocUpdated: (doc: WorkDocument) => void
  onNotify: (kind: 'success' | 'error' | 'info', msg: string) => void
}

export function CoCreationTab({ workId, onDocUpdated, onNotify }: CoCreationTabProps) {
  const [session, setSession] = useState<CoCreationSessionData | null>(null)
  const [prompt, setPrompt] = useState('')
  const [useResearch, setUseResearch] = useState(false)
  const [busy, setBusy] = useState(false)
  const [editingIndex, setEditingIndex] = useState<number | null>(null)
  const [editDraft, setEditDraft] = useState('')

  const loadSession = useCallback(async () => {
    try {
      const data = await getCoCreation(workId)
      setSession(data)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '加载共创会话失败')
    }
  }, [workId, onNotify])

  useEffect(() => {
    void loadSession()
  }, [loadSession])

  async function handleSendTurn() {
    if (!prompt.trim()) return
    setBusy(true)
    try {
      const res = await runCoCreationTurn(workId, {
        user_prompt: prompt.trim(),
        use_research: useResearch,
      })
      setSession(res.session)
      setPrompt('')
      onNotify('success', `第 ${res.turn.turn_index} 轮共创已生成。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '共创生成失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleSaveEdit(turnIndex: number) {
    if (!editDraft.trim()) return
    setBusy(true)
    try {
      const res = await editCoCreationTurn(workId, turnIndex, editDraft)
      setSession(res.session)
      setEditingIndex(null)
      onNotify('success', `第 ${turnIndex} 轮修改已记录，将自动纳入后续轮次上下文。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '保存修改失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleRegenerate(turnIndex: number) {
    setBusy(true)
    try {
      const res = await regenerateCoCreationTurn(workId, turnIndex, useResearch)
      setSession(res.session)
      onNotify('info', `第 ${turnIndex} 轮已重新生成。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '重新生成失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleApply(clearAfter: boolean) {
    setBusy(true)
    try {
      const res = await applyCoCreation(workId, clearAfter)
      setSession(res.session)
      onDocUpdated(res.document)
      onNotify('success', '共创正文已追加至作品主文本！')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '同步正文失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleReset() {
    if (!window.confirm('确定清空当前共创轮次并以最新正文重新开始吗？')) return
    setBusy(true)
    try {
      const data = await resetCoCreation(workId)
      setSession(data)
      setEditingIndex(null)
      onNotify('info', '共创会话已重置。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '重置失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="stack" style={{ gap: 16 }}>
      <div className="card stack">
        <div className="row-between">
          <div className="panel-title" style={{ marginBottom: 0 }}>
            <span>共创续写 // CO-CREATION</span>
            <span className="badge mono">{session?.turn_count ?? 0} 轮</span>
          </div>
          <div className="row-wrap">
            <button
              className="btn btn-primary btn-sm"
              disabled={busy || !session?.turns.length}
              onClick={() => void handleApply(true)}
            >
              追加至正文并清空会话
            </button>
            <button className="btn btn-sm" disabled={busy} onClick={() => void handleReset()}>
              重置会话
            </button>
          </div>
        </div>
        <div className="field-hint">
          每轮输入你的剧情走向提示 → 三智能体生成段落 → 你可以直接修改任意轮次，修改版会自动成为后续生成的上下文基准。
        </div>
      </div>

      {/* 轮次时间线 */}
      <div className="stack" style={{ gap: 12 }}>
        {!session || session.turns.length === 0 ? (
          <div className="empty-state">
            <div className="empty-state-title">尚无共创轮次</div>
            <div>在下方输入第一轮剧情走向提示开始对话式共创。</div>
          </div>
        ) : (
          session.turns.map((turn, idx) => {
            const isLatest = idx === session.turns.length - 1
            const isEditing = editingIndex === turn.turn_index
            return (
              <div key={turn.turn_index} className="card stack" style={{ gap: 10 }}>
                <div className="row-between">
                  <div className="row-wrap">
                    <span className="badge mono">第 {turn.turn_index} 轮</span>
                    <strong style={{ fontSize: 13 }}>{turn.user_prompt}</strong>
                    {turn.is_edited && <span className="badge badge-accent">已人工修订</span>}
                  </div>
                  <div className="row">
                    {!isEditing && (
                      <button
                        className="btn btn-xs"
                        disabled={busy}
                        onClick={() => {
                          setEditingIndex(turn.turn_index)
                          setEditDraft(turn.final_text)
                        }}
                      >
                        编辑文段
                      </button>
                    )}
                    {isLatest && !isEditing && (
                      <button
                        className="btn btn-xs"
                        disabled={busy}
                        onClick={() => void handleRegenerate(turn.turn_index)}
                      >
                        重生成
                      </button>
                    )}
                  </div>
                </div>

                {isEditing ? (
                  <div className="stack" style={{ gap: 8 }}>
                    <textarea
                      className="textarea"
                      rows={7}
                      value={editDraft}
                      onChange={(e) => setEditDraft(e.target.value)}
                    />
                    <div className="row">
                      <button
                        className="btn btn-primary btn-xs"
                        disabled={busy}
                        onClick={() => void handleSaveEdit(turn.turn_index)}
                      >
                        保存修改
                      </button>
                      <button
                        className="btn btn-xs"
                        onClick={() => setEditingIndex(null)}
                      >
                        取消
                      </button>
                    </div>
                  </div>
                ) : (
                  <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.8, fontSize: 14 }}>
                    {turn.final_text}
                  </div>
                )}
              </div>
            )
          })
        )}
      </div>

      {/* 输入区 */}
      <div className="card stack">
        <textarea
          className="textarea"
          rows={3}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="输入下一轮走向提示（例如：主角推开地下室铁门，发现里面坐着失踪多年的旧友……）"
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
              void handleSendTurn()
            }
          }}
        />
        <div className="row-between">
          <label className="row" style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
            <input
              type="checkbox"
              checked={useResearch}
              onChange={(e) => setUseResearch(e.target.checked)}
            />
            本轮启用联网调研（耗时更长）
          </label>
          <button
            className="btn btn-primary btn-sm"
            disabled={busy || !prompt.trim()}
            onClick={() => void handleSendTurn()}
          >
            {busy ? '生成中…' : '发送并生成下一轮（Ctrl+Enter）'}
          </button>
        </div>
      </div>
    </div>
  )
}
