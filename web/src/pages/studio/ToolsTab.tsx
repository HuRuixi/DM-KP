import { useState } from 'react'
import {
  runContinue,
  runCouncil,
  runImagePrompts,
  runOptimize,
  runSettingFeedback,
  type ContinuationResult,
  type CouncilReport,
  type ImagePromptItem,
  type WorkDocument,
} from '../../api/studio'
import { MarkdownView } from './MarkdownView'

interface ToolsTabProps {
  workId: string
  doc: WorkDocument
  onRefreshDoc: () => Promise<void>
  onNotify: (kind: 'success' | 'error' | 'info', msg: string) => void
}

type ToolKind = 'feedback' | 'continue' | 'optimize' | 'image' | 'council'

export function ToolsTab({ workId, doc, onRefreshDoc, onNotify }: ToolsTabProps) {
  const [tool, setTool] = useState<ToolKind>('feedback')
  const [busy, setBusy] = useState(false)

  // 设定评价
  const [feedbackInput, setFeedbackInput] = useState('')
  const [feedbackResult, setFeedbackResult] = useState('')

  // 续写
  const [contTemp, setContTemp] = useState(0.8)
  const [contAppend, setContAppend] = useState(false)
  const [contResult, setContResult] = useState<ContinuationResult | null>(null)

  // 优化
  const [optSelected, setOptSelected] = useState('')
  const [optUseDoc, setOptUseDoc] = useState(true)
  const [optReplace, setOptReplace] = useState(false)
  const [optResult, setOptResult] = useState<ContinuationResult | null>(null)

  // 文生图
  const [imgText, setImgText] = useState('')
  const [imgType, setImgType] = useState<'概念图' | '角色' | '场景' | '氛围板'>('场景')
  const [imgModel, setImgModel] = useState<'midjourney' | 'gpt-image'>('midjourney')
  const [imgCount, setImgCount] = useState(3)
  const [imgPrompts, setImgPrompts] = useState<ImagePromptItem[]>([])

  // 集群审议
  const [councilResult, setCouncilResult] = useState<CouncilReport | null>(null)

  async function handleFeedback() {
    setBusy(true)
    try {
      const res = await runSettingFeedback(workId, feedbackInput.trim() || undefined)
      setFeedbackResult(res.feedback)
      onNotify('success', '设定评价已生成。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '设定评价失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleContinue() {
    setBusy(true)
    try {
      const res = await runContinue(workId, {
        temperature: contTemp,
        append: contAppend,
      })
      setContResult(res)
      if (res.appended) await onRefreshDoc()
      onNotify('success', res.appended ? '续写完成并已追加到主文本。' : '续写完成。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '续写失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleOptimize() {
    if (!optSelected.trim()) {
      onNotify('error', '请先粘贴需要优化的段落。')
      return
    }
    setBusy(true)
    try {
      const res = await runOptimize(workId, {
        selected_text: optSelected,
        use_document_context: optUseDoc,
        replace: optReplace,
      })
      setOptResult(res)
      if (res.replaced) {
        await onRefreshDoc()
        onNotify('success', '优化完成并已替换主文本中对应段落。')
      } else if (optReplace) {
        onNotify('info', `优化完成，但未自动替换（主文本匹配 ${res.match_count ?? 0} 次）。`)
      } else {
        onNotify('success', '优化完成。')
      }
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '优化失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleImagePrompts() {
    setBusy(true)
    try {
      const res = await runImagePrompts(workId, {
        text: imgText.trim() || undefined,
        image_type: imgType,
        target_model: imgModel,
        count: imgCount,
      })
      setImgPrompts(res.prompts)
      onNotify('success', `已生成 ${res.prompts.length} 条提示词。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '生成提示词失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleCouncil() {
    setBusy(true)
    try {
      const res = await runCouncil(workId)
      setCouncilResult(res)
      onNotify('success', `集群审议完成，综合评分 ${res.overall_score}/10。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '集群审议失败')
    } finally {
      setBusy(false)
    }
  }

  function copyText(text: string) {
    void navigator.clipboard.writeText(text).then(
      () => onNotify('success', '已复制到剪贴板。'),
      () => onNotify('error', '复制失败，请手动选中复制。'),
    )
  }

  return (
    <div className="stack">
      <div className="card" style={{ padding: '8px 14px' }}>
        <div className="tabs" style={{ borderBottom: 'none', padding: 0 }}>
          {(
            [
              ['feedback', '设定评价'],
              ['continue', '自动续写'],
              ['optimize', '写作优化'],
              ['image', '文生图提示词'],
              ['council', '集群审议'],
            ] as [ToolKind, string][]
          ).map(([key, label]) => (
            <button
              key={key}
              className={`tab-btn ${tool === key ? 'active' : ''}`}
              onClick={() => setTool(key)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* 1. 设定评价 */}
      {tool === 'feedback' && (
        <div className="card stack">
          <div className="panel-title">
            <span>设定评价（SettingFeedbackAgent）</span>
            <span className="field-hint">留空则默认评审当前作品的设定甲板文本（{doc.setting_text.length} 字）</span>
          </div>
          <textarea
            className="textarea"
            style={{ minHeight: 110 }}
            value={feedbackInput}
            onChange={(e) => setFeedbackInput(e.target.value)}
            placeholder="可选：临时填入待评审的设定文本（留空使用设定甲板）……"
          />
          <div className="row">
            <button className="btn btn-primary btn-sm" onClick={handleFeedback} disabled={busy}>
              {busy && <span className="spinner" />}
              开始评审
            </button>
          </div>
          {feedbackResult && (
            <div className="card" style={{ background: 'var(--bg-elevated)' }}>
              <MarkdownView text={feedbackResult} />
            </div>
          )}
        </div>
      )}

      {/* 2. 自动续写 */}
      {tool === 'continue' && (
        <div className="card stack">
          <div className="panel-title">
            <span>自动续写（ContinuationAgent · Reflection + 符号校验）</span>
            <span className="badge mono">正文 {doc.word_count} 字</span>
          </div>
          <div className="row-wrap">
            <label className="row" style={{ fontSize: 12.5 }}>
              <span style={{ color: 'var(--text-secondary)' }}>创意度</span>
              <input
                type="range"
                min="0.1"
                max="1.4"
                step="0.1"
                value={contTemp}
                onChange={(e) => setContTemp(Number(e.target.value))}
                style={{ accentColor: 'var(--accent)' }}
              />
              <span className="mono">{contTemp.toFixed(1)}</span>
            </label>
            <label className="checkbox-row">
              <input
                type="checkbox"
                checked={contAppend}
                onChange={(e) => setContAppend(e.target.checked)}
              />
              <span>完成后直接追加到主文本</span>
            </label>
            <div className="spacer" />
            <button className="btn btn-primary btn-sm" onClick={handleContinue} disabled={busy}>
              {busy && <span className="spinner" />}
              生成续写
            </button>
          </div>
          {contResult && (
            <div className="stack">
              <div className="row-wrap">
                <span className={`badge ${contResult.is_valid ? 'badge-success' : 'badge-warning'}`}>
                  {contResult.is_valid ? '校验通过' : `存在 ${contResult.violations.length} 条提示`}
                </span>
                <span className="badge mono">迭代 {contResult.iterations} 轮</span>
                <button className="btn btn-xs" onClick={() => copyText(contResult.text)}>
                  复制
                </button>
              </div>
              <div className="card serif" style={{ background: 'var(--bg-elevated)', whiteSpace: 'pre-wrap', lineHeight: 1.9 }}>
                {contResult.text}
              </div>
              {contResult.violations.length > 0 && (
                <div className="stack">
                  {contResult.violations.map((v, i) => (
                    <div key={i} className="alert alert-warning">
                      <div>
                        <strong>[{v.severity} · {v.type}]</strong> {v.description}
                        {v.suggestion && <div className="field-hint">建议：{v.suggestion}</div>}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* 3. 写作优化 */}
      {tool === 'optimize' && (
        <div className="card stack">
          <div className="panel-title">
            <span>写作优化（WritingOptimizer）</span>
          </div>
          <textarea
            className="textarea serif"
            style={{ minHeight: 140 }}
            value={optSelected}
            onChange={(e) => setOptSelected(e.target.value)}
            placeholder="粘贴主文本中需要润色优化的段落……"
          />
          <div className="row-wrap">
            <label className="checkbox-row">
              <input
                type="checkbox"
                checked={optUseDoc}
                onChange={(e) => setOptUseDoc(e.target.checked)}
              />
              <span>结合整篇文档上下文校验</span>
            </label>
            <label className="checkbox-row">
              <input
                type="checkbox"
                checked={optReplace}
                onChange={(e) => setOptReplace(e.target.checked)}
              />
              <span>唯一匹配时直接替换原文</span>
            </label>
            <div className="spacer" />
            <button className="btn btn-primary btn-sm" onClick={handleOptimize} disabled={busy}>
              {busy && <span className="spinner" />}
              开始优化
            </button>
          </div>
          {optResult && (
            <div className="stack">
              <div className="row-wrap">
                <span className={`badge ${optResult.is_valid ? 'badge-success' : 'badge-warning'}`}>
                  {optResult.is_valid ? '校验通过' : `违规 ${optResult.violations.length} 条`}
                </span>
                {optResult.replaced && <span className="badge badge-info">已替换原文</span>}
                <button className="btn btn-xs" onClick={() => copyText(optResult.text)}>
                  复制
                </button>
              </div>
              <div className="card serif" style={{ background: 'var(--bg-elevated)', whiteSpace: 'pre-wrap', lineHeight: 1.9 }}>
                {optResult.text}
              </div>
            </div>
          )}
        </div>
      )}

      {/* 4. 文生图提示词 */}
      {tool === 'image' && (
        <div className="card stack">
          <div className="panel-title">
            <span>文生图提示词（ImagePromptAgent）</span>
            <span className="field-hint">留空则优先使用设定甲板，否则取主文本开头</span>
          </div>
          <textarea
            className="textarea"
            style={{ minHeight: 100 }}
            value={imgText}
            onChange={(e) => setImgText(e.target.value)}
            placeholder="可选：输入要生图的场景或角色段落……"
          />
          <div className="row-wrap">
            <select
              className="select input-sm"
              style={{ width: 120 }}
              value={imgType}
              onChange={(e) => setImgType(e.target.value as typeof imgType)}
            >
              <option value="场景">场景</option>
              <option value="角色">角色</option>
              <option value="概念图">概念图</option>
              <option value="氛围板">氛围板</option>
            </select>
            <select
              className="select input-sm"
              style={{ width: 140 }}
              value={imgModel}
              onChange={(e) => setImgModel(e.target.value as typeof imgModel)}
            >
              <option value="midjourney">Midjourney</option>
              <option value="gpt-image">GPT-Image</option>
            </select>
            <select
              className="select input-sm"
              style={{ width: 90 }}
              value={imgCount}
              onChange={(e) => setImgCount(Number(e.target.value))}
            >
              {[1, 2, 3, 4, 5, 6].map((n) => (
                <option key={n} value={n}>
                  {n} 条
                </option>
              ))}
            </select>
            <div className="spacer" />
            <button className="btn btn-primary btn-sm" onClick={handleImagePrompts} disabled={busy}>
              {busy && <span className="spinner" />}
              生成提示词
            </button>
          </div>
          {imgPrompts.length > 0 && (
            <div className="stack">
              {imgPrompts.map((item, idx) => (
                <div key={idx} className="studio-prompt-card">
                  <div className="row-wrap">
                    <span className="badge badge-accent">#{idx + 1}</span>
                    <span className="badge mono">{item.target_model}</span>
                    <span className="badge mono">{item.aspect_ratio}</span>
                    {item.style_notes && <span className="badge">{item.style_notes}</span>}
                    <div className="spacer" />
                    <button className="btn btn-xs" onClick={() => copyText(item.prompt)}>
                      复制正向提示词
                    </button>
                  </div>
                  <div className="studio-prompt-text">{item.prompt}</div>
                  {item.negative_prompt && (
                    <div className="field-hint mono">反向：{item.negative_prompt}</div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* 5. 集群审议 */}
      {tool === 'council' && (
        <div className="card stack">
          <div className="panel-title">
            <span>集群审议（EditorCouncilAgent · 5 位编辑并行 + 主编聚合）</span>
            <button className="btn btn-primary btn-sm" onClick={handleCouncil} disabled={busy}>
              {busy && <span className="spinner" />}
              发起集群审议
            </button>
          </div>
          {!councilResult ? (
            <div className="field-hint">将对当前作品主文本（{doc.word_count} 字）从情节结构、人物塑造、文风语言、设定一致性、节奏张力 5 个维度并行评审。</div>
          ) : (
            <div className="stack">
              <div className="alert alert-info">
                <div>
                  <div className="row-wrap" style={{ marginBottom: 6 }}>
                    <span className="badge badge-gold mono">综合评分 {councilResult.overall_score}/10</span>
                    <strong>主编总评</strong>
                  </div>
                  <div>{councilResult.overall_assessment}</div>
                </div>
              </div>

              {councilResult.revision_guidance && (
                <div className="card" style={{ background: 'var(--bg-elevated)' }}>
                  <div className="panel-title">
                    <span>改写指导</span>
                    <button className="btn btn-xs" onClick={() => copyText(councilResult.revision_guidance)}>
                      复制
                    </button>
                  </div>
                  <div style={{ whiteSpace: 'pre-wrap', fontSize: 13.5 }}>{councilResult.revision_guidance}</div>
                </div>
              )}

              <div className="grid-2">
                <div className="card" style={{ background: 'var(--bg-elevated)' }}>
                  <div className="panel-title">共识优点</div>
                  <ul style={{ margin: 0, paddingLeft: 18 }}>
                    {councilResult.key_strengths.map((s, i) => (
                      <li key={i} style={{ marginBottom: 4 }}>{s}</li>
                    ))}
                  </ul>
                </div>
                <div className="card" style={{ background: 'var(--bg-elevated)' }}>
                  <div className="panel-title">优先解决问题</div>
                  <ul style={{ margin: 0, paddingLeft: 18 }}>
                    {councilResult.prioritized_issues.map((it, i) => (
                      <li key={i} style={{ marginBottom: 6 }}>
                        <span className="badge" style={{ marginRight: 6 }}>{it.aspect}</span>
                        {it.description}
                        {it.suggestion && (
                          <div className="field-hint">建议：{it.suggestion}</div>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              </div>

              <div className="stack">
                <div className="panel-title">分维度编辑意见（{councilResult.editor_reviews.length}）</div>
                {councilResult.editor_reviews.map((rev, i) => (
                  <details key={i} className="card" style={{ background: 'var(--bg-elevated)', padding: '10px 14px' }}>
                    <summary style={{ cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 8 }}>
                      <strong>{rev.editor_role}</strong>
                      <span className="badge">{rev.aspect}</span>
                      <span className="badge badge-gold mono">{rev.score}/10</span>
                    </summary>
                    <div className="stack" style={{ marginTop: 10 }}>
                      <div style={{ fontSize: 13 }}>{rev.overall_assessment}</div>
                      {rev.issues.map((iss, j) => (
                        <div key={j} className="field-hint">
                          • [{iss.aspect}] {iss.description}（建议：{iss.suggestion}）
                        </div>
                      ))}
                    </div>
                  </details>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
