/// <reference types="vite/client" />
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { loadout } from '../api/client'
import type { KitOp, LoadoutView } from '../api/types'
import { Headquarters } from './Headquarters'
import { Inventory } from './Inventory'
import kitStyle from './loadout.css?raw'
import hqStyle from './hq.css?raw'
export interface ManagerProps {
  v: LoadoutView
  send: (
    op: KitOp,
    target: string,
    dest?: string,
    actor?: string,
    count?: number,
    value?: string,
    preview?: boolean,
  ) => Promise<LoadoutView | undefined>
  modal: (x: ReactNode) => void
  close: () => void
}
export function Loadout({
  id,
  locked,
  refresh,
}: {
  id: string
  locked: boolean
  refresh: () => Promise<void>
}) {
  const [screen, set] = useState(''),
    [v, V] = useState<LoadoutView>(),
    [err, E] = useState(''),
    [busy, B] = useState(false),
    [content, modal] = useState<ReactNode>(null)
  const host = useRef<HTMLDialogElement>(null),
    [root, R] = useState<ShadowRoot>()
  const mutex = useRef(false)
  const close = () => modal(null)
  async function open(screen: string) {
    if (mutex.current || locked) return
    mutex.current = true
    B(true)
    E('')
    try {
      V(await loadout(id))
      set(screen)
    } catch (e) {
      E(String(e))
    } finally {
      B(false)
      mutex.current = false
    }
  }
  useEffect(() => {
    const d = host.current
    if (!screen || !d) return
    const el = d.firstElementChild as HTMLElement
    const target = el.shadowRoot || el.attachShadow({ mode: 'open' })
    R(target)
    d.showModal()
    return () => {
      d.close()
    }
  }, [screen])
  const send: ManagerProps['send'] = async (
    op,
    target,
    dest = '',
    actor = 'pc',
    count = 1,
    value = '',
    preview = false,
  ) => {
    if (!v || mutex.current || locked) return
    mutex.current = true
    B(true)
    E('')
    try {
      const updated = await loadout(id, {
        op,
        target,
        dest,
        actor,
        count,
        value,
        preview,
        revision: v.revision,
      })
      if (!preview) {
        V(updated)
        close()
        await refresh()
      }
      return updated
    } catch (e) {
      close()
      E(String(e))
    } finally {
      B(false)
      mutex.current = false
    }
  }
  const props = { v: v!, send, modal, close }
  const hq = screen === '总部管理'
  function exit() {
    if (busy) return
    close()
    set('')
    E('')
    R(undefined)
  }
  return (
    <>
      <div style={{ display: 'flex', gap: 8 }}>
        {['队伍整备', '总部管理'].map((x) => (
          <button
            style={{ flex: 1, padding: '12px 4px' }}
            key={x}
            className="btn"
            disabled={locked || busy}
            onClick={() => open(x)}
          >
            {x}
          </button>
        ))}
      </div>
      {!screen && err && <div className="alert alert-error">{err}</div>}
      {screen && (
        <dialog
          ref={host}
          aria-label={screen}
          onCancel={(e) => {
            e.preventDefault()
            if (content) close()
            else exit()
          }}
          style={{
            width: '100vw',
            height: '100dvh',
            maxWidth: 'none',
            maxHeight: 'none',
            margin: 0,
            padding: 0,
            border: 0,
            overflow: 'hidden',
          }}
        >
          <div />
        </dialog>
      )}
      {root &&
        v &&
        createPortal(
          <>
            <style>{hq ? hqStyle : kitStyle}</style>
            <div className="shell" onKeyDown={(e) => e.stopPropagation()}>
              <header>
                <i>D20</i>
                <b className="wide">DM-KP 跑团台　/　</b>
                <b>{screen}</b>
                <small>{v.here}</small>
                <span className="fill space" />
                {busy && '同步中'}
                <button disabled={busy} onClick={exit}>
                  返回跑团台
                </button>
              </header>
              {hq ? <Headquarters {...props} /> : <Inventory {...props} />}
              <footer>
                {hq
                  ? '总部改进点数全队共享 · 选中功能区查看条件及效果'
                  : '拖动转移或换装　 ·　Shift 拖动整组转移　 ·　单击操作 · 双击穿脱　 ·　拖到右侧图标可直接交接'}
              </footer>
              {content && (
                <div
                  className="modalShade"
                  onClick={(e) => {
                    if (e.target === e.currentTarget) close()
                  }}
                >
                  <dialog open>
                    <button style={{ float: 'right' }} onClick={close}>
                      关闭
                    </button>
                    {content}
                  </dialog>
                </div>
              )}
              {err && (
                <button id={hq ? 'toast' : 'notice'} style={{ pointerEvents: 'auto' }} onClick={() => E('')}>
                  {err}　×
                </button>
              )}
            </div>
          </>,
          root,
        )}
    </>
  )
}
