import { useState } from 'react'
import type { CharacterSheet } from '../api/types'
import { resourceFillClass } from '../lib/labels'

interface SheetViewProps {
  sheet: CharacterSheet
}

export function SheetView({ sheet }: SheetViewProps) {
  const resources = Object.entries(sheet.resources ?? {})
  const attributes = Object.entries(sheet.attributes ?? {})
  const derived = Object.entries(sheet.derived ?? {})
  const skills = Object.entries(sheet.skills ?? {})

  return (
    <div className="stack" style={{ gap: 12 }}>
      {sheet.conditions && sheet.conditions.length > 0 && (
        <div className="row-wrap" style={{ gap: 5 }}>
          {sheet.conditions.map((c, i) => (
            <span key={i} className="badge badge-danger">
              ⚠ {c}
            </span>
          ))}
        </div>
      )}

      {resources.length > 0 && (
        <div className="stack" style={{ gap: 8 }}>
          {resources.map(([name, res]) => {
            const pct = res.max > 0 ? Math.max(0, Math.min(100, (res.current / res.max) * 100)) : 0
            return (
              <div key={name} className="resource-bar">
                <div className="resource-bar-head">
                  <span style={{ color: 'var(--text-secondary)', fontWeight: 600 }}>{name}</span>
                  <span>
                    {res.current} / {res.max}
                  </span>
                </div>
                <div className="resource-track">
                  <div
                    className={`resource-fill ${resourceFillClass(name)}`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </div>
            )
          })}
        </div>
      )}

      {derived.length > 0 && (
        <div className="row-wrap" style={{ gap: 6 }}>
          {derived.map(([k, v]) => (
            <span key={k} className="badge">
              {k} <strong style={{ color: 'var(--text-primary)' }}>{v}</strong>
            </span>
          ))}
        </div>
      )}

      {attributes.length > 0 && (
        <div>
          <div className="panel-title">属性</div>
          <div className="stat-grid">
            {attributes.map(([k, v]) => (
              <div key={k} className="stat-box">
                <div className="stat-box-label">{k}</div>
                <div className="stat-box-value">{v}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {skills.length > 0 && (
        <div>
          <div className="panel-title">技能（{skills.length}）</div>
          <div className="skill-list">
            {skills.map(([k, v]) => (
              <div key={k} className="skill-item">
                <span>{k}</span>
                <span className="skill-item-val">{v}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {sheet.inventory && sheet.inventory.length > 0 && (
        <div>
          <div className="panel-title">随身物品</div>
          <div className="row-wrap" style={{ gap: 5 }}>
            {sheet.inventory.map((item, i) => (
              <span key={i} className="badge">
                {item}
              </span>
            ))}
          </div>
        </div>
      )}

      {sheet.notes && (
        <div>
          <div className="panel-title">备注</div>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)', whiteSpace: 'pre-wrap' }}>
            {sheet.notes}
          </div>
        </div>
      )}
    </div>
  )
}

interface SheetEditorProps {
  sheet: CharacterSheet
  onChange: (next: CharacterSheet) => void
}

export function SheetEditor({ sheet, onChange }: SheetEditorProps) {
  const [newSkillKey, setNewSkillKey] = useState('')
  const [newSkillVal, setNewSkillVal] = useState(50)
  const [newAttrKey, setNewAttrKey] = useState('')
  const [newAttrVal, setNewAttrVal] = useState(50)
  const [newResKey, setNewResKey] = useState('')
  const [newResMax, setNewResMax] = useState(10)
  const [inventoryText, setInventoryText] = useState((sheet.inventory ?? []).join('、'))

  const updateResource = (name: string, field: 'current' | 'max', value: number) => {
    const prev = sheet.resources[name] ?? { current: 0, max: 0 }
    onChange({
      ...sheet,
      resources: {
        ...sheet.resources,
        [name]: { ...prev, [field]: Number.isFinite(value) ? value : 0 },
      },
    })
  }

  const removeResource = (name: string) => {
    const next = { ...sheet.resources }
    delete next[name]
    onChange({ ...sheet, resources: next })
  }

  const updateAttr = (name: string, value: number) => {
    onChange({
      ...sheet,
      attributes: {
        ...sheet.attributes,
        [name]: Number.isFinite(value) ? value : 0,
      },
    })
  }

  const updateSkill = (name: string, value: number) => {
    onChange({
      ...sheet,
      skills: {
        ...sheet.skills,
        [name]: Number.isFinite(value) ? value : 0,
      },
    })
  }

  const removeSkill = (name: string) => {
    const next = { ...sheet.skills }
    delete next[name]
    onChange({ ...sheet, skills: next })
  }

  const syncInventory = (raw: string) => {
    setInventoryText(raw)
    const items = raw
      .split(/[,，、\n]/)
      .map((s) => s.trim())
      .filter(Boolean)
    onChange({ ...sheet, inventory: items })
  }

  return (
    <div className="stack" style={{ gap: 16 }}>
      {/* 资源 */}
      <div>
        <div className="panel-title">资源（HP / MP / SAN 等）</div>
        <div className="grid-2" style={{ gap: 8 }}>
          {Object.entries(sheet.resources ?? {}).map(([name, res]) => (
            <div
              key={name}
              className="row"
              style={{
                padding: '6px 8px',
                background: 'var(--bg-elevated)',
                borderRadius: 'var(--radius-sm)',
                border: '1px solid var(--border-subtle)',
              }}
            >
              <span className="mono" style={{ fontSize: 12, minWidth: 44 }}>
                {name}
              </span>
              <input
                type="number"
                className="input input-sm mono"
                style={{ width: 64 }}
                value={res.current}
                onChange={(e) => updateResource(name, 'current', Number(e.target.value))}
                title="当前值"
              />
              <span className="mono" style={{ color: 'var(--text-muted)' }}>
                /
              </span>
              <input
                type="number"
                className="input input-sm mono"
                style={{ width: 64 }}
                value={res.max}
                onChange={(e) => updateResource(name, 'max', Number(e.target.value))}
                title="最大值"
              />
              <button
                type="button"
                className="btn btn-ghost btn-xs"
                onClick={() => removeResource(name)}
                title="移除"
              >
                ✕
              </button>
            </div>
          ))}
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          <input
            className="input input-sm"
            style={{ width: 120 }}
            placeholder="资源名如 HP"
            value={newResKey}
            onChange={(e) => setNewResKey(e.target.value)}
          />
          <input
            type="number"
            className="input input-sm mono"
            style={{ width: 80 }}
            value={newResMax}
            onChange={(e) => setNewResMax(Number(e.target.value))}
          />
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              const k = newResKey.trim()
              if (!k) return
              onChange({
                ...sheet,
                resources: { ...sheet.resources, [k]: { current: newResMax, max: newResMax } },
              })
              setNewResKey('')
            }}
          >
            + 添加资源
          </button>
        </div>
      </div>

      {/* 属性 */}
      <div>
        <div className="panel-title">属性</div>
        <div className="grid-3" style={{ gap: 8 }}>
          {Object.entries(sheet.attributes ?? {}).map(([name, val]) => (
            <div key={name} className="row" style={{ gap: 6 }}>
              <span className="mono" style={{ fontSize: 11, minWidth: 38, color: 'var(--text-secondary)' }}>
                {name}
              </span>
              <input
                type="number"
                className="input input-sm mono"
                value={val}
                onChange={(e) => updateAttr(name, Number(e.target.value))}
              />
            </div>
          ))}
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          <input
            className="input input-sm"
            style={{ width: 120 }}
            placeholder="新属性名"
            value={newAttrKey}
            onChange={(e) => setNewAttrKey(e.target.value)}
          />
          <input
            type="number"
            className="input input-sm mono"
            style={{ width: 80 }}
            value={newAttrVal}
            onChange={(e) => setNewAttrVal(Number(e.target.value))}
          />
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              const k = newAttrKey.trim()
              if (!k) return
              updateAttr(k, newAttrVal)
              setNewAttrKey('')
            }}
          >
            + 添加属性
          </button>
        </div>
      </div>

      {/* 技能 */}
      <div>
        <div className="panel-title">技能</div>
        <div className="grid-2" style={{ gap: 6 }}>
          {Object.entries(sheet.skills ?? {}).map(([name, val]) => (
            <div key={name} className="row" style={{ gap: 6 }}>
              <span style={{ fontSize: 12, flex: 1, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {name}
              </span>
              <input
                type="number"
                className="input input-sm mono"
                style={{ width: 64 }}
                value={val}
                onChange={(e) => updateSkill(name, Number(e.target.value))}
              />
              <button
                type="button"
                className="btn btn-ghost btn-xs"
                onClick={() => removeSkill(name)}
                title="删除技能"
              >
                ✕
              </button>
            </div>
          ))}
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          <input
            className="input input-sm"
            style={{ width: 140 }}
            placeholder="新技能名"
            value={newSkillKey}
            onChange={(e) => setNewSkillKey(e.target.value)}
          />
          <input
            type="number"
            className="input input-sm mono"
            style={{ width: 76 }}
            value={newSkillVal}
            onChange={(e) => setNewSkillVal(Number(e.target.value))}
          />
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              const k = newSkillKey.trim()
              if (!k) return
              updateSkill(k, newSkillVal)
              setNewSkillKey('')
            }}
          >
            + 添加技能
          </button>
        </div>
      </div>

      {/* 物品与备注 */}
      <div className="field">
        <label className="field-label">随身物品（逗号或顿号分隔）</label>
        <input
          className="input input-sm"
          value={inventoryText}
          onChange={(e) => syncInventory(e.target.value)}
          placeholder="如：手电筒、旧怀表、笔记本"
        />
      </div>

      <div className="field">
        <label className="field-label">角色表备注</label>
        <textarea
          className="textarea"
          style={{ minHeight: 60 }}
          value={sheet.notes ?? ''}
          onChange={(e) => onChange({ ...sheet, notes: e.target.value })}
          placeholder="特长、背景秘密、装备说明等"
        />
      </div>
    </div>
  )
}
