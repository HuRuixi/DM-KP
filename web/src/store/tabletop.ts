import { create } from 'zustand'
import {
  getSession,
  patchSession,
  rollDice,
  streamTurn,
  undoSession,
} from '../api/client'
import type {
  ChatMessage,
  CheckResult,
  MessageKind,
  PublicSessionState,
  SSEEvent,
  SessionPatchRequest,
  TurnAction,
} from '../api/types'

export interface StreamingBubble {
  id: string
  name: string
  kind: MessageKind
  content: string
}

interface TabletopStore {
  sessionId: string | null
  state: PublicSessionState | null
  messages: ChatMessage[]
  streaming: StreamingBubble[]
  isLoading: boolean
  isStreaming: boolean
  progressText: string
  error: string | null
  wikiBadge: string | null
  lastRollId: string | null

  loadSession: (sessionId: string) => Promise<void>
  runAction: (action: TurnAction) => Promise<void>
  undo: () => Promise<void>
  freeRoll: (notation: string) => Promise<void>
  updateSettings: (patch: SessionPatchRequest) => Promise<void>
  clearError: () => void
  clearWikiBadge: () => void
}

let activeController: AbortController | null = null

export const useTabletopStore = create<TabletopStore>((set, get) => ({
  sessionId: null,
  state: null,
  messages: [],
  streaming: [],
  isLoading: false,
  isStreaming: false,
  progressText: '',
  error: null,
  wikiBadge: null,
  lastRollId: null,

  loadSession: async (sessionId: string) => {
    if (activeController) {
      activeController.abort()
      activeController = null
    }
    set({
      sessionId,
      isLoading: true,
      isStreaming: false,
      streaming: [],
      progressText: '',
      error: null,
      wikiBadge: null,
    })
    try {
      const data = await getSession(sessionId)
      set({
        state: data.state,
        messages: data.messages ?? [],
        isLoading: false,
      })
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : '加载会话失败',
        isLoading: false,
      })
    }
  },

  runAction: async (action: TurnAction) => {
    const { sessionId, isStreaming } = get()
    if (!sessionId || isStreaming) return

    const controller = new AbortController()
    activeController = controller

    set({
      isStreaming: true,
      streaming: [],
      progressText: '',
      error: null,
    })

    const handleEvent = (ev: SSEEvent) => {
      switch (ev.type) {
        case 'message_start':
          set((s) => ({
            progressText: '',
            streaming: [
              ...s.streaming.filter((b) => b.id !== ev.id),
              { id: ev.id, name: ev.name, kind: ev.kind, content: '' },
            ],
          }))
          break
        case 'token':
          set((s) => {
            const exists = s.streaming.some((b) => b.id === ev.id)
            if (!exists) {
              return {
                streaming: [
                  ...s.streaming,
                  { id: ev.id, name: 'DM', kind: 'dm', content: ev.text },
                ],
              }
            }
            return {
              streaming: s.streaming.map((b) =>
                b.id === ev.id ? { ...b, content: b.content + ev.text } : b,
              ),
            }
          })
          break
        case 'message':
          set((s) => {
            const msgId = ev.message.id
            const nextStreaming = msgId
              ? s.streaming.filter((b) => b.id !== msgId)
              : s.streaming.length > 0
                ? s.streaming.slice(1)
                : []
            // 避免重复添加同一条 id 消息
            const dup = msgId && s.messages.some((m) => m.id === msgId)
            return {
              streaming: nextStreaming,
              messages: dup ? s.messages : [...s.messages, ev.message],
            }
          })
          break
        case 'check_result': {
          const check: CheckResult = ev.result
          set({ lastRollId: check.request.id })
          break
        }
        case 'check_required':
          set((s) => ({
            state: s.state
              ? { ...s.state, pending_checks: ev.checks, phase: 'awaiting_roll' }
              : s.state,
          }))
          break
        case 'gate_blocked':
          set({ error: ev.message })
          break
        case 'progress':
          set({ progressText: ev.text })
          break
        case 'state':
          set({ state: ev.state })
          break
        case 'wiki_updated':
          set({
            wikiBadge: `Wiki 已自动更新：变更 ${ev.changed} 页 / 删除 ${ev.deleted} 页`,
          })
          break
        case 'error':
          set({ error: ev.message })
          break
        case 'done':
          break
      }
    }

    try {
      await streamTurn(sessionId, action, handleEvent, controller.signal)
    } catch (err) {
      if ((err as { name?: string })?.name !== 'AbortError') {
        set({ error: err instanceof Error ? err.message : '流式请求中断' })
      }
    } finally {
      if (activeController === controller) {
        activeController = null
      }
      set({
        isStreaming: false,
        streaming: [],
        progressText: '',
      })
    }
  },

  undo: async () => {
    const { sessionId, isStreaming } = get()
    if (!sessionId || isStreaming) return
    set({ error: null })
    try {
      const res = await undoSession(sessionId)
      set({ state: res.state, messages: res.messages })
    } catch (err) {
      set({ error: err instanceof Error ? err.message : '撤销失败' })
    }
  },

  freeRoll: async (notation: string) => {
    const { sessionId } = get()
    if (!sessionId) return
    set({ error: null })
    try {
      const res = await rollDice(sessionId, notation)
      if (res.message) {
        const msg = res.message
        set((s) => ({ messages: [...s.messages, msg] }))
      } else {
        const detail = await getSession(sessionId)
        set({ state: detail.state, messages: detail.messages })
      }
    } catch (err) {
      set({ error: err instanceof Error ? err.message : '掷骰失败' })
    }
  },

  updateSettings: async (patch: SessionPatchRequest) => {
    const { sessionId } = get()
    if (!sessionId) return
    set({ error: null })
    try {
      const res = await patchSession(sessionId, patch)
      const nextState = 'state' in res ? res.state : res
      set({ state: nextState })
    } catch (err) {
      set({ error: err instanceof Error ? err.message : '更新设置失败' })
    }
  },

  clearError: () => set({ error: null }),
  clearWikiBadge: () => set({ wikiBadge: null }),
}))
