import { useEffect, useState } from 'react'
import {
  getExperimentalFeatures,
  getHealth,
  getLLMSettings,
  updateExperimentalFeatures,
  updateLLMSettings,
} from '../api/client'
import type { ExperimentalFeatures, HealthResponse, LLMSettings } from '../api/types'

export default function SettingsPage() {
  const [settings, setSettings] = useState<LLMSettings | null>(null)
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [features, setFeatures] = useState<ExperimentalFeatures>({ phase_pacer_enabled: true })
  const [modelId, setModelId] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      const [cfg, h, feat] = await Promise.all([
        getLLMSettings(),
        getHealth(),
        getExperimentalFeatures().catch(() => ({ phase_pacer_enabled: true })),
      ])
      setSettings(cfg)
      setHealth(h)
      setFeatures(feat)
      setModelId(cfg.model_id ?? '')
      setBaseUrl(cfg.base_url ?? '')
      setApiKey('')
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载配置失败')
    } finally {
      setLoading(false)
    }
  }

  const handleTogglePhasePacer = async (enabled: boolean) => {
    setError(null)
    setNotice(null)
    try {
      const next = await updateExperimentalFeatures({ phase_pacer_enabled: enabled })
      setFeatures(next)
      setNotice(
        enabled
          ? '已全局开启测试特性「相变节拍器」（各会话/作品仍可单独关闭）。'
          : '已全局关闭测试特性「相变节拍器」，全平台跑团与写作工坊立即静默回退原版行为。',
      )
    } catch (err) {
      setError(err instanceof Error ? err.message : '更新实验性特性开关失败')
    }
  }

  useEffect(() => {
    load()
  }, [])

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    setError(null)
    setNotice(null)
    try {
      const payload: { model_id?: string; base_url?: string; api_key?: string } = {
        model_id: modelId.trim(),
        base_url: baseUrl.trim(),
      }
      if (apiKey.trim()) {
        payload.api_key = apiKey.trim()
      }
      const next = await updateLLMSettings(payload)
      setSettings(next)
      setApiKey('')
      const h = await getHealth()
      setHealth(h)
      setNotice('配置已更新（API Key 仅在服务器内存中临时覆盖，绝不写入磁盘）。')
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存配置失败')
    } finally {
      setSaving(false)
    }
  }

  return (
    <main className="page-container page-container--narrow">
      <div className="page-header">
        <div>
          <div className="page-eyebrow">SETTINGS // SYSTEM CONFIG</div>
          <h1 className="page-title">系统设置</h1>
          <p className="page-desc">查看后端与模型健康状态，或在当前进程内存中临时覆盖 LLM 连接参数。</p>
        </div>
      </div>

      {error && (
        <div className="alert alert-error" style={{ marginBottom: 16 }}>
          {error}
        </div>
      )}
      {notice && (
        <div className="alert alert-success" style={{ marginBottom: 16 }}>
          {notice}
        </div>
      )}

      {/* 健康状态卡 */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="panel-title">
          <span>健康状态</span>
          <button type="button" className="btn btn-xs" onClick={load} disabled={loading}>
            ↻ 刷新
          </button>
        </div>
        <div className="grid-3">
          <div className="stat-box" style={{ textAlign: 'left', padding: '10px 12px' }}>
            <div className="stat-box-label">后端服务</div>
            <div className="row" style={{ marginTop: 4 }}>
              <span className={`health-dot ${health?.ok ? 'ok' : 'err'}`} />
              <strong className="mono">{health?.ok ? 'ONLINE' : 'OFFLINE'}</strong>
            </div>
          </div>
          <div className="stat-box" style={{ textAlign: 'left', padding: '10px 12px' }}>
            <div className="stat-box-label">LLM 模式</div>
            <div className="row" style={{ marginTop: 4 }}>
              <span
                className={`health-dot ${
                  health?.fake ? 'fake' : health?.llm_configured ? 'ok' : 'err'
                }`}
              />
              <strong className="mono">
                {health?.fake
                  ? 'FAKE_LLM 模拟'
                  : health?.llm_configured
                    ? '已配置'
                    : '未配置'}
              </strong>
            </div>
          </div>
          <div className="stat-box" style={{ textAlign: 'left', padding: '10px 12px' }}>
            <div className="stat-box-label">当前模型</div>
            <div className="mono" style={{ marginTop: 4, fontSize: 13, fontWeight: 700, wordBreak: 'break-all' }}>
              {health?.model || settings?.model_id || '—'}
            </div>
          </div>
        </div>
      </div>

      {/* LLM 参数表单 */}
      <form className="card stack" style={{ gap: 16 }} onSubmit={handleSave}>
        <div className="panel-title">
          <span>LLM 接口配置（OpenAI 兼容）</span>
          {settings?.has_key ? (
            <span className="badge badge-success">Key 已设置：{settings.key_masked}</span>
          ) : (
            <span className="badge badge-warning">未检测到 Key</span>
          )}
        </div>

        {settings?.fake && (
          <div className="alert alert-warning">
            当前后端启动于模拟引擎模式（DMKP_FAKE_LLM=1），用于离线演示与测试。若需接入真实模型，请取消该环境变量后重启后端。
          </div>
        )}

        <div className="field">
          <label className="field-label">Model ID</label>
          <input
            className="input mono"
            value={modelId}
            onChange={(e) => setModelId(e.target.value)}
            placeholder="例如：deepseek-chat"
          />
        </div>

        <div className="field">
          <label className="field-label">Base URL</label>
          <input
            className="input mono"
            value={baseUrl}
            onChange={(e) => setBaseUrl(e.target.value)}
            placeholder="例如：https://api.deepseek.com"
          />
        </div>

        <div className="field">
          <label className="field-label">
            <span>API Key（可选覆盖，留空则保留当前值）</span>
            <span className="field-hint">永不回显明文，仅存于内存</span>
          </label>
          <input
            type="password"
            className="input mono"
            autoComplete="new-password"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            placeholder="输入新的 API Key 以覆盖当前运行态密钥"
          />
        </div>

        <div className="row" style={{ justifyContent: 'flex-end', paddingTop: 6 }}>
          <button type="submit" className="btn btn-primary" disabled={saving || loading}>
            {saving ? <span className="spinner" /> : null} 保存并应用
          </button>
        </div>
      </form>

      {/* 实验性测试特性开关 */}
      <div className="card stack" style={{ gap: 12, marginTop: 18 }}>
        <div className="panel-title">
          <span>实验性测试特性 // EXPERIMENTAL FEATURES</span>
          <span className="badge badge-warning">测试特性 Beta</span>
        </div>
        <div className="field-hint">
          此处为全局运行态总开关（也支持启动环境变量 DMKP_PHASE_PACER=0）。关闭后立即生效，无需重启服务。
        </div>
        <label
          className="checkbox-row"
          style={{
            padding: '10px 12px',
            borderRadius: 'var(--radius-md)',
            background: 'var(--bg-elevated)',
            border: '1px solid var(--border-subtle)',
            alignItems: 'flex-start',
          }}
        >
          <input
            type="checkbox"
            checked={features.phase_pacer_enabled}
            disabled={loading}
            onChange={(e) => handleTogglePhasePacer(e.target.checked)}
            style={{ marginTop: 3 }}
          />
          <div className="stack" style={{ gap: 2 }}>
            <div className="row" style={{ gap: 8 }}>
              <strong>叙事压力 s 相变节拍器（Phase-Transition Pacer）</strong>
              <span className="badge badge-warning" style={{ fontSize: 10 }}>
                Beta
              </span>
            </div>
            <div style={{ fontSize: 12.5, color: 'var(--text-secondary)' }}>
              依据双分岔临界点（s1=0.34 / s2=0.58）由公开状态与当前文本确定性计算阶段压力，向 DM 与写作工坊提供软性三幕节奏提示（零额外 LLM 输出负担，玩家修正与休整始终优先）。
            </div>
          </div>
        </label>
      </div>
    </main>
  )
}
