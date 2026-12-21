import { useState } from 'react'
import {
  collabAppend,
  collabLanguage,
  collabPlot,
  collabRedteam,
  collabResearch,
  collabRevise,
  collabSimulate,
  type PlotOutline,
  type RedteamReport,
  type ResearchBrief,
  type SimulationResult,
  type Violation,
  type WorkDocument,
} from '../../api/studio'

interface CollabTabProps {
  workId: string
  doc: WorkDocument
  onDocUpdated: (doc: WorkDocument) => void
  onNotify: (kind: 'success' | 'error' | 'info', msg: string) => void
}

export function CollabTab({ workId, doc, onDocUpdated, onNotify }: CollabTabProps) {
  const [busy, setBusy] = useState(false)
  const [mode, setMode] = useState<'continue' | 'rewrite'>('continue')
  const [queriesText, setQueriesText] = useState('')
  const [userBackground, setUserBackground] = useState('')
  const [userPlotGuidance, setUserPlotGuidance] = useState('')

  // 阶段产物
  const [brief, setBrief] = useState<ResearchBrief | null>(null)
  const [simResult, setSimResult] = useState<SimulationResult | null>(null)
  const [simContext, setSimContext] = useState('')
  const [simDepth, setSimDepth] = useState(2)

  const [outline, setOutline] = useState<PlotOutline | null>(null)
  const [draft, setDraft] = useState('')
  const [violations, setViolations] = useState<Violation[]>([])

  // 红队打回循环
  const [userFeedback, setUserFeedback] = useState('')
  const [redteamReport, setRedteamReport] = useState<RedteamReport | null>(null)

  async function handleResearch() {
    setBusy(true)
    try {
      const queries = queriesText
        .split('\n')
        .map((q) => q.trim())
        .filter(Boolean)
      const res = await collabResearch(workId, {
        user_queries: queries.length ? queries : undefined,
      })
      setBrief(res.research_brief)
      onNotify('success', '阶段 1 调研完成，可先审阅或补充背景。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '调研阶段失败')
    } finally {
      setBusy(false)
    }
  }

  function handleSkipResearch() {
    setBrief({
      topic: doc.title,
      search_queries: [],
      facts: [],
      real_world_prototypes: [],
      sources: [],
    })
    onNotify('info', '已跳过联网调研，可直接进行世界推演或情节编排。')
  }

  async function handleSimulate() {
    setBusy(true)
    try {
      const res = await collabSimulate(workId, {
        research_brief: brief || undefined,
        user_background: userBackground,
        depth: simDepth,
      })
      setSimResult(res.simulation)
      setSimContext(res.context_text)
      onNotify('success', `世界推演完成：产出 ${res.simulation.beats.length} 拍轨迹（将自动注入情节编排）。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '世界推演失败')
    } finally {
      setBusy(false)
    }
  }

  async function handlePlot() {
    const activeBrief: ResearchBrief = brief || {
      topic: doc.title,
      search_queries: [],
      facts: [],
      real_world_prototypes: [],
      sources: [],
    }
    setBusy(true)
    try {
      const res = await collabPlot(workId, {
        research_brief: activeBrief,
        user_background: userBackground,
        mode,
        simulation: simContext,
      })
      setBrief(activeBrief)
      setOutline(res.plot_outline)
      onNotify('success', '阶段 2 情节纲要已生成，可编辑后再生成正文。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '情节编排失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleLanguage() {
    if (!brief || !outline) return
    setBusy(true)
    try {
      const res = await collabLanguage(workId, {
        research_brief: brief,
        plot_outline: outline,
        user_plot_guidance: userPlotGuidance,
        mode,
      })
      setDraft(res.draft_text)
      setViolations(res.violations || [])
      setRedteamReport(null)
      onNotify('success', '阶段 3 成文完成，请审阅或打回给红队挑刺。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '成文阶段失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleRedteam() {
    if (!draft.trim()) return
    setBusy(true)
    try {
      const res = await collabRedteam(workId, {
        draft,
        user_feedback: userFeedback,
      })
      setRedteamReport(res.redteam_report)
      onNotify('info', `红队审稿完成：发现 ${res.redteam_report.issues.length} 项问题，可点击「按审稿意见修改」。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '红队挑刺失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleRevise() {
    if (!draft.trim() || !redteamReport) return
    setBusy(true)
    try {
      const res = await collabRevise(workId, {
        draft,
        redteam_report: redteamReport,
        user_feedback: userFeedback,
      })
      setDraft(res.draft_text)
      setViolations(res.violations || [])
      onNotify('success', '已按红队审稿报告修订成文。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '修订成文失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleAppendDraft() {
    if (!draft.trim()) return
    setBusy(true)
    try {
      const updated = await collabAppend(workId, draft)
      onDocUpdated(updated)
      onNotify('success', '已将定稿追加到作品主文本！')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '追加到正文失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="stack" style={{ gap: 16 }}>
      {/* 顶部配置 */}
      <div className="card stack">
        <div className="panel-title">
          <span>三智能体协作流水线 // COLLAB PIPELINE</span>
          <div className="row">
            {doc.active_style && <span className="badge badge-accent">风格：{doc.active_style}</span>}
            {doc.has_reference && <span className="badge badge-info">同人：{doc.reference_title}</span>}
          </div>
        </div>
        <div className="row-wrap">
          <select
            className="select"
            style={{ width: 140 }}
            value={mode}
            onChange={(e) => setMode(e.target.value as 'continue' | 'rewrite')}
          >
            <option value="continue">协作续写</option>
            <option value="rewrite">协作改写</option>
          </select>
          <span className="field-hint">
            ResearchAgent（调研）→ 可选 WorldSimulation（推演）→ PlotAgent（编排）→ LanguageAgent（成文）→ Redteam（打回修改）
          </span>
        </div>
      </div>

      {/* 阶段 1：调研 */}
      <div className="card stack">
        <div className="panel-title">
          <span>01 // 联网调研（ResearchAgent）</span>
          {brief && <span className="badge badge-success">已就绪</span>}
        </div>
        <textarea
          className="textarea"
          rows={2}
          value={queriesText}
          onChange={(e) => setQueriesText(e.target.value)}
          placeholder="可选：自定义检索词（每行一条），留空由 ResearchAgent 自动提取……"
        />
        <div className="row-wrap">
          <button className="btn btn-primary btn-sm" disabled={busy} onClick={handleResearch}>
            运行联网调研
          </button>
          <button className="btn btn-sm" disabled={busy} onClick={handleSkipResearch}>
            跳过调研
          </button>
        </div>
        {brief && brief.facts.length > 0 && (
          <div className="card" style={{ background: 'var(--bg-elevated)', fontSize: 13 }}>
            <strong>调研要点（{brief.topic}）：</strong>
            <ul style={{ margin: '6px 0 0 18px' }}>
              {brief.facts.map((f, i) => (
                <li key={i}>{f}</li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {/* 可选前置：世界推演 */}
      <div className="card stack">
        <div className="panel-title">
          <span>01.5 // 世界推演（WorldSimulation · 可选）</span>
          {simResult && (
            <span className="badge badge-info mono">
              {simResult.beats.length} 拍 · 探索 {simResult.lines_explored} / 剪枝 {simResult.lines_pruned}
            </span>
          )}
        </div>
        <div className="row-wrap">
          <label className="row" style={{ fontSize: 13 }}>
            推演步数：
            <input
              type="number"
              className="input input-sm"
              style={{ width: 70 }}
              min={1}
              max={5}
              value={simDepth}
              onChange={(e) => setSimDepth(Number(e.target.value) || 2)}
            />
          </label>
          <button className="btn btn-sm" disabled={busy} onClick={handleSimulate}>
            运行束搜索推演
          </button>
        </div>
        {simContext && (
          <textarea
            className="textarea"
            rows={4}
            value={simContext}
            onChange={(e) => setSimContext(e.target.value)}
          />
        )}
      </div>

      {/* 阶段 2：情节编排 */}
      <div className="card stack">
        <div className="panel-title">
          <span>02 // 情节编排（PlotAgent）</span>
          {outline && <span className="badge badge-success">已生成</span>}
        </div>
        <textarea
          className="textarea"
          rows={2}
          value={userBackground}
          onChange={(e) => setUserBackground(e.target.value)}
          placeholder="可选：补充背景约束、改写指导或期望走向……"
        />
        <div className="row">
          <button className="btn btn-primary btn-sm" disabled={busy} onClick={handlePlot}>
            生成情节纲要
          </button>
        </div>
        {outline && (
          <div className="stack" style={{ gap: 8 }}>
            <label className="field-label">情节走向（可直接编辑）</label>
            <textarea
              className="textarea"
              rows={3}
              value={outline.plot_direction}
              onChange={(e) => setOutline({ ...outline, plot_direction: e.target.value })}
            />
            <label className="field-label">场景节拍（每行一拍）</label>
            <textarea
              className="textarea"
              rows={4}
              value={outline.scene_beats.join('\n')}
              onChange={(e) =>
                setOutline({
                  ...outline,
                  scene_beats: e.target.value
                    .split('\n')
                    .map((s) => s.trim())
                    .filter(Boolean),
                })
              }
            />
          </div>
        )}
      </div>

      {/* 阶段 3：语言润色成文 + 阶段 4 红队 */}
      <div className="card stack">
        <div className="panel-title">
          <span>03 // 成文与红队审校（LanguageAgent + RedteamAgent）</span>
          {draft && (
            <span className={`badge ${violations.length ? 'badge-warning' : 'badge-success'}`}>
              {violations.length ? `${violations.length} 项校验提示` : '符号校验通过'}
            </span>
          )}
        </div>
        <input
          className="input input-sm"
          value={userPlotGuidance}
          onChange={(e) => setUserPlotGuidance(e.target.value)}
          placeholder="可选：对文风、节奏或细节的补充导引……"
        />
        <div className="row-wrap">
          <button
            className="btn btn-primary btn-sm"
            disabled={busy || !outline}
            onClick={handleLanguage}
          >
            生成成文
          </button>
          {draft && (
            <button className="btn btn-sm" disabled={busy} onClick={handleAppendDraft}>
              采纳并追加至作品正文
            </button>
          )}
        </div>

        {draft && (
          <>
            <textarea
              className="textarea"
              rows={10}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
            />
            {violations.length > 0 && (
              <div className="alert alert-info">
                <div className="stack" style={{ gap: 4 }}>
                  <strong>符号逻辑校验提示：</strong>
                  {violations.map((v, i) => (
                    <div key={i} style={{ fontSize: 12 }}>
                      [{v.severity}] {v.type}：{v.description}
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="card stack" style={{ background: 'var(--bg-elevated)' }}>
              <div className="panel-title">
                <span>04 // 打回挑刺（RedteamAgent）</span>
              </div>
              <textarea
                className="textarea"
                rows={2}
                value={userFeedback}
                onChange={(e) => setUserFeedback(e.target.value)}
                placeholder="输入不满意的地方或修改意见，交给红队审稿并修订……"
              />
              <div className="row-wrap">
                <button className="btn btn-sm" disabled={busy} onClick={handleRedteam}>
                  红队挑刺
                </button>
                <button
                  className="btn btn-primary btn-sm"
                  disabled={busy || !redteamReport}
                  onClick={handleRevise}
                >
                  按红队报告修订成文
                </button>
              </div>
              {redteamReport && (
                <div style={{ fontSize: 13 }}>
                  <strong>修订方案：</strong>
                  {redteamReport.revision_plan}
                  {redteamReport.issues.length > 0 && (
                    <ul style={{ margin: '6px 0 0 18px' }}>
                      {redteamReport.issues.map((iss, i) => (
                        <li key={i}>
                          [{iss.aspect}] {iss.description} → {iss.suggestion}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  )
}
