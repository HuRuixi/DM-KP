import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  createSession,
  createSheetFromTemplate,
  forgeCardFromText,
  generateProceduralSeed,
  getExperimentalFeatures,
  getModule,
  listCharacters,
  listModules,
  listPresetWikis,
  listProceduralSeeds,
  listRulesetTemplates,
  listRulesets,
  listWorksSafe,
  randomSheet,
  validateRulesetSheet,
} from '../api/client'
import type {
  BudgetValidationResult,
  CharacterCard,
  CharacterSheet,
  ModuleDetail,
  ModuleSummary,
  PrepMode,
  PresetWikiSummary,
  ProceduralArchetype,
  ProceduralSeedResult,
  RoleTemplateSummary,
  RulesetInfo,
  SpeakerStrategy,
} from '../api/types'
import { SheetEditor } from '../components/SheetEditor'
import { STRATEGY_LABELS, formatRuleset } from '../lib/labels'

const STEPS = [
  '规则集',
  '剧本 / 背景',
  '主角建卡',
  'AI 同伴',
  '选项与开团',
]

export default function NewSessionPage() {
  const navigate = useNavigate()
  const [step, setStep] = useState(0)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [rulesets, setRulesets] = useState<RulesetInfo[]>([])
  const [modules, setModules] = useState<ModuleSummary[]>([])
  const [cards, setCards] = useState<CharacterCard[]>([])
  const [works, setWorks] = useState<{ id: string; title: string }[]>([])
  const [presetWikis, setPresetWikis] = useState<PresetWikiSummary[]>([])

  // 向导状态
  const [ruleset, setRuleset] = useState('coc7')
  const [scenarioMode, setScenarioMode] = useState<'module' | 'custom'>('module')
  const [selectedModuleId, setSelectedModuleId] = useState<string>('')
  const [moduleDetail, setModuleDetail] = useState<ModuleDetail | null>(null)

  const [title, setTitle] = useState('')
  const [scenario, setScenario] = useState('')
  const [pcName, setPcName] = useState('林墨')
  const [pcDesc, setPcDesc] = useState('')
  const [pcSheet, setPcSheet] = useState<CharacterSheet | null>(null)
  const [savePcToLib, setSavePcToLib] = useState(false)
  const [forgeText, setForgeText] = useState('')
  const [showForge, setShowForge] = useState(false)

  const [selectedCardNames, setSelectedCardNames] = useState<string[]>([])
  const [includeModuleCompanions, setIncludeModuleCompanions] = useState(true)

  const [speakerStrategy, setSpeakerStrategy] = useState<SpeakerStrategy>('natural')
  const [prepMode, setPrepMode] = useState<PrepMode>('structured')
  const [autoRoll, setAutoRoll] = useState(false)
  const [seedWiki, setSeedWiki] = useState(true)
  const [pacerEnabled, setPacerEnabled] = useState(true)
  const [presetWikiId, setPresetWikiId] = useState('')
  const [importWorkId, setImportWorkId] = useState('')

  // RED 职业建卡模板与预算校验
  const [templates, setTemplates] = useState<RoleTemplateSummary[]>([])
  const [selectedRole, setSelectedRole] = useState('')
  const [validationResult, setValidationResult] = useState<BudgetValidationResult | null>(null)

  // 程序化开局种子（Tracery 悬念起笔）
  const [seedArchetypes, setSeedArchetypes] = useState<ProceduralArchetype[]>([])
  const [selectedArchetypeId, setSelectedArchetypeId] = useState('')
  const [seedBusy, setSeedBusy] = useState(false)
  const [seedResult, setSeedResult] = useState<ProceduralSeedResult | null>(null)
  const [cliffhangerEnabled, setCliffhangerEnabled] = useState(false)
  const [cliffhangerPrefill, setCliffhangerPrefill] = useState('')

  useEffect(() => {
    let active = true
    Promise.all([
      listRulesets().catch(() => []),
      listModules().catch(() => []),
      listCharacters().catch(() => []),
      listWorksSafe(),
      listPresetWikis().catch(() => []),
      getExperimentalFeatures().catch(() => ({ phase_pacer_enabled: true })),
    ])
      .then(([rs, mods, cs, ws, pws, feats]) => {
        if (!active) return
        setPacerEnabled(Boolean(feats.phase_pacer_enabled))
        setRulesets(rs)
        const initialRs = rs.length > 0 ? rs[0].id : 'coc7'
        if (rs.length > 0) setRuleset(initialRs)
        if (!mods.some((m) => m.ruleset === initialRs)) setScenarioMode('custom')
        setModules(mods)
        setCards(cs)
        setWorks(ws)
        setPresetWikis(pws)
        const matched = pws.find((p) => p.ruleset === initialRs)
        if (matched) setPresetWikiId(matched.id)
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    const matched = presetWikis.find((p) => p.ruleset === ruleset)
    setPresetWikiId(matched ? matched.id : '')
  }, [ruleset, presetWikis])

  useEffect(() => {
    let active = true
    listProceduralSeeds(ruleset)
      .then((res) => {
        if (!active) return
        const list = res.archetypes ?? []
        setSeedArchetypes(list)
        setSelectedArchetypeId((prev) =>
          list.some((a) => a.id === prev) ? prev : list[0]?.id ?? '',
        )
      })
      .catch(() => {
        if (active) {
          setSeedArchetypes([])
          setSelectedArchetypeId('')
        }
      })
    return () => {
      active = false
    }
  }, [ruleset])

  const isRedRuleset = ruleset === 'cpred' || ruleset === 'cpred2049'

  useEffect(() => {
    setValidationResult(null)
    if (!isRedRuleset) {
      setTemplates([])
      setSelectedRole('')
      return
    }
    let active = true
    listRulesetTemplates(ruleset)
      .then((res) => {
        if (!active) return
        const list = Array.isArray(res) ? res : ((res as unknown as { templates?: RoleTemplateSummary[] })?.templates ?? [])
        setTemplates(list)
        if (list.length > 0) {
          setSelectedRole(list[0].id)
        } else {
          setSelectedRole('')
        }
      })
      .catch(() => {
        if (active) {
          setTemplates([])
          setSelectedRole('')
        }
      })
    return () => {
      active = false
    }
  }, [ruleset, isRedRuleset])

  const filteredModules = modules.filter((m) => m.ruleset === ruleset)

  const selectModule = async (modId: string) => {
    setSelectedModuleId(modId)
    setError(null)
    try {
      const detail = await getModule(modId)
      // 严禁读取或保存 secrets，后端创建会话时根据 module_id 自动加载
      setModuleDetail(detail)
      if (modId === 'cpred2049_101_v02') {
        setPrepMode('open_world')
        setSeedWiki(false)
      }
      setTitle(detail.title)
      setScenario(detail.scenario)
      if (detail.persona) {
        setPcName(detail.persona.name || '调查员')
        setPcDesc(detail.persona.description || '')
        if (detail.persona.sheet) {
          setPcSheet(detail.persona.sheet)
        }
      }
      setIncludeModuleCompanions(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载模组详情失败')
    }
  }

  const handleGenerateSeed = async () => {
    if (seedBusy) return
    setSeedBusy(true)
    setError(null)
    try {
      const res = await generateProceduralSeed({
        ruleset,
        archetype_id: selectedArchetypeId || undefined,
        pc_name: pcName.trim() || undefined,
      })
      setSeedResult(res)
      const combinedScenario = [res.pinned_context?.trim(), res.opening_scene?.trim()]
        .filter(Boolean)
        .join('\n\n')
      setScenario(combinedScenario)
      setCliffhangerPrefill(res.cliffhanger_prefill ?? '')
      setCliffhangerEnabled(Boolean(res.cliffhanger_prefill?.trim()))
    } catch (err) {
      setError(err instanceof Error ? err.message : '生成程序化开局种子失败')
    } finally {
      setSeedBusy(false)
    }
  }

  const handleRandomSheet = async () => {
    setBusy(true)
    setError(null)
    setValidationResult(null)
    try {
      const sheet = await randomSheet(ruleset, pcName.trim() || '主角')
      setPcSheet(sheet)
    } catch (err) {
      setError(err instanceof Error ? err.message : '随机建卡失败')
    } finally {
      setBusy(false)
    }
  }

  const handleApplyTemplate = async () => {
    if (!selectedRole) return
    setBusy(true)
    setError(null)
    setValidationResult(null)
    try {
      const sheet = await createSheetFromTemplate(ruleset, {
        role_id: selectedRole,
        name: pcName.trim() || '主角',
      })
      setPcSheet(sheet)
    } catch (err) {
      setError(err instanceof Error ? err.message : '应用职业模板失败')
    } finally {
      setBusy(false)
    }
  }

  const handleValidateSheet = async () => {
    if (!pcSheet) return
    setBusy(true)
    setError(null)
    try {
      const result = await validateRulesetSheet(ruleset, {
        ...pcSheet,
        name: pcName.trim() || pcSheet.name,
      })
      setValidationResult(result)
    } catch (err) {
      setError(err instanceof Error ? err.message : '校验角色表预算失败')
    } finally {
      setBusy(false)
    }
  }

  const handleForgePc = async () => {
    if (!forgeText.trim()) return
    setBusy(true)
    setError(null)
    try {
      const forged = await forgeCardFromText(forgeText.trim())
      setPcName(forged.name || pcName)
      setPcDesc([forged.personality, forged.description].filter(Boolean).join('\n'))
      if (forged.sheet) setPcSheet(forged.sheet)
      setShowForge(false)
      setForgeText('')
    } catch (err) {
      setError(err instanceof Error ? err.message : '设定直出失败')
    } finally {
      setBusy(false)
    }
  }

  const toggleCard = (name: string) => {
    setSelectedCardNames((prev) =>
      prev.includes(name) ? prev.filter((n) => n !== name) : [...prev, name],
    )
  }

  const handleCreate = async () => {
    setBusy(true)
    setError(null)
    try {
      const companions: (string | CharacterCard)[] = []
      if (scenarioMode === 'module' && includeModuleCompanions && moduleDetail?.companions?.length) {
        companions.push(...moduleDetail.companions)
      }
      for (const n of selectedCardNames) {
        companions.push(n)
      }

      const finalTitle =
        title.trim() ||
        (scenarioMode === 'module' && moduleDetail ? moduleDetail.title : `${pcName}的冒险`)

      const armedCliffhanger =
        scenarioMode === 'custom' && cliffhangerEnabled && cliffhangerPrefill.trim().length > 0

      const res = await createSession({
        title: finalTitle,
        ruleset,
        module_id: scenarioMode === 'module' ? selectedModuleId || undefined : undefined,
        scenario: scenario.trim(),
        persona: {
          name: pcName.trim() || '主角',
          description: pcDesc.trim(),
          sheet: pcSheet ? { ...pcSheet, name: pcName.trim() || pcSheet.name } : null,
        },
        save_persona_to_library: savePcToLib,
        companions,
        speaker_strategy: speakerStrategy,
        prep_mode: prepMode,
        pacer_enabled: pacerEnabled,
        ...(armedCliffhanger
          ? {
              humanizer: {
                enabled: true,
                framing: {
                  opening_cliffhanger_enabled: true,
                  opening_cliffhanger_prefill: cliffhangerPrefill.trim(),
                },
              },
            }
          : {}),
        auto_roll: autoRoll,
        seed_wiki: seedWiki,
        preset_wiki_id: presetWikiId || undefined,
        import_work_id: importWorkId || undefined,
      })
      navigate(`/play/${encodeURIComponent(res.session_id)}?autostart=1`)
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建会话失败')
      setBusy(false)
    }
  }

  return (
    <main className="page-container page-container--narrow">
      <div className="page-header">
        <div>
          <div className="page-eyebrow">NEW CAMPAIGN // WIZARD</div>
          <h1 className="page-title">开启新冒险</h1>
          <p className="page-desc">五步配置你的单人跑团战役，开团后立即进入流式叙事主桌。</p>
        </div>
      </div>

      {/* 步骤指示器 */}
      <div className="stepper">
        {STEPS.map((label, idx) => (
          <button
            key={label}
            type="button"
            className={`step-pill${step === idx ? ' active' : idx < step ? ' done' : ''}`}
            onClick={() => setStep(idx)}
          >
            <span className="step-num">{idx < step ? '✓' : idx + 1}</span>
            <span>{label}</span>
          </button>
        ))}
      </div>

      {error && (
        <div className="alert alert-error" style={{ marginBottom: 16 }}>
          {error}
        </div>
      )}

      {loading ? (
        <div className="empty-state">
          <span className="spinner" style={{ width: 22, height: 22 }} />
          <div style={{ marginTop: 8 }}>加载规则集与模组中...</div>
        </div>
      ) : (
        <div className="card stack" style={{ gap: 18 }}>
          {/* Step 0: 规则集 */}
          {step === 0 && (
            <div className="stack">
              <div className="panel-title">选择跑团规则集</div>
              <div className="grid-3">
                {(rulesets.length > 0
                  ? rulesets
                  : [
                      { id: 'coc7', name: 'CoC 7e', gm_title: 'KP', description: '克苏鲁的呼唤第七版，d100 调查与理智检定。' },
                      { id: 'dnd5e', name: 'D&D 5e-lite', gm_title: 'DM', description: '轻量奇幻地下城冒险，d20 检定与战斗。' },
                      { id: 'cpred', name: '赛博朋克 RED（精简）', gm_title: 'GM', description: '1d10+属性+技能 vs DV、爆骰/坏骰、重伤与人性流失。' },
                      { id: 'cpred2049', name: '赛博朋克 RED（2049）', gm_title: 'GM', description: '沿用 RED 精简机制，默认世界观为《赛博朋克：潜龙腾渊》2049。' },
                      { id: 'freeform', name: '自由跑团', gm_title: '主持人', description: '轻规则叙事优先，d20 自由检定。' },
                    ]
                ).map((rs) => (
                  <div
                    key={rs.id}
                    className={`card card-interactive${ruleset === rs.id ? ' card-selected' : ''}`}
                    onClick={() => {
                      setRuleset(rs.id)
                      setSelectedModuleId('')
                      setModuleDetail(null)
                      setPcSheet(null)
                      if (!modules.some((m) => m.ruleset === rs.id)) setScenarioMode('custom')
                    }}
                  >
                    <div className="row" style={{ justifyContent: 'space-between', marginBottom: 6 }}>
                      <strong style={{ fontSize: 16 }}>{rs.name}</strong>
                      <span className="badge badge-accent">{rs.gm_title}</span>
                    </div>
                    <div style={{ fontSize: 12.5, color: 'var(--text-secondary)' }}>
                      {rs.description || '可插拔跑团规则引擎'}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Step 1: 模组或自定义剧本 */}
          {step === 1 && (
            <div className="stack">
              <div className="row">
                <button
                  type="button"
                  className={`btn btn-sm${scenarioMode === 'module' ? ' btn-primary' : ''}`}
                  onClick={() => setScenarioMode('module')}
                >
                  精选原创模组（{filteredModules.length}）
                </button>
                <button
                  type="button"
                  className={`btn btn-sm${scenarioMode === 'custom' ? ' btn-primary' : ''}`}
                  onClick={() => {
                    setScenarioMode('custom')
                    setSelectedModuleId('')
                    setModuleDetail(null)
                  }}
                >
                  自定义战役背景
                </button>
              </div>

              {scenarioMode === 'module' && (
                <div className="stack">
                  {filteredModules.length === 0 ? (
                    <div className="empty-state" style={{ padding: 28 }}>
                      该规则集下暂无预置模组，可切换至「自定义战役背景」。
                    </div>
                  ) : (
                    <div className="grid-2">
                      {filteredModules.map((mod) => (
                        <div
                          key={mod.id}
                          className={`card card-interactive${
                            selectedModuleId === mod.id ? ' card-selected' : ''
                          }`}
                          onClick={() => selectModule(mod.id)}
                        >
                          <div style={{ fontSize: 15, fontWeight: 700, marginBottom: 4 }}>
                            {mod.title}
                          </div>
                          <div style={{ fontSize: 12.5, color: 'var(--text-secondary)', marginBottom: 8 }}>
                            {mod.tagline}
                          </div>
                          <div className="row-wrap" style={{ gap: 6 }}>
                            <span className="badge">{formatRuleset(mod.ruleset)}</span>
                            {mod.persona_name && <span className="badge">预置：{mod.persona_name}</span>}
                            {mod.companion_count != null && mod.companion_count > 0 && (
                              <span className="badge badge-info">
                                {mod.companion_count} 位同伴
                              </span>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {moduleDetail && (
                    <div
                      style={{
                        padding: 14,
                        borderRadius: 'var(--radius-md)',
                        background: 'var(--bg-elevated)',
                        border: '1px solid var(--border-subtle)',
                      }}
                    >
                      <div className="panel-title">玩家可见背景（已隐藏守秘人私密信息）</div>
                      <div style={{ fontSize: 13.5, whiteSpace: 'pre-wrap', color: 'var(--text-primary)' }}>
                        {moduleDetail.scenario}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {scenarioMode === 'custom' && (
                <div className="stack">
                  {/* 程序化开局种子（Tracery 悬念起笔） */}
                  <div className="hz-seed-box stack" style={{ gap: 10 }}>
                    <div className="row-wrap" style={{ justifyContent: 'space-between', gap: 8 }}>
                      <div className="panel-title" style={{ margin: 0 }}>
                        🎲 程序化开局种子（Tracery 悬念起笔）
                      </div>
                      {seedResult && (
                        <span className="badge badge-accent mono" style={{ fontSize: 10.5 }}>
                          {seedResult.archetype_label} · #{seedResult.seed_used}
                        </span>
                      )}
                    </div>

                    <div className="row-wrap" style={{ gap: 8 }}>
                      <select
                        className="select input-sm"
                        style={{ flex: 1, minWidth: 180 }}
                        value={selectedArchetypeId}
                        onChange={(e) => setSelectedArchetypeId(e.target.value)}
                        disabled={seedBusy || seedArchetypes.length === 0}
                      >
                        {seedArchetypes.length === 0 ? (
                          <option value="">默认随机原型（{formatRuleset(ruleset)}）</option>
                        ) : (
                          seedArchetypes.map((arch) => (
                            <option key={arch.id} value={arch.id}>
                              {arch.label}
                            </option>
                          ))
                        )}
                      </select>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={seedBusy}
                        onClick={handleGenerateSeed}
                      >
                        {seedBusy ? <span className="spinner" /> : '🎲'} 生成开局种子
                      </button>
                    </div>

                    {selectedArchetypeId &&
                      (() => {
                        const currentArch = seedArchetypes.find((a) => a.id === selectedArchetypeId)
                        if (!currentArch?.description) return null
                        return (
                          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                            {currentArch.description}
                          </div>
                        )
                      })()}

                    {(seedResult || cliffhangerPrefill.trim().length > 0) && (
                      <div className="hz-seed-preview stack" style={{ gap: 8 }}>
                        <label className="checkbox-row" style={{ fontSize: 12.5 }}>
                          <input
                            type="checkbox"
                            checked={cliffhangerEnabled}
                            onChange={(e) => setCliffhangerEnabled(e.target.checked)}
                          />
                          <span>启用悬念半句起笔（锁定首轮文风与镜头）</span>
                        </label>
                        <input
                          className="input input-sm"
                          value={cliffhangerPrefill}
                          onChange={(e) => setCliffhangerPrefill(e.target.value)}
                          placeholder="首轮叙事悬念半句前缀..."
                        />
                      </div>
                    )}
                  </div>

                  <div className="field">
                    <label className="field-label">战役标题</label>
                    <input
                      className="input"
                      value={title}
                      onChange={(e) => setTitle(e.target.value)}
                      placeholder="例如：雾港钟楼谜案"
                    />
                  </div>
                  <div className="field">
                    <label className="field-label">场景与世界设定</label>
                    <textarea
                      className="textarea"
                      style={{ minHeight: 160 }}
                      value={scenario}
                      onChange={(e) => setScenario(e.target.value)}
                      placeholder="描述时代背景、开场地点、氛围基调与冒险契机..."
                    />
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Step 2: PC 建卡 */}
          {step === 2 && (
            <div className="stack">
              <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                <div className="panel-title" style={{ margin: 0 }}>
                  玩家角色（PC）· {formatRuleset(ruleset)}
                </div>
                <div className="row">
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => setShowForge((v) => !v)}
                  >
                    ⚡ 设定直出填表
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={busy}
                    onClick={handleRandomSheet}
                  >
                    {busy ? <span className="spinner" /> : '🎲'} 随机生成角色表
                  </button>
                </div>
              </div>

              {showForge && (
                <div className="card stack" style={{ background: 'var(--bg-elevated)' }}>
                  <textarea
                    className="textarea"
                    style={{ minHeight: 80 }}
                    value={forgeText}
                    onChange={(e) => setForgeText(e.target.value)}
                    placeholder="用几句话描述你的主角背景与性格，LLM 将提取人设..."
                  />
                  <div className="row" style={{ justifyContent: 'flex-end' }}>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setShowForge(false)}>
                      取消
                    </button>
                    <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={handleForgePc}>
                      {busy ? <span className="spinner" /> : null} 生成人设
                    </button>
                  </div>
                </div>
              )}

              {cards.length > 0 && (
                <div className="field">
                  <label className="field-label">📚 从统一角色库一键选用主角（可选）</label>
                  <select
                    className="select"
                    defaultValue=""
                    onChange={(e) => {
                      const picked = cards.find((c) => c.name === e.target.value)
                      if (!picked) return
                      setPcName(picked.name)
                      setPcDesc(
                        [picked.description, picked.personality ? `性格：${picked.personality}` : '']
                          .filter(Boolean)
                          .join('\n'),
                      )
                      if (picked.sheet) setPcSheet(picked.sheet)
                    }}
                  >
                    <option value="">-- 从统一角色库载入人设与数值表 --</option>
                    {cards
                      .filter((c) => !c.kind || c.kind === 'pc' || c.kind === 'any')
                      .map((c) => (
                        <option key={c.id || c.name} value={c.name}>
                          {c.name}
                          {c.sheet ? `（含 ${formatRuleset(c.sheet.ruleset)} 表）` : ''}
                        </option>
                      ))}
                  </select>
                </div>
              )}

              <div className="field">
                <label className="field-label">角色名 *</label>
                <input
                  className="input"
                  value={pcName}
                  onChange={(e) => setPcName(e.target.value)}
                  placeholder="输入主角名字"
                />
              </div>

              <div className="field">
                <label className="field-label">角色简介 / 背景</label>
                <textarea
                  className="textarea"
                  style={{ minHeight: 90 }}
                  value={pcDesc}
                  onChange={(e) => setPcDesc(e.target.value)}
                  placeholder="职业、外貌、性格、为何卷入本次事件..."
                />
              </div>

              <label className="checkbox-row" style={{ fontSize: 13 }}>
                <input
                  type="checkbox"
                  checked={savePcToLib}
                  onChange={(e) => setSavePcToLib(e.target.checked)}
                />
                <span>💾 开团时顺手将当前主角保存到统一角色库（便于跨战役复用）</span>
              </label>

              {pcSheet ? (
                <div style={{ paddingTop: 12, borderTop: '1px solid var(--border-subtle)' }} className="stack">
                  <SheetEditor sheet={pcSheet} onChange={(s) => { setPcSheet(s); setValidationResult(null) }} />
                </div>
              ) : (
                <div className="alert alert-info">
                  <span>
                    尚未生成数值表。点击右上角「🎲 随机生成角色表」即可按 {formatRuleset(ruleset)} 规则自动掷点建卡。
                  </span>
                </div>
              )}

              {isRedRuleset && (
                <div
                  className="stack"
                  style={{
                    gap: 10,
                    padding: 12,
                    borderRadius: 'var(--radius-md)',
                    background: 'var(--bg-elevated)',
                    border: '1px solid var(--border-subtle)',
                  }}
                >
                  <div className="row-wrap" style={{ justifyContent: 'space-between', gap: 8 }}>
                    <div className="panel-title" style={{ margin: 0 }}>
                      RED 职业建卡模板
                    </div>
                    {pcSheet && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={busy}
                        onClick={handleValidateSheet}
                      >
                        ✓ 校验预算
                      </button>
                    )}
                  </div>
                  <div className="row-wrap" style={{ gap: 8 }}>
                    <select
                      className="select input-sm"
                      style={{ flex: 1, minWidth: 180 }}
                      value={selectedRole}
                      onChange={(e) => setSelectedRole(e.target.value)}
                      disabled={templates.length === 0 || busy}
                    >
                      {templates.length === 0 ? (
                        <option value="">暂无可用职业模板</option>
                      ) : (
                        templates.map((tpl) => (
                          <option key={tpl.id} value={tpl.id}>
                            {tpl.cn_name ? `${tpl.cn_name}（${tpl.name}）` : tpl.name}
                            {tpl.role_ability ? ` · ${tpl.role_ability}` : ''}
                          </option>
                        ))
                      )}
                    </select>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={!selectedRole || busy}
                      onClick={handleApplyTemplate}
                    >
                      应用模板
                    </button>
                  </div>
                  {selectedRole && (() => {
                    const tpl = templates.find((t) => t.id === selectedRole)
                    if (!tpl?.description) return null
                    return (
                      <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                        {tpl.description}
                      </div>
                    )
                  })()}
                  {validationResult && (() => {
                    const passed = Boolean(validationResult.valid)
                    const issues = validationResult.issues ?? []
                    const warnings = validationResult.warnings ?? []
                    const summaryParts: string[] = []
                    if (validationResult.attr_total != null) {
                      summaryParts.push(
                        `属性 ${validationResult.attr_total}${validationResult.attr_budget != null ? `/${validationResult.attr_budget}` : ''}`,
                      )
                    }
                    if (validationResult.skill_total != null) {
                      summaryParts.push(
                        `技能 ${validationResult.skill_total}${validationResult.skill_budget_max != null ? `/${validationResult.skill_budget_max}` : ''}`,
                      )
                    }
                    return (
                      <div
                        className={`alert ${passed ? 'alert-info' : 'alert-error'}`}
                        style={{ flexDirection: 'column', alignItems: 'flex-start', gap: 6, fontSize: 12.5 }}
                      >
                        <strong>
                          {passed ? '✓ 预算校验通过' : `⚠ 预算校验未通过（${issues.length} 项问题）`}
                          {summaryParts.length > 0 ? `（${summaryParts.join(' · ')}）` : ''}
                        </strong>
                        {issues.length > 0 && (
                          <ul style={{ margin: 0, paddingLeft: 18 }}>
                            {issues.map((msg, i) => (
                              <li key={i}>{msg}</li>
                            ))}
                          </ul>
                        )}
                        {warnings.length > 0 && (
                          <div style={{ color: '#fbbf24' }}>
                            提示：
                            <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
                              {warnings.map((msg, i) => (
                                <li key={i}>{msg}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>
                    )
                  })()}
                </div>
              )}
            </div>
          )}

          {/* Step 3: AI 同伴 */}
          {step === 3 && (
            <div className="stack">
              <div className="panel-title">选择 AI 同伴（可多选，也可纯单人无同伴）</div>

              {scenarioMode === 'module' && moduleDetail?.companions?.length ? (
                <label className="checkbox-row card" style={{ padding: 12 }}>
                  <input
                    type="checkbox"
                    checked={includeModuleCompanions}
                    onChange={(e) => setIncludeModuleCompanions(e.target.checked)}
                  />
                  <span>
                    带入模组预置同伴（
                    {moduleDetail.companions.map((c) => c.name).join('、')}）
                  </span>
                </label>
              ) : null}

              {cards.length === 0 ? (
                <div className="empty-state" style={{ padding: 28 }}>
                  角色卡库暂无额外同伴卡。你可直接跳过，或前往「角色卡」页面创建/导入。
                </div>
              ) : (
                <div className="grid-2">
                  {cards.map((card) => {
                    const selected = selectedCardNames.includes(card.name)
                    return (
                      <div
                        key={card.name}
                        className={`card card-interactive${selected ? ' card-selected' : ''}`}
                        onClick={() => toggleCard(card.name)}
                      >
                        <div className="row" style={{ justifyContent: 'space-between', marginBottom: 4 }}>
                          <strong>{card.name}</strong>
                          <span className={`badge${selected ? ' badge-accent' : ''}`}>
                            {selected ? '已选' : '选择'}
                          </span>
                        </div>
                        <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                          {card.personality || card.description.slice(0, 60) || '无简介'}
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
          )}

          {/* Step 4: 选项与确认 */}
          {step === 4 && (
            <div className="stack">
              <div className="field">
                <label className="field-label">存档标题</label>
                <input
                  className="input"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder={moduleDetail?.title || `${pcName}的冒险`}
                />
              </div>

              <div className="field">
                <label className="field-label">同伴发言调度策略</label>
                <select
                  className="select"
                  value={speakerStrategy}
                  onChange={(e) => setSpeakerStrategy(e.target.value as SpeakerStrategy)}
                >
                  {(Object.keys(STRATEGY_LABELS) as SpeakerStrategy[]).map((key) => (
                    <option key={key} value={key}>
                      {STRATEGY_LABELS[key]}
                    </option>
                  ))}
                </select>
              </div>

              <div className="field">
                <label className="field-label">备团模式</label>
                <select
                  className="select"
                  value={prepMode}
                  onChange={(e) => setPrepMode(e.target.value as PrepMode)}
                >
                  <option value="structured">结构化三幕故事（经典起承转合，聚焦核心主线）</option>
                  <option value="open_world">开放世界局势沙盒（多线自由探索，不强制三幕剧情）</option>
                </select>
                <div className="field-hint">
                  {prepMode === 'open_world'
                    ? 'DM/KP 将围绕地点、势力与日程自由演化，玩家可随时切换目标与委托。'
                    : 'DM/KP 在开团前拟定精简三幕大纲，保持紧凑叙事节奏。'}
                </div>
              </div>

              {presetWikis.length > 0 && (
                <div className="field">
                  <label className="field-label">预埋基础世界观 Wiki（开放导入，开团备团时 DM/KP 自动查阅）</label>
                  <select
                    className="select"
                    value={presetWikiId}
                    onChange={(e) => setPresetWikiId(e.target.value)}
                  >
                    <option value="">不显式导入（开团时按规则集自动匹配）</option>
                    {presetWikis.map((pw) => (
                      <option key={pw.id} value={pw.id}>
                        {pw.title}（{pw.page_count} 页）
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {works.length > 0 && (
                <div className="field">
                  <label className="field-label">从写作工坊导入初始世界 Wiki（可选）</label>
                  <select
                    className="select"
                    value={importWorkId}
                    onChange={(e) => setImportWorkId(e.target.value)}
                  >
                    <option value="">不导入作品 Wiki</option>
                    {works.map((w) => (
                      <option key={w.id} value={w.id}>
                        {w.title}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div className="stack" style={{ gap: 10 }}>
                <label className="checkbox-row">
                  <input
                    type="checkbox"
                    checked={autoRoll}
                    onChange={(e) => setAutoRoll(e.target.checked)}
                  />
                  <span>自动替玩家掷骰（关闭时会在检定处暂停，由你亲手点击 🎲 掷骰）</span>
                </label>
                <label className="checkbox-row">
                  <input
                    type="checkbox"
                    checked={seedWiki}
                    onChange={(e) => setSeedWiki(e.target.checked)}
                  />
                  <span>开团时自动生成初始世界 Wiki 设定集</span>
                </label>
                <label className="checkbox-row">
                  <input
                    type="checkbox"
                    checked={pacerEnabled}
                    onChange={(e) => setPacerEnabled(e.target.checked)}
                  />
                  <span>
                    启用相变节拍器{' '}
                    <span className="badge badge-warning" style={{ fontSize: 10 }}>
                      测试特性 Beta
                    </span>
                    （按累积压力 s 温和引导三幕节奏，主桌可随时关闭）
                  </span>
                </label>
              </div>

              <div
                style={{
                  padding: 14,
                  borderRadius: 'var(--radius-md)',
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border-subtle)',
                  fontSize: 13,
                }}
                className="stack"
              >
                <div className="panel-title" style={{ margin: 0 }}>开团摘要</div>
                <div>规则集：{formatRuleset(ruleset)}</div>
                <div>备团模式：{prepMode === 'open_world' ? '开放世界局势沙盒' : '结构化三幕故事'}</div>
                <div>主角：{pcName || '主角'}{pcSheet ? '（含数值表）' : '（无数值表）'}</div>
                <div>
                  同伴：
                  {(() => {
                    const names: string[] = []
                    if (scenarioMode === 'module' && includeModuleCompanions && moduleDetail?.companions) {
                      names.push(...moduleDetail.companions.map((c) => c.name))
                    }
                    names.push(...selectedCardNames)
                    return names.length > 0 ? names.join('、') : '纯单人模式'
                  })()}
                </div>
              </div>
            </div>
          )}

          {/* 底部翻页栏 */}
          <div
            className="row"
            style={{
              justifyContent: 'space-between',
              paddingTop: 14,
              borderTop: '1px solid var(--border-subtle)',
            }}
          >
            <button
              type="button"
              className="btn"
              disabled={step === 0 || busy}
              onClick={() => setStep((s) => Math.max(0, s - 1))}
            >
              ← 上一步
            </button>

            {step < STEPS.length - 1 ? (
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => setStep((s) => Math.min(STEPS.length - 1, s + 1))}
              >
                下一步 →
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-primary btn-lg"
                disabled={busy}
                onClick={handleCreate}
              >
                {busy ? <span className="spinner" /> : '🎲'} 创建并开始跑团
              </button>
            )}
          </div>
        </div>
      )}
    </main>
  )
}
