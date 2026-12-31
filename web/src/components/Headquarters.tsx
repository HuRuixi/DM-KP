import { useState } from 'react'
import type { ManagerProps } from './Loadout'
import { siteIcon, artByKey } from './HQArt'
export function Headquarters({ v, send, modal, close }: ManagerProps) {
  const sites = Object.entries(v.places),
    fac = Object.entries(v.facilities)
  const [id, S] = useState(() => sites.find(([, p]) => p.location === v.here)?.[0] ?? sites[0]?.[0])
  const [key, K] = useState(fac[0]?.[0]),
    [tab, T] = useState(0),
    [filter, F] = useState(0)
  const p = v.places[id],
    f = v.facilities[key]
  if (!p || !f) return <p>暂无已控制的场地。完成接管任务后再查看。</p>
  const levels = p.levels,
    lv = levels[key] || 0,
    act = lv ? '升级' : '建设',
    base = Object.keys(levels).length > 0
  const installed = v.assets.filter((a) => a.installed_at === id),
    here = v.boxes[p.location]?.here
  const visible = (k: string, i: number) => i === 0 || Boolean(levels[k]) === (i === 1)
  const options = v.assets.filter(
    (a) =>
      a.location === p.location &&
      f.tools.includes(a.template_id || '') &&
      (!a.installed_at || (a.installed_at === id && a.facility === key)),
  )
  function ask() {
    modal(
      <>
        <h2>
          确认{act}
          {f.name}
        </h2>
        <p>
          {p.name} · {f.effects[lv]}
        </p>
        {!base && <p>第一项改进将此处设为团队总部。</p>}
        <div className="box">
          团队余额　{v.hq_ip} → <em>{v.hq_ip - f.cost} HQ IP</em>
        </div>
        <div className="row">
          <button onClick={close}>取消</button>
          <button
            className="primary"
            onClick={async () => {
              if (await send('build', id, key)) {
                F(0)
                T(0)
              }
            }}
          >
            确认投入 {f.cost} HQ IP
          </button>
        </div>
      </>,
    )
  }
  function log() {
    modal(
      <>
        <h2>团队 HQ IP</h2>
        <p>团队任务由主持人结算。手动勾选待办不会产生奖励。</p>
        {[...v.hq_log].reverse().map((e, i) => (
          <div className="stat divider" key={i}>
            {e.title}
            <b>
              {e.delta > 0 ? '+' : ''}
              {e.delta}
            </b>
          </div>
        ))}
      </>,
    )
  }
  return (
    <main>
      <aside>
        <div className="title">
          <h3>我的据点</h3>
          <span className="fill" />
          <small>{sites.length} 处</small>
        </div>
        <div>
          {sites.map(([k, a], i) => (
            <button
              key={k}
              className={'site ' + (id === k ? 'active' : '')}
              onClick={() => {
                S(k)
                T(0)
                F(0)
                K(Object.keys(a.levels)[0] || fac[0][0])
              }}
            >
              <span
                dangerouslySetInnerHTML={{ __html: siteIcon(Object.keys(a.levels).length ? 0 : 1 + (i % 2)) }}
              />
              <div>
                <b>{a.name}</b>
                <small>
                  {!a.controlled ? '已失守' : Object.keys(a.levels).length ? '团队总部' : '普通场所'}
                </small>
              </div>
            </button>
          ))}
        </div>
        <div className="balance">
          <small>团队可用点数</small>
          <div>
            <button onClick={log}>明细 ›</button>
            <strong>{v.hq_ip}</strong>
            <em className="mono">HQ IP</em>
          </div>
        </div>
        <div className="pad">
          <small>场地概况</small>
          <div className="stat">
            已建功能区
            <b>
              {Object.keys(levels).length} / {fac.length}
            </b>
          </div>
          <div className="stat">
            已安装设备<b>{installed.length} 件</b>
          </div>
        </div>
        <div className="log pad divider">
          <small>点数动态</small>
          {v.hq_log
            .slice(-3)
            .reverse()
            .map((e, i) => (
              <p key={i}>
                {e.title}　{e.delta > 0 ? '+' : ''}
                {e.delta}
              </p>
            ))}
        </div>
      </aside>
      <section>
        <div className="hero">
          <span dangerouslySetInnerHTML={{ __html: artByKey[base ? 'base' : 'home'] }} />
          <div>
            <em className="mono">{base ? 'HEADQUARTERS' : 'SITE'}</em>
            <h1>{p.name}</h1>
            <small>
              {!p.controlled ? '已失守' : here ? '当前可达' : '远程查看'}　·　
              {base ? '团队总部' : '首项建设后设为总部'}
            </small>
          </div>
        </div>
        <div className="tools">
          <h3>功能区</h3>
          <span className="fill" />
          {['全部', '已建成', '待建设'].map((s, i) => (
            <button
              key={s}
              className={filter === i ? 'active' : ''}
              onClick={() => {
                F(i)
                T(0)
                if (!visible(key, i)) K(fac.find(([k]) => visible(k, i))?.[0] || key)
              }}
            >
              {s}
            </button>
          ))}
        </div>
        <div className="grid">
          {fac
            .filter(([k]) => visible(k, filter))
            .map(([k, a], i) => (
              <button
                key={k}
                className={'card ' + (k === key ? 'active ' : '') + (levels[k] ? '' : 'off')}
                onClick={() => {
                  K(k)
                  T(0)
                  if (innerWidth <= 940)
                    document
                      .querySelector('dialog[open]')
                      ?.firstElementChild?.shadowRoot?.querySelector('article')
                      ?.scrollIntoView()
                }}
              >
                <div className="pic">
                  <span dangerouslySetInnerHTML={{ __html: artByKey[k] }} />
                  <span className="code">0{i + 1}</span>
                  <span className="tag">{['待建设', '已建成', '已升级'][levels[k] || 0]}</span>
                </div>
                <div className="info">
                  <div className="row">
                    <h3>{a.name}</h3>
                    <span className="fill" />
                    <span className="mut">
                      {levels[k] ? (levels[k] === 1 ? 'Ⅰ 级' : 'Ⅱ 级') : a.cost + ' HQ IP'}
                    </span>
                  </div>
                  <small>{a.subtitle}</small>
                </div>
              </button>
            ))}
        </div>
        {!fac.some(([k]) => visible(k, filter)) && <p>此分类暂无功能区</p>}
      </section>
      <article>
        <div className="title">
          <div>
            <small className="mono">{f.en.toUpperCase()}</small>
            <h2>{f.name}</h2>
          </div>
          <span className="fill" />
          <small>{['未建设', 'Ⅰ 级', 'Ⅱ 级'][lv]}</small>
        </div>
        <nav>
          {['功能效果', '设备', '陈设'].map((s, i) => (
            <button key={s} className={i === tab ? 'active' : ''} onClick={() => T(i)}>
              {s}
            </button>
          ))}
        </nav>
        <div className="body pad" key={id + key + tab}>
          {tab === 0 ? (
            <>
              <div className="stat">
                适用对象<b>{f.role}</b>
              </div>
              {f.effects.map((s, i) => (
                <div className="box" key={i}>
                  <b className={lv > i ? 'green' : ''}>
                    {lv > i ? '已启用' : i ? '升级预览' : '建设后'}　/　{i ? 'Ⅱ' : 'Ⅰ'} 级
                  </b>
                  <p>{s}</p>
                </div>
              ))}
              <small>规则摘要 · No Place Like Home</small>
            </>
          ) : !lv ? (
            <p>建设完成后可配置设备和陈设。</p>
          ) : tab === 1 ? (
            <>
              <p>从基地库存安装设备，拆下后自动移回。需本人在场。</p>
              {!options.length && <p>当前库存没有适配设备。</p>}
              {options.map((a) => (
                <div className="box row" key={a.asset_id}>
                  {a.name}
                  <span className="fill" />
                  <button
                    disabled={!here}
                    onClick={() =>
                      send(a.installed_at ? 'uninstall' : 'install', id, key, 'pc', 1, a.asset_id)
                    }
                  >
                    {a.installed_at ? '拆下' : '安装'}
                  </button>
                </div>
              ))}
            </>
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                send('decorate', id, key, 'pc', 1, String(new FormData(e.currentTarget).get('note')))
              }}
            >
              <label>
                陈设描述
                <textarea name="note" maxLength={240} defaultValue={p.decor[key]} />
              </label>
              <p>仅影响场景描述，不消耗 HQ IP，不生成资产。</p>
              <button disabled={!p.controlled}>保存陈设</button>
            </form>
          )}
        </div>
        <div className="action">
          {lv >= 2 ? (
            '已达最高等级'
          ) : (
            <>
              <div className="stat">
                {act}后余额
                <b>
                  {v.hq_ip >= f.cost ? v.hq_ip - f.cost + ' HQ IP' : '还差 ' + (f.cost - v.hq_ip) + ' HQ IP'}
                </b>
              </div>
              <button disabled={!p.controlled || v.hq_ip < f.cost} className="primary full" onClick={ask}>
                {act}
                {f.name}　·　{f.cost} HQ IP
              </button>
            </>
          )}
        </div>
      </article>
    </main>
  )
}
