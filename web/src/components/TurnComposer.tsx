import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { ChatMessage, PublicSessionState, TurnAction } from '../api/types'
import { Markdown } from './Markdown'
import './turn.css'
type Person = {
  ref: string
  name: string
  aliases: string[]
  color: number
  available: boolean
}
type Part = {
  kind: string
  text: string
  ref?: string
  npc?: string
  to?: string[]
}
type Preview = {
  paint?: Part[]
  segments?: Part[]
  ooc?: string
  error?: string
}
const colors = [
  '#a0dbce',
  '#d4c2ef',
  '#a5c9ed',
  '#e6b5c8',
  '#bbd5a5',
  '#e9b09d',
]
const dm: Person = {
  name: 'DM',
  ref: 'dm',
  aliases: [],
  color: -1,
  available: true,
}
export const color = (p?: Person) =>
  p?.ref === 'dm' ? '#f1ca99' : colors[(p?.color ?? 0) % colors.length]
const part = (v: Part, i: number, people: Person[]) => (
  <span
    key={i}
    className={'turn-' + v.kind}
    style={
      v.kind === 'mention'
        ? { color: color([dm, ...people].find((c) => c.ref === v.ref)) }
        : undefined
    }
  >
    {v.npc && <b className="turn-npc">{v.npc}　</b>}
    {v.text}
  </span>
)
export function TurnBody({
  msg,
  people,
}: {
  msg: ChatMessage
  people: Person[]
}) {
  const paint = msg.meta?.paint as Part[] | undefined
  const seg = msg.meta?.segments as Part[] | undefined
  if (!paint && !seg)
    return msg.kind === 'user' ? (
      <div className="msg-body">{msg.content}</div>
    ) : (
      <Markdown text={msg.content} className="msg-body" />
    )
  return (
    <div className="msg-body turn-body">
      {paint
        ? paint.map((v, i) => part(v, i, people))
        : seg?.map((v, i) => <div key={i}>{part(v, i, people)}</div>)}
      {msg.meta?.action != null && <small>〔{String(msg.meta.action)}〕</small>}
    </div>
  )
}
export function TurnComposer({
  state,
  locked,
  ooc,
  send,
}: {
  state: PublicSessionState
  locked: boolean
  ooc: boolean
  send: (a: TurnAction) => void
}) {
  const people = state.audience ?? []
  const all = [dm, ...people]
  const key = 'dmkp.target.' + state.session_id
  const [target, setTarget] = useState(
    () =>
      localStorage.getItem(key) ??
      (people.length === 1 && people[0].available ? people[0].ref : 'dm'),
  )
  const [free, mode] = useState(
    () => localStorage.getItem('dmkp.format') === 'free',
  )
  const [text, edit] = useState('')
  const [cursor, move] = useState(0)
  const [proof, update] = useState<{ key: string; data: Preview }>()
  const el = useRef<HTMLTextAreaElement>(null),
    paint = useRef<HTMLDivElement>(null)
  const ime = useRef(false)
  const selection = useRef<number | null>(null)
  useLayoutEffect(() => {
    if (selection.current == null) return
    const pos = selection.current
    selection.current = null
    el.current?.focus()
    el.current?.setSelectionRange(pos,pos)
  })
  const standard = !free && !ooc && state.mode === '扮演'
  const body = JSON.stringify({ target, people, text })
  const preview = proof?.key === body ? proof.data : undefined
  const path =
    '/api/sessions/' + encodeURIComponent(state.session_id) + '/input/preview'
  useEffect(() => {
    if (!standard || !text.trim()) return
    const ac = new AbortController()
    const id = setTimeout(async () => {
      try {
        const resp = await fetch(path, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body,
          signal: ac.signal,
        })
        if (!resp.ok) throw Error()
        const data = await resp.json()
        if (!ac.signal.aborted) update({ key: body, data })
      } catch {
        if (!ac.signal.aborted)
          update({
            key: body,
            data: { error: '本地语法检查失败，请检查跑团服务' },
          })
      }
    }, 70)
    return () => {
      clearTimeout(id)
      ac.abort()
    }
  }, [path, body, standard, text])
  const [queued, queue] = useState('')
  useEffect(() => {
    if (queued === body && preview && standard && !locked) {
      queue('')
      if (!preview.error && !ime.current) {
        send({ type: 'say', text, format: 'standard', target })
        edit('')
        move(0)
      }
    }
  }, [queued, body, preview, standard, locked, text, target, send])
  const bad = !text.trim() || locked || !!(standard && preview?.error)
  function submit() {
    if (bad || ime.current) return
    if (standard && !preview) {
      queue(body)
      return
    }
    send(
      ooc
        ? { type: 'correct', text }
        : { type: 'say', text, format: standard ? 'standard' : 'free', target },
    )
    edit('')
    move(0)
  }
  const query = standard
    ? text.slice(0, cursor).match(/[@＠]([^\s@＠（）()]*)$/)?.[1]
    : undefined
  function insert(v: string, replace = false) {
    const f = el.current
    if (!f) return
    const a =
      f.selectionStart - (replace && query != null ? query.length + 1 : 0)
    const end = a + v.length - (v === '（）' ? 1 : 0)
    edit(text.slice(0, a) + v + text.slice(f.selectionEnd))
    move(end)
    selection.current = end
  }
  const chosen = all.find((p) => p.ref === target)
  const targets = new Set(preview?.segments?.flatMap((x) => x.to ?? []))
  const painted = standard && !!preview?.paint?.length
  return (
    <div className="turn-box">
      <div className="turn-bar">
        {!ooc && state.mode === '扮演' && (
          <select
            aria-label="输入格式"
            disabled={locked}
            value={free ? 'free' : 'standard'}
            onChange={(e) => {
              localStorage.setItem('dmkp.format', e.target.value)
              mode(e.target.value === 'free')
            }}
          >
            <option value="standard">标准语法</option>
            <option value="free">自由叙事</option>
          </select>
        )}
        {standard && (
          <>
            <label>
              默认对话{' '}
              <select
                disabled={locked}
                value={target}
                style={{ color: color(chosen) }}
                onChange={(e) => {
                  setTarget(e.target.value)
                  localStorage.setItem(key, e.target.value)
                }}
              >
                {!chosen && (
                  <option value={target} disabled>
                    原对象已离队
                  </option>
                )}
                {all.map((p) => (
                  <option key={p.ref} value={p.ref} disabled={!p.available}>
                    {p.name}
                    {p.available ? '' : ' · 不可用'}
                  </option>
                ))}
              </select>
            </label>
            <button disabled={locked} onClick={() => insert('（）')}>
              （动作）
            </button>
            <button disabled={locked} onClick={() => insert('@')}>
              @ 对象
            </button>
            {!chosen?.available && <span role="alert">请切换默认对象</span>}
          </>
        )}
      </div>
      {query != null && (
        <div className="turn-bar">
          {all
            .filter((p) =>
              [p.name, ...p.aliases].some((n) =>
                n.toLowerCase().includes(query.toLowerCase()),
              ),
            )
            .map((p) => (
              <button
                key={p.ref}
                disabled={!p.available || locked}
                style={{ color: color(p) }}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => insert('@' + p.name + ' ', true)}
              >
                @{p.name}
              </button>
            ))}
        </div>
      )}
      <div className="composer-row">
        <div className="turn-editor">
          <div aria-hidden ref={paint} className="turn-paint">
            {painted && preview?.paint?.map((x, i) => part(x, i, people))}
            {'\u200b'}
          </div>
          <textarea
            ref={el}
            aria-label="本回合输入"
            disabled={locked}
            className={painted ? 'turn-colored' : ''}
            value={text}
            placeholder={
              ooc
                ? '场外交流或修正'
                : free
                  ? '自由描述行动和对话'
                  : '（动作）台词　@ 指定对象　((场外))'
            }
            onSelect={(e) => move(e.currentTarget.selectionStart)}
            onScroll={(e) => {
              if (paint.current)
                paint.current.scrollTop = e.currentTarget.scrollTop
            }}
            onChange={(e) => {
              queue('')
              const f = e.target,
                pos = f.selectionStart,
                raw = f.value
              const match =
                standard && !ime.current
                  ? raw.slice(0, pos).match(/[@＠]([^@＠\s]+) $/)
                  : null
              const options = match
                ? all.filter((x) =>
                    [x.name, ...x.aliases].some(
                      (n) => n.toLowerCase() === match[1].toLowerCase(),
                    ),
                  )
                : []
              if (match && options.length === 1) {
                const next =
                  raw.slice(0, pos - match[0].length) +
                  '@' +
                  options[0].name +
                  ' '
                edit(next + raw.slice(pos))
                move(next.length)
                selection.current = next.length
              } else {
                edit(raw)
                move(pos)
              }
            }}
            onCompositionStart={() => {
              ime.current = true
              queue('')
            }}
            onCompositionEnd={() => (ime.current = false)}
            onKeyDown={(e) => {
              if (
                e.key === 'Enter' &&
                !e.shiftKey &&
                !ime.current &&
                !e.nativeEvent.isComposing &&
                e.keyCode !== 229
              ) {
                e.preventDefault()
                submit()
              }
            }}
          />
        </div>
        <button className="btn btn-primary" disabled={bad} onClick={submit}>
          发送
        </button>
      </div>
      {standard && (
        <div className="turn-info" aria-live="polite">
          {preview?.error ??
            (preview?.ooc
              ? '场外 · 不推进时间'
              : preview?.segments
                ? [
                    '动作 × ' +
                      preview.segments.filter((x) => x.kind === 'action')
                        .length,
                    ...all
                      .filter((x) => targets.has(x.ref))
                      .map((x) => '@' + x.name),
                  ].join('　')
                : '括号内行动，括号外台词。@ 持续到下次切换或本条结束。')}
        </div>
      )}
    </div>
  )
}
