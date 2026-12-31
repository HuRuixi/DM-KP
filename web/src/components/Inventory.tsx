import { useState, useRef, useEffect, type DragEvent } from 'react'
import type { KitItem as Item } from '../api/types'
import type { ManagerProps } from './Loadout'
import { icons } from './kitIcons'
const armor = new URL('./PoweredArmor.svg', import.meta.url).href
const slots: Record<string, string> = {
  w1: '武器 01',
  w2: '武器 02',
  w3: '武器 03',
  head: '头部',
  body: '身体',
  power: '外骨骼',
  terminal: '终端',
  radio: '通讯',
  device: '设备',
  quick: '快捷物品',
}
function svg(k: string, item = false) {
  return (
    <svg viewBox={item ? '0 0 64 32' : '0 0 24 24'}>
      <path d={icons[k]} />
    </svg>
  )
}
function Amount({ a, go }: { a: Item; go: (n: number) => void }) {
  const [s, S] = useState(String(a.quantity))
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        go(+s)
      }}
    >
      <input
        required
        type="number"
        min={1}
        max={a.quantity}
        value={s}
        onFocus={(e) => e.target.select()}
        aria-label="转移数量"
        onChange={(e) =>
          S(e.target.value ? String(Math.min(a.quantity, Math.max(1, Math.floor(+e.target.value)))) : '')
        }
      />
      <button type="button" onClick={() => S(String(Math.floor(a.quantity / 2)))}>
        一半
      </button>
      <button type="button" onClick={() => S(String(a.quantity))}>
        全部
      </button>
      <button className="primary">确认转移</button>
    </form>
  )
}
export function Inventory({ v, send, modal, close }: ManagerProps) {
  const [pc, P] = useState('pc'),
    [focus, F] = useState(0),
    [panels, B] = useState<string[]>([]),
    [query, Q] = useState<Record<string, string>>({}),
    [filter, C] = useState<Record<string, string>>({})
  const timer = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(timer.current), [])
  const drag = useRef<{ item?: Item; key?: string }>({})
  const person = v.actors.find((x) => x.ref === pc) || v.actors[0]
  const objs = [
    ...v.actors.map((x) => ({
      key: x.ref,
      name: x.name,
      here: true,
      kind: '队员',
      loc: '随身背包',
      icon: 'person',
    })),
    ...Object.entries(v.boxes)
      .map(([key, b]) => ({
        key,
        name: b.name,
        here: b.here,
        kind: b.vehicle ? '载具' : '建筑',
        loc: b.location,
        icon: b.vehicle ? 'truck' : b.site && Object.keys(v.places[b.site].levels).length ? 'hq' : 'home',
      }))
      .sort((a, b) => Number(b.here) - Number(a.here)),
  ]
  const obj = (k: string) => objs.find((x) => x.key === k)
  const active = panels.length
    ? panels
    : [
        ...new Set(
          ['载具', '建筑']
            .map((t) => objs.find((o) => o.kind === t && o.here)?.key)
            .concat(objs.filter((o) => o.key !== pc).map((o) => o.key))
            .filter((k): k is string => !!k),
        ),
      ].slice(0, 2)
  const prod = (x: Item) => v.catalog[x.template_id || '']
  const loc = (x: Item) => (x.location === '随身' ? x.holder_ref || x.owner_ref || '' : x.location)
  const at = (s: string) =>
    v.assets.find(
      (a) => loc(a) === pc && a.slot && (s.startsWith('w') ? s === a.slot : a.sockets.includes(s)),
    )
  const mobile = (x: Item) =>
    !x.installed_at && x.category !== 'vehicle' && x.category !== 'cyberware' && !prod(x)?.storage
  const cat = (x: Item) =>
    prod(x)?.ammo_type
      ? '弹药'
      : x.category === 'weapon'
        ? '武器'
        : x.category === 'armor'
          ? '防护'
          : x.category === 'tool'
            ? '工具'
            : prod(x)?.stack
              ? '补给'
              : '随身'
  const items = (k: string) => v.assets.filter((x) => loc(x) === k && mobile(x) && !x.slot)
  function open(k: string, j: number) {
    if (pc === k) return
    let next = active.slice()
    if (next[1 - j] === k) next[1 - j] = next[j]
    next[j] = k
    B(next)
    F(j)
  }
  function transfer(a: Item, to: string, whole = false) {
    if (!obj(to)?.here || !obj(loc(a))?.here)
      return modal(<p>目标不可达，请先抵达相应地点并检查车辆状态。</p>)
    if (to === loc(a)) {
      if (a.slot) send('remove', a.asset_id, '', pc)
      return
    }
    let go = (n: number) => send('transfer', a.asset_id, to, pc, n)
    if (!whole && a.quantity > 1 && prod(a)?.stack)
      modal(
        <>
          <h3>转移数量</h3>
          <p>
            {a.name} · 共 {a.quantity} 件
          </p>
          <p>
            {obj(loc(a))?.name} → {obj(to)?.name}
          </p>
          <Amount a={a} go={go} />
        </>,
      )
    else go(a.quantity)
  }
  async function fit(a: Item, key: string) {
    if (!a.sockets.includes(key) || !obj(loc(a))?.here || !a.usable) return
    const replaced = Array.from(new Set((key.startsWith('w') ? [key] : a.sockets).map(at))).filter(
      (x): x is Item => !!x && x !== a,
    )
    const go = () => send('equip', a.asset_id, key, pc)
    if (!replaced.length || (a.slot && key.startsWith('w'))) {
      await go()
      return
    }
    const view = await send('equip', a.asset_id, key, pc, 1, '', true)
    const next = view?.actors.find((x) => x.ref === pc)
    if (!next) return
    modal(
      <>
        <h3>确认换装</h3>
        <p>
          {person.name} · {a.name}
        </p>
        {replaced.map((x) => (
          <p key={x.asset_id}>卸下 {x.name}</p>
        ))}
        {Object.entries(next.stats).map(
          ([k, n]) =>
            person.stats[k] !== n && (
              <p key={k}>
                {k}　{person.stats[k]} → {n}
              </p>
            ),
        )}
        {Object.entries(next.skills).map(
          ([k, x]) =>
            person.skills[k]?.value !== x.value && (
              <p key={k}>
                {k}　{person.skills[k]?.value} → {x.value}
              </p>
            ),
        )}
        <button onClick={close}>取消</button>
        <button className="primary" onClick={go}>
          确认替换
        </button>
      </>,
    )
  }
  function details(a: Item) {
    let p = prod(a),
      near = obj(loc(a))?.here,
      own = loc(a) === pc
    modal(
      <>
        <h3>{a.name}</h3>
        <p>
          {a.owner} · {obj(loc(a))?.name} · {a.status}　× {a.quantity}
        </p>
        {p && (
          <p>
            {p.kind} {p.skill} {p.damage && ' · ' + p.damage} {p.rof > 0 && ' · ROF ' + p.rof}{' '}
            {p.capacity > 0 && ' · ' + a.loaded + '/' + p.capacity}{' '}
            {p.head > 0 && '头部 SP ' + Math.max(0, p.head - a.head_loss)}{' '}
            {p.body > 0 && ' 身体 SP ' + Math.max(0, p.body - a.body_loss)}{' '}
            {p.ammo && ' · ' + v.catalog[p.ammo]?.name}
          </p>
        )}
        {!near ? (
          <p>远程只读 · {obj(loc(a))?.loc}</p>
        ) : (
          <>
            {a.sockets.length > 0 && (
              <div>
                <small>装备给 {person.name}</small>
                <div>
                  {(p?.power ? ['power'] : a.sockets).map((s) => (
                    <button key={s} disabled={!a.usable || a.slot === s} onClick={() => fit(a, s)}>
                      {p?.power ? '穿戴整套' : slots[s]}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {own && a.slot && (
              <>
                <button onClick={() => send('remove', a.asset_id, '', pc)}>卸下</button>
                {a.category === 'weapon' && (
                  <button onClick={() => send(a.equipped ? 'stow' : 'hold', a.asset_id, '', pc)}>
                    {a.equipped ? '收起' : '手持'}
                  </button>
                )}
                {p?.ammo && <button onClick={() => send('reload', a.asset_id, '', pc)}>装填</button>}
                {p?.smart && a.equipped && (
                  <button onClick={() => send('connect', a.asset_id, '', pc)}>
                    {a.connected ? '断开连接' : '智能连接'}
                  </button>
                )}
                {p?.power && (
                  <button onClick={() => send('power', a.asset_id, '', pc)}>
                    {a.powered ? '关闭助力' : '启动助力'}
                  </button>
                )}
              </>
            )}
            {own && p?.stack && !p.ammo_type && (
              <button onClick={() => send('consume', a.asset_id, '', pc)}>消耗一件</button>
            )}
            <p>转移到</p>
            {objs
              .filter((o) => o.here && o.key !== loc(a))
              .map((o) => (
                <button key={o.key} onClick={() => transfer(a, o.key)}>
                  {o.name}
                </button>
              ))}
          </>
        )}
      </>,
    )
  }
  function drop(k: string, s = '', j = -1) {
    const valid = () =>
      drag.current.key !== undefined
        ? j >= 0
        : !!(drag.current.item && obj(k)?.here && (!s || drag.current.item.sockets.includes(s)))
    return {
      onDragOver: (e: DragEvent) => {
        e.stopPropagation()
        if (valid()) {
          e.preventDefault()
          e.currentTarget.classList.add('hi')
        }
      },
      onDragLeave: (e: DragEvent) => e.currentTarget.classList.remove('hi'),
      onDrop: (e: DragEvent) => {
        e.preventDefault()
        e.stopPropagation()
        e.currentTarget.classList.remove('hi')
        if (!valid()) return
        const { key, item } = drag.current
        if (key !== undefined) open(key, j)
        else if (item) s ? fit(item, s) : transfer(item, k, e.shiftKey)
        drag.current = {}
      },
    }
  }
  function row(x?: Item, s = '') {
    if (!x)
      return (
        <div key={s} className="row mut" {...drop(pc, s)}>
          ＋　{slots[s]}
        </div>
      )
    let p = prod(x),
      c = cat(x),
      ic =
        c === '武器'
          ? p?.capacity
            ? p.capacity > 16
              ? 'rifle'
              : 'gun'
            : 'knife'
          : c === '弹药'
            ? 'ammo'
            : c === '防护'
              ? p?.head
                ? 'helm'
                : 'vest'
              : c === '补给'
                ? 'med'
                : x.name.includes('手机')
                  ? 'phone'
                  : x.name.includes('无人机')
                    ? 'drone'
                    : c === '工具'
                      ? 'tool'
                      : 'card'
    return (
      <div
        tabIndex={0}
        key={s || x.asset_id}
        className="row"
        title={[x.name, p?.kind, p?.damage, x.status].filter(Boolean).join(' · ')}
        draggable={!!obj(loc(x))?.here}
        onDragStart={(e) => {
          drag.current = { item: x }
          e.dataTransfer.setData('text/plain', x.asset_id)
        }}
        {...(s ? drop(pc, s) : {})}
        onClick={() => {
          window.clearTimeout(timer.current)
          timer.current = window.setTimeout(() => details(x), 220)
        }}
        onDoubleClick={() => {
          window.clearTimeout(timer.current)
          if (x.slot) send('remove', x.asset_id, '', pc)
          else if (x.sockets.length && !p?.stack) fit(x, x.sockets.find((k) => !at(k)) || x.sockets[0])
          else if (loc(x) !== pc) transfer(x, pc)
          else details(x)
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter') details(x)
        }}
        onContextMenu={(e) => {
          e.preventDefault()
          details(x)
        }}
      >
        <div className={'art ' + c}>{p?.power ? <img draggable={false} src={armor} /> : svg(ic, true)}</div>
        <div>
          {s && (
            <small>
              {slots[s]} {x.equipped && c === '武器' && <em> · 手持</em>}
              {x.connected ? ' · 已连接' : ''}
            </small>
          )}
          <b>{x.name}</b>
          {!s && (
            <small>
              {p?.kind || c}　{x.status}
            </small>
          )}
        </div>
        <span className="space" />
        <strong>
          {p?.capacity
            ? x.loaded + ' / ' + p.capacity
            : p?.power && s === 'power'
              ? x.powered
                ? '助力开启'
                : '已关闭'
              : p?.body && s !== 'head'
                ? 'SP ' + Math.max(0, p.body - x.body_loss)
                : p?.head
                  ? 'SP ' + Math.max(0, p.head - x.head_loss)
                  : p?.stack || x.quantity > 1
                    ? '× ' + x.quantity
                    : ''}
        </strong>
      </div>
    )
  }
  function panel(k: string, j: number) {
    const o = obj(k)
    if (!o)
      return (
        <section key={j} {...drop('', '', j)}>
          拖入对象
        </section>
      )
    let list = items(k).filter(
      (x) =>
        x.name.toLowerCase().includes((query[k] || '').toLowerCase()) &&
        (!filter[k] || filter[k] === '全部' || cat(x) === filter[k]),
    )
    const car = o.kind === '载具' ? v.assets.find((x) => '@' + x.asset_id === k) : undefined,
      model = car && prod(car)
    return (
      <section key={j} className={j === focus ? 'focus' : ''} onPointerDown={() => F(j)} {...drop(k, '', j)}>
        <div className="bar">
          <span className="symbol">{svg(o.icon)}</span>
          <div>
            <b>{o.name}</b>
            <small>{o.loc}</small>
          </div>
          <span className="space" />
          {o.here ? <span className="badge">可存取</span> : <small>只读</small>}
          <span className="label">{'AB'[j]}</span>
        </div>
        <div className="tools">
          <input
            type="search"
            placeholder="搜索物品"
            value={query[k] || ''}
            onChange={(e) => Q({ ...query, [k]: e.target.value })}
          />
          <select value={filter[k] || '全部'} onChange={(e) => C({ ...filter, [k]: e.target.value })}>
            {['全部', '武器', '防护', '弹药', '工具', '补给', '随身'].map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
        </div>
        <div className="scroll" key={k}>
          {list.map((x) => row(x))}
          {!list.length && <p style={{ textAlign: 'center' }}>暂无匹配物品</p>}
        </div>
        <div className="end">
          {list.length} 项 · {o.here ? o.kind + '库存' : '当前无法存取 · ' + o.loc}{' '}
          {car && (
            <button
              onClick={() =>
                modal(
                  <>
                    <h3>{o.name}</h3>
                    <p>
                      {car.owner} · {car.status} · {o.loc}
                    </p>
                    <p>
                      SDP {model?.sdp ?? '未登记'}　MOVE {model?.combat_move ?? '未登记'}　座位{' '}
                      {model?.seats || '未登记'}　速度 {model?.speed_kph ?? '未登记'}
                    </p>
                  </>,
                )
              }
            >
              车辆详情
            </button>
          )}
        </div>
      </section>
    )
  }
  return (
    <main
      onDragEnd={(e) => {
        drag.current = {}
        e.currentTarget.querySelectorAll('.hi').forEach((x) => x.classList.remove('hi'))
      }}
    >
      <section {...drop(pc)}>
        <div className="bar">
          <b>人物整备</b>
          <span className="space" />
          <div className="tabs" style={{ overflowX: 'auto' }}>
            {v.actors.map((a) => (
              <button
                key={a.ref}
                style={{ whiteSpace: 'nowrap' }}
                className={a.ref === pc ? 'on' : ''}
                onClick={() => {
                  B(active.map((k) => (k === a.ref ? pc : k)))
                  P(a.ref)
                }}
              >
                {a.name}
              </button>
            ))}
          </div>
        </div>
        <div className="scroll" key={pc}>
          <div className="gear">
            {Object.keys(slots)
              .slice(0, 6)
              .map((s) => row(at(s), s))}
          </div>
          <div className="sub">
            随身背包<small>{items(pc).length} 项</small>
          </div>
          {items(pc).map((x) => row(x))}
          <details
            open={Object.keys(slots)
              .slice(6)
              .some((k) => at(k))}
          >
            <summary className="sub">通讯与设备</summary>
            {Object.keys(slots)
              .slice(6)
              .map((s) => row(at(s), s))}
          </details>
        </div>
        <div className="stats">
          {Object.entries(person.stats)
            .filter(([k]) => !['REF', 'DEX'].includes(k))
            .map(([k, n]) => (
              <span key={k}>
                <small>{k}</small>
                {n}
              </span>
            ))}
          <button
            onClick={() =>
              modal(
                <>
                  <h3>{person.name} · 技能</h3>
                  <p>
                    {Object.entries(person.stats)
                      .map(([k, n]) => k + ' ' + n)
                      .join('　')}
                  </p>
                  {Object.entries(person.skills).map(([k, x]) => (
                    <p key={k}>
                      <b>
                        {k}　{x.value}
                      </b>
                      <br />
                      <small>{x.detail}</small>
                    </p>
                  ))}
                </>,
              )
            }
          >
            能力
          </button>
        </div>
      </section>
      {panel(active[0], 0)}
      {panel(active[1], 1)}
      <aside>
        <b>对象</b>
        {['队员', '载具', '建筑'].map((t) => (
          <div key={t} style={{ display: 'contents' }}>
            <small>{t}</small>
            {objs
              .filter((x) => x.kind === t)
              .map((o) => (
                <button
                  key={o.key}
                  title={o.loc}
                  className={active.includes(o.key) ? 'on' : o.here ? '' : 'dim'}
                  draggable
                  onDragStart={(e) => {
                    drag.current = { key: o.key }
                    e.dataTransfer.setData('text/plain', o.key)
                  }}
                  {...drop(o.key)}
                  onClick={() => open(o.key, focus)}
                >
                  {svg(o.icon)}
                  {o.name}
                  <sup>
                    {o.key === pc
                      ? '●'
                      : active.includes(o.key)
                        ? 'AB'[active.indexOf(o.key)]
                        : !o.here
                          ? '远'
                          : ''}
                  </sup>
                </button>
              ))}
          </div>
        ))}
      </aside>
    </main>
  )
}
