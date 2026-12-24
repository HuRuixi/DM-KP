import { useCallback, useEffect, useState } from 'react'
import {
  deleteReference,
  deleteStyle,
  distillStyle,
  extractReference,
  generateUnderstanding,
  getReference,
  getWorkPacer,
  getWorkTrajectory,
  listStyles,
  retrieveReference,
  saveUnderstanding,
  setActiveStyle,
  updateWorkPacer,
  updateWorkTrajectory,
  type ReferenceWork,
  type StudioPacerState,
  type StudioTrajectoryState,
  type WorkDocument,
  type WritingStyleSkill,
} from '../../api/studio'

interface ContextTabProps {
  workId: string
  doc: WorkDocument
  onRefreshDoc: () => Promise<void>
  onNotify: (kind: 'success' | 'error' | 'info', msg: string) => void
}

export function ContextTab({ workId, doc, onRefreshDoc, onNotify }: ContextTabProps) {
  const [busy, setBusy] = useState(false)

  // 理解对齐
  const [understanding, setUnderstanding] = useState(doc.understanding || '')
  const [undSource, setUndSource] = useState<'document' | 'setting'>('document')

  // 同人参考作品
  const [refWork, setRefWork] = useState<ReferenceWork | null>(null)
  const [refTitle, setRefTitle] = useState('')
  const [refHint, setRefHint] = useState('')
  const [refPaste, setRefPaste] = useState('')

  // 二重身风格库
  const [styles, setStyles] = useState<WritingStyleSkill[]>([])
  const [distillAuthor, setDistillAuthor] = useState('')
  const [distillSource, setDistillSource] = useState<'document' | 'custom'>('document')
  const [distillText, setDistillText] = useState('')

  // 低维状态延迟轨迹（Takens 观测）
  const [trajectory, setTrajectory] = useState<StudioTrajectoryState | null>(null)
  // 相变节拍器（测试特性 Beta）
  const [pacer, setPacer] = useState<StudioPacerState | null>(null)

  useEffect(() => {
    setUnderstanding(doc.understanding || '')
  }, [doc.understanding, workId])

  const loadContextData = useCallback(async () => {
    try {
      const [refRes, styleRes, trajRes, pacerRes] = await Promise.all([
        getReference(workId),
        listStyles(),
        getWorkTrajectory(workId, 'document'),
        getWorkPacer(workId, 'document'),
      ])
      setRefWork(refRes.reference)
      setStyles(styleRes.styles)
      setTrajectory(trajRes)
      setPacer(pacerRes)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '加载上下文配置失败')
    }
  }, [workId, onNotify])

  useEffect(() => {
    void loadContextData()
  }, [loadContextData])

  useEffect(() => {
    getWorkTrajectory(workId, 'document')
      .then((res) => setTrajectory(res))
      .catch(() => undefined)
    getWorkPacer(workId, 'document')
      .then((res) => setPacer(res))
      .catch(() => undefined)
  }, [workId, doc.updated_at])

  async function handleTogglePacer(enabled: boolean) {
    setBusy(true)
    try {
      const res = await updateWorkPacer(workId, { enabled })
      setPacer(res)
      await onRefreshDoc()
      onNotify('info', enabled ? '已开启测试特性「相变节拍器」。' : '已关闭测试特性「相变节拍器」（100% 静默）。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '更新节拍器开关失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleManualPacer(manual_s: number) {
    try {
      const res = await updateWorkPacer(workId, { manual_s })
      setPacer(res)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '设置压力参数失败')
    }
  }

  async function handleClearManualPacer() {
    try {
      const res = await updateWorkPacer(workId, { clear_manual: true })
      setPacer(res)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '恢复自动评估失败')
    }
  }

  async function handleRefreshTrajectory() {
    setBusy(true)
    try {
      const res = await getWorkTrajectory(workId, 'document')
      setTrajectory(res)
      onNotify('info', '已从当前正文重新观测状态轨迹。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '刷新状态轨迹失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleToggleTrajectory(enabled: boolean) {
    setBusy(true)
    try {
      const res = await updateWorkTrajectory(workId, enabled)
      setTrajectory(res)
      await onRefreshDoc()
      onNotify('info', enabled ? '已开启低维状态轨迹参考。' : '已关闭低维状态轨迹参考（100% 静默）。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '更新轨迹开关失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleGenerateUnderstanding() {
    setBusy(true)
    try {
      const res = await generateUnderstanding(workId, undSource)
      setUnderstanding(res.understanding)
      await onRefreshDoc()
      onNotify('success', '已生成理解概括，可按需纠偏保存。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '生成理解概括失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleSaveUnderstanding() {
    setBusy(true)
    try {
      await saveUnderstanding(workId, understanding)
      await onRefreshDoc()
      onNotify('success', '已保存理解概括，将自动注入后续创作工具。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '保存理解概括失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleRetrieveRef() {
    if (!refTitle.trim()) return
    setBusy(true)
    try {
      const res = await retrieveReference(workId, refTitle.trim(), refHint.trim())
      setRefWork(res.reference)
      await onRefreshDoc()
      onNotify('success', `已检索并加载参考作品「${res.reference.title}」。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '检索参考作品失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleExtractRef() {
    if (!refPaste.trim()) return
    setBusy(true)
    try {
      const res = await extractReference(workId, refPaste.trim())
      setRefWork(res.reference)
      await onRefreshDoc()
      onNotify('success', `已从文本提炼参考作品「${res.reference.title}」。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '提炼参考作品失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleClearRef() {
    setBusy(true)
    try {
      await deleteReference(workId)
      setRefWork(null)
      await onRefreshDoc()
      onNotify('info', '已清空同人参考作品设定。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '清空失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleDistillStyle() {
    if (!distillAuthor.trim()) return
    setBusy(true)
    try {
      const res = await distillStyle(workId, {
        author: distillAuthor.trim(),
        source: distillSource,
        text: distillSource === 'custom' ? distillText : undefined,
        activate: true,
      })
      setDistillAuthor('')
      setDistillText('')
      await Promise.all([loadContextData(), onRefreshDoc()])
      onNotify('success', `已蒸馏并激活二重身风格「${res.skill.author}」。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '风格蒸馏失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleActivateStyle(author: string) {
    setBusy(true)
    try {
      await setActiveStyle(workId, author)
      await onRefreshDoc()
      onNotify('info', author ? `已激活写作风格「${author}」。` : '已关闭二重身风格注入。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '切换风格失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleDeleteStyle(author: string) {
    if (!window.confirm(`确定删除风格 skill「${author}」吗？`)) return
    setBusy(true)
    try {
      await deleteStyle(author)
      if (doc.active_style === author) {
        await setActiveStyle(workId, '')
      }
      await Promise.all([loadContextData(), onRefreshDoc()])
      onNotify('info', `已删除风格「${author}」。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '删除风格失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="stack" style={{ gap: 16 }}>
      {/* 1. 理解对齐 */}
      <div className="card stack">
        <div className="panel-title">
          <span>理解对齐 // UNDERSTANDING</span>
          <span className="badge mono">{understanding.trim() ? '已启用' : '未生成'}</span>
        </div>
        <div className="field-hint">
          让模型先复述对文本的理解，由你纠偏后再注入所有写作工具、协作流水线与共创会话。
        </div>
        <div className="row-wrap">
          <select
            className="select"
            style={{ width: 160 }}
            value={undSource}
            onChange={(e) => setUndSource(e.target.value as 'document' | 'setting')}
          >
            <option value="document">基于主文本</option>
            <option value="setting">基于设定文本</option>
          </select>
          <button
            className="btn btn-primary btn-sm"
            disabled={busy}
            onClick={handleGenerateUnderstanding}
          >
            生成理解概括
          </button>
          <button className="btn btn-sm" disabled={busy} onClick={handleSaveUnderstanding}>
            保存纠偏
          </button>
        </div>
        <textarea
          className="textarea"
          rows={5}
          value={understanding}
          onChange={(e) => setUnderstanding(e.target.value)}
          placeholder="点击「生成理解概括」，或直接手动填写对故事基调、人物关系与写作约束的要点……"
        />
      </div>

      {/* 1.5 低维状态延迟轨迹（Takens 观测） */}
      <div className="card stack">
        <div className="panel-title">
          <span>叙事惯性与低维状态轨迹 // TAKENS DELAY STRIP</span>
          <div className="row" style={{ gap: 10, alignItems: 'center' }}>
            <label className="checkbox-row" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              <input
                type="checkbox"
                checked={trajectory?.enabled ?? (doc.trajectory_enabled !== false)}
                disabled={busy}
                onChange={(e) => handleToggleTrajectory(e.target.checked)}
              />
              <span>启用状态轨迹参考</span>
            </label>
            <button
              className="btn btn-ghost btn-xs"
              disabled={busy}
              onClick={handleRefreshTrajectory}
            >
              🔄 重新观测正文
            </button>
          </div>
        </div>
        <div className="field-hint">
          实时由当前正文 / 共创定稿确定性计算（零 LLM 负担，无陈旧缓存）——修改或删减正文后轨迹立即同步更新，绝不残留旧惯性；作者明确转向或休整提示优先覆盖。
        </div>
        {trajectory && !trajectory.enabled ? (
          <div className="field-hint">已关闭状态轨迹参考（100% 静默）。</div>
        ) : !trajectory || trajectory.snapshots.length < 2 ? (
          <div className="field-hint">
            正文满 2 个自然段后自动激活轨迹观测（当前 {trajectory?.snapshots.length ?? 0} 段，保持静默）。
          </div>
        ) : (
          <div className="stack" style={{ gap: 8 }}>
            <div className="row-wrap" style={{ gap: 6 }}>
              {trajectory.snapshots.slice(-6).map((pt) => {
                const color =
                  pt.tension_s >= 0.72
                    ? '#ef4444'
                    : pt.tension_s >= 0.5
                      ? '#f59e0b'
                      : '#10b981'
                return (
                  <div
                    key={pt.step}
                    style={{
                      padding: '5px 8px',
                      borderRadius: 'var(--radius-sm)',
                      background: 'var(--bg-elevated)',
                      borderLeft: `2px solid ${color}`,
                      fontSize: 11.5,
                    }}
                  >
                    <div className="mono" style={{ color: 'var(--text-muted)', fontSize: 10.5 }}>
                      #{pt.step} · s:{pt.tension_s.toFixed(2)} · x:{pt.involvement_x.toFixed(2)}
                    </div>
                    <div style={{ color: 'var(--text-secondary)' }}>
                      {pt.mood}
                      {pt.location ? ` · ${pt.location}` : ''}
                      {pt.note ? `（${pt.note}）` : ''}
                    </div>
                  </div>
                )
              })}
            </div>
            {trajectory.strip && (
              <pre
                className="mono"
                style={{
                  margin: 0,
                  padding: '8px 10px',
                  fontSize: 11.5,
                  background: 'rgba(255,255,255,0.03)',
                  borderRadius: 'var(--radius-sm)',
                  whiteSpace: 'pre-wrap',
                  color: 'var(--text-secondary)',
                }}
              >
                {trajectory.strip}
              </pre>
            )}
          </div>
        )}
      </div>

      {/* 1.6 相变节拍器（测试特性 Beta） */}
      <div className="card stack">
        <div className="panel-title">
          <div className="row" style={{ gap: 8 }}>
            <span>相变节拍器 // PHASE-TRANSITION PACER</span>
            <span className="badge badge-warning" style={{ fontSize: 10 }}>
              测试特性 Beta
            </span>
          </div>
          <label className="checkbox-row" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            <input
              type="checkbox"
              checked={pacer?.local_enabled ?? (doc.local_pacer_enabled !== false)}
              disabled={busy}
              onChange={(e) => handleTogglePacer(e.target.checked)}
            />
            <span>启用节拍器</span>
          </label>
        </div>
        <div className="field-hint">
          依据双分岔阈值（s1=0.34 / s2=0.58）由当前正文与活跃势力进度实时评估叙事压力 s（无陈旧缓存，作者转向/休整提示优先）。
        </div>
        {pacer && !pacer.global_enabled ? (
          <div className="field-hint">已在系统设置中全局关闭测试特性「相变节拍器」（当前 100% 静默）。</div>
        ) : pacer && !pacer.enabled ? (
          <div className="field-hint">当前作品已关闭相变节拍器（100% 静默）。</div>
        ) : pacer ? (
          <div className="stack" style={{ gap: 8 }}>
            <div className="row" style={{ justifyContent: 'space-between', flexWrap: 'wrap', gap: 6 }}>
              <span className="mono" style={{ fontSize: 12.5 }}>
                压力 s = {pacer.pressure_s.toFixed(2)}
                {pacer.manual_override != null ? `（手动覆盖 · 自动=${pacer.auto_pressure_s.toFixed(2)}）` : '（自动评估）'}
              </span>
              <span className="badge">{pacer.regime_label}</span>
            </div>
            <div
              style={{
                position: 'relative',
                height: 8,
                borderRadius: 4,
                background: 'rgba(255,255,255,0.08)',
                overflow: 'hidden',
              }}
            >
              <div
                style={{
                  width: `${Math.max(4, Math.min(100, Math.round(pacer.pressure_s * 100)))}%`,
                  height: '100%',
                  background:
                    pacer.regime === 'convergence'
                      ? '#ef4444'
                      : pacer.regime === 'bifurcation'
                        ? '#f59e0b'
                        : '#10b981',
                }}
              />
              <span
                title="s1=0.34"
                style={{ position: 'absolute', left: '34%', top: 0, bottom: 0, width: 1, background: 'rgba(255,255,255,0.6)' }}
              />
              <span
                title="s2=0.58"
                style={{ position: 'absolute', left: '58%', top: 0, bottom: 0, width: 1, background: 'rgba(255,255,255,0.6)' }}
              />
            </div>
            <div className="row-wrap" style={{ gap: 8, alignItems: 'center' }}>
              <input
                type="range"
                min={0.05}
                max={0.95}
                step={0.01}
                value={pacer.pressure_s}
                onChange={(e) => handleManualPacer(Number(e.target.value))}
                style={{ flex: 1, minWidth: 160 }}
              />
              {pacer.manual_override != null && (
                <button className="btn btn-xs" onClick={handleClearManualPacer}>
                  恢复自动评估
                </button>
              )}
            </div>
            {pacer.prompt_preview && (
              <pre
                className="mono"
                style={{
                  margin: 0,
                  padding: '8px 10px',
                  fontSize: 11.5,
                  background: 'rgba(255,255,255,0.03)',
                  borderRadius: 'var(--radius-sm)',
                  whiteSpace: 'pre-wrap',
                  color: 'var(--text-secondary)',
                }}
              >
                {pacer.prompt_preview}
              </pre>
            )}
          </div>
        ) : null}
      </div>

      {/* 2. 同人模式 Reference */}
      <div className="card stack">
        <div className="panel-title">
          <span>同人模式 // REFERENCE WORK</span>
          {refWork ? (
            <span className="badge badge-info">{refWork.title}</span>
          ) : (
            <span className="badge mono">未启用</span>
          )}
        </div>
        <div className="field-hint">
          检索或提炼参考原著设定，仅作为上下文注入创作（不参与符号校验）。
        </div>

        {refWork && (
          <div className="card" style={{ background: 'var(--bg-elevated)' }}>
            <div className="row-between">
              <strong>
                {refWork.title}
                {refWork.author ? ` · ${refWork.author}` : ''}
              </strong>
              <button className="btn btn-danger btn-xs" disabled={busy} onClick={handleClearRef}>
                清空参考
              </button>
            </div>
            <div style={{ fontSize: 13, color: 'var(--text-secondary)', marginTop: 6 }}>
              {refWork.summary || '（无摘要）'}
            </div>
            {refWork.tone && (
              <div className="field-hint" style={{ marginTop: 4 }}>
                基调：{refWork.tone}
              </div>
            )}
          </div>
        )}

        <div className="row-wrap">
          <input
            className="input input-sm"
            style={{ flex: 1, minWidth: 160 }}
            value={refTitle}
            onChange={(e) => setRefTitle(e.target.value)}
            placeholder="参考作品名（联网检索）"
          />
          <input
            className="input input-sm"
            style={{ flex: 1, minWidth: 140 }}
            value={refHint}
            onChange={(e) => setRefHint(e.target.value)}
            placeholder="可选提示词（如作者/卷名）"
          />
          <button
            className="btn btn-primary btn-sm"
            disabled={busy || !refTitle.trim()}
            onClick={handleRetrieveRef}
          >
            联网检索
          </button>
        </div>

        <textarea
          className="textarea"
          rows={3}
          value={refPaste}
          onChange={(e) => setRefPaste(e.target.value)}
          placeholder="或直接粘贴原著资料/设定文本，点击下方「从文本提炼」……"
        />
        <div className="row">
          <button
            className="btn btn-sm"
            disabled={busy || !refPaste.trim()}
            onClick={handleExtractRef}
          >
            从文本提炼
          </button>
        </div>
      </div>

      {/* 3. 二重身 Style Skill */}
      <div className="card stack">
        <div className="panel-title">
          <span>二重身写作风格 // DOPPELGANGER STYLE</span>
          <span className="badge badge-accent mono">
            {doc.active_style ? `已激活：${doc.active_style}` : '未激活'}
          </span>
        </div>
        <div className="field-hint">
          将样本文本蒸馏为可复用的风格 Skill（持久化于 data/styles/），激活后自动注入本作品所有创作功能。
        </div>

        <div className="row-wrap">
          <select
            className="select"
            style={{ minWidth: 200 }}
            value={doc.active_style || ''}
            onChange={(e) => void handleActivateStyle(e.target.value)}
            disabled={busy}
          >
            <option value="">（不注入写作风格）</option>
            {styles.map((s) => (
              <option key={s.author} value={s.author}>
                {s.author}
              </option>
            ))}
          </select>
          {doc.active_style && (
            <button
              className="btn btn-xs btn-danger"
              disabled={busy}
              onClick={() => void handleDeleteStyle(doc.active_style || '')}
            >
              删除当前风格
            </button>
          )}
        </div>

        {doc.active_style &&
          (() => {
            const active = styles.find((s) => s.author === doc.active_style)
            if (!active) return null
            return (
              <div className="card" style={{ background: 'var(--bg-elevated)', fontSize: 13 }}>
                <div>
                  <strong>风格概述：</strong>
                  {active.style_summary}
                </div>
                {active.tone && (
                  <div style={{ marginTop: 4, color: 'var(--text-secondary)' }}>
                    <strong>基调与节奏：</strong>
                    {active.tone}
                    {active.sentence_rhythm ? ` / ${active.sentence_rhythm}` : ''}
                  </div>
                )}
              </div>
            )
          })()}

        <div className="row-wrap">
          <input
            className="input input-sm"
            style={{ width: 180 }}
            value={distillAuthor}
            onChange={(e) => setDistillAuthor(e.target.value)}
            placeholder="风格名称 / 作者名"
          />
          <select
            className="select"
            style={{ width: 160 }}
            value={distillSource}
            onChange={(e) => setDistillSource(e.target.value as 'document' | 'custom')}
          >
            <option value="document">从当前作品主文本蒸馏</option>
            <option value="custom">从下方样本文本蒸馏</option>
          </select>
          <button
            className="btn btn-primary btn-sm"
            disabled={busy || !distillAuthor.trim() || (distillSource === 'custom' && !distillText.trim())}
            onClick={handleDistillStyle}
          >
            蒸馏并激活
          </button>
        </div>

        {distillSource === 'custom' && (
          <textarea
            className="textarea"
            rows={4}
            value={distillText}
            onChange={(e) => setDistillText(e.target.value)}
            placeholder="粘贴目标作者或风格样本文本（建议 500 字以上）……"
          />
        )}
      </div>
    </div>
  )
}
