import { useState } from 'react'
import type { FormEvent } from 'react'
import { terminalOperation, createSessionAsset, deleteSessionAsset, updateSessionAsset } from '../api/client'
import type { AssetCategory, PublicSessionState, TrackedAsset } from '../api/types'

const categories: Record<AssetCategory, string> = {
  weapon: '武器', armor: '护甲', tool: '工具', cyberware: '义体',
  vehicle: '载具', item: '物品', document: '文件',
}

export function locationText(a: TrackedAsset, assets: TrackedAsset[]) {
  const seen = new Set([a.asset_id])
  const path: string[] = []
  let loc = a.location
  while (/^@AST-/i.test(loc)) {
    const id = loc.slice(1).toUpperCase()
    const parent = assets.find(p => p.asset_id.toUpperCase() === id)
    if (!parent || seen.has(id)) return '容器关系异常 · ' + loc
    seen.add(id)
    path.push(parent.name + ' (' + id + ')')
    loc = parent.location
    if (loc === '随身' && (parent.holder || parent.owner)) loc = (parent.holder || parent.owner) + '随身'
  }
  return [loc, ...path.reverse()].join(' › ')
}

interface Props {
  state: PublicSessionState
  disabled: boolean
  refresh: () => Promise<void>
}

export function AssetManager({ state, disabled, refresh }: Props) {
  const [target, setTarget] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const assets = state.assets ?? []
  const current = assets.find(a => a.asset_id === target)
  const players = [state.persona, ...state.characters]
  const locked = disabled || busy

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (locked || !target || (!current && target !== 'new')) return
    const form = new FormData(event.currentTarget)
    const get = (k: string) => String(form.get(k) ?? '').trim()
    const body = {
      name: get('name'), category: get('category') as AssetCategory, owner: get('owner'), holder: get('holder'),
      status: get('status'), location: get('container') || get('place'),
      equipped: form.has('equipped'), reason: get('reason'),
    }
    setBusy(true)
    setError('')
    try {
      if (current) await updateSessionAsset(state.session_id, current.asset_id, body)
      else await createSessionAsset(state.session_id, body)
      setTarget('')
      await refresh()
    } catch (e) {
      setError(e instanceof Error ? e.message : '保存失败')
    } finally { setBusy(false) }
  }

  async function remove(a: TrackedAsset) {
    if (locked || !window.confirm('删除 ' + a.asset_id + '「' + a.name + '」及其记录？物品遗失时可改状态。')) return
    setBusy(true)
    setError('')
    try {
      await deleteSessionAsset(state.session_id, a.asset_id)
      setTarget('')
      await refresh()
    } catch (e) {
      setError(e instanceof Error ? e.message : '删除失败')
    } finally { setBusy(false) }
  }

  const product = state.catalog?.[current?.template_id ?? '']
  async function operate(op: string) {
    if (locked || !current) return
    const count = op === 'consume' ? Number(window.prompt('消耗数量', '1')) : 1
    if (!count) return
    setBusy(true)
    setError('')
    try {
      await terminalOperation(state.session_id, op, current.asset_id, count)
      await refresh()
    } catch(e) { setError(e instanceof Error ? e.message : '操作失败') }
    finally { setBusy(false) }
  }
  const inside = /^@AST-/i.test(current?.location ?? '')
  return <div className="stack" style={{ gap: 8 }}>
    <select className="select" aria-label="管理资产" disabled={locked} value={target}
      onChange={e => { setTarget(e.target.value); setError('') }}>
      <option value="">管理资产…</option>
      <option value="new">＋ 新增资产</option>
      {assets.map(a => <option key={a.asset_id} value={a.asset_id}>{a.asset_id} · {a.name} · {a.holder || a.owner || '无归属'}{a.equipped ? ' · 已启用' : ''}</option>)}
    </select>
    {product && current && <div className="stack" style={{fontSize:12,gap:6}}>
      <strong>{product.name} · {product.kind || product.implant || current.category}</strong>
      <span>{locationText(current, assets)} · {current.status} {product.price ? ' · ' + product.price + ' eb' : ''}</span>
      {product.damage && <span>{product.skill} · {product.damage} · ROF {product.rof} · 容量 {product.capacity} · 品质 +{product.quality}</span>}
      {!!(product.head || product.body) && <span>头部 SP {product.head} · 躯干 SP {product.body}</span>}
      {product.stack && !product.ammo_type && <button disabled={locked || !current.quantity} className="btn btn-sm" onClick={()=>operate('consume')}>消耗 · 余 {current.quantity}</button>}
      {product.power && <button disabled={locked} className="btn btn-sm" onClick={()=>operate('power')}>{current.powered?'关闭助力':'恢复助力'}</button>}
      {product.smart && <button disabled={locked || !current.equipped} className="btn btn-sm" onClick={()=>operate('connect')}>{current.connected?'断开智能连接':'接入智能武器（需启用）'}</button>}
      {product.implant && <span>已植入 · 不可通过普通物品栏转移</span>}
    </div>}
    {!product?.implant && target && (current || target === 'new') && <form className="stack" key={target} onSubmit={submit}>
      <fieldset className="stack" disabled={locked} style={{ border: 0, padding: 0, minWidth: 0, gap: 7 }}>
        <label>名称<input className="input" required name="name" defaultValue={current?.name} /></label>
        <label>类别<select className="select" name="category" defaultValue={current?.category ?? 'item'}>
          {Object.entries(categories).map(([k,v]) => <option key={k} value={k}>{v}</option>)}
        </select></label>
        <label>归属<input className="input" list="asset-actors" name="owner" defaultValue={current ? current.owner : state.persona.name} /></label>
        <label>领用人（归还时清空）<input className="input" list="asset-actors" name="holder" defaultValue={current?.holder} /></label>
        <datalist id="asset-actors">{players.map((actor,i) => <option key={i} value={actor.name} />)}</datalist>
        <label>存放于<select className="select" name="container" defaultValue={inside ? current?.location.toUpperCase() : ''}>
          <option value="">随身或独立地点</option>
          {assets.filter(a => a.asset_id !== target).map(a =>
            <option key={a.asset_id} value={'@' + a.asset_id}>{a.name} · {a.asset_id}</option>)}
        </select></label>
        <label>独立地点（选容器时忽略）<input className="input" name="place" defaultValue={inside ? '随身' : current?.location ?? '随身'} /></label>
        <label>状态<input className="input" name="status" required defaultValue={current?.status ?? '完好'} /></label>
        <label className="checkbox-row"><input type="checkbox" name="equipped" defaultChecked={current?.equipped} />已装备或启用</label>
        <div className="field-hint">转交或装箱后自动停用。取出后可重新启用。</div>
        <label>变更依据<input className="input" name="reason" required pattern=".*\S.*" placeholder="例如，凯特签收了设备" /></label>
        <div className="row-wrap">
          <button type="submit" className="btn btn-primary btn-sm">保存</button>
          {current && <button type="button" className="btn btn-sm" onClick={() => remove(current)}>删除记录</button>}
          <button type="button" className="btn btn-sm" onClick={() => setTarget('')}>取消</button>
        </div>
      </fieldset>
    </form>}
    {error && <div role="alert" className="field-hint">{error}</div>}
  </div>
}
