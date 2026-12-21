import { useCallback, useEffect, useState } from 'react'
import {
  activateWork,
  createWork,
  deleteWork,
  getDocument,
  listWorks,
  renameWork,
  type WorkDocument,
  type WorkEntry,
} from '../../api/studio'
import { CoCreationTab } from './CoCreationTab'
import { CollabTab } from './CollabTab'
import { ContextTab } from './ContextTab'
import { EditorTab } from './EditorTab'
import { SnapshotsTab } from './SnapshotsTab'
import { ToolsTab } from './ToolsTab'
import { WikiTab } from './WikiTab'
import './studio.css'

type StudioTab = 'editor' | 'collab' | 'cocreation' | 'context' | 'wiki' | 'tools' | 'snapshots'

export default function StudioPage() {
  const [works, setWorks] = useState<WorkEntry[]>([])
  const [activeId, setActiveId] = useState<string>('')
  const [doc, setDoc] = useState<WorkDocument | null>(null)
  const [tab, setTab] = useState<StudioTab>('editor')
  const [newTitle, setNewTitle] = useState('')
  const [loading, setLoading] = useState(true)
  const [notice, setNotice] = useState<{ kind: 'success' | 'error' | 'info'; msg: string } | null>(
    null,
  )

  const notify = useCallback((kind: 'success' | 'error' | 'info', msg: string) => {
    setNotice({ kind, msg })
  }, [])

  const loadDoc = useCallback(
    async (workId: string) => {
      if (!workId) {
        setDoc(null)
        return
      }
      try {
        const data = await getDocument(workId)
        setDoc(data)
      } catch (e) {
        notify('error', e instanceof Error ? e.message : '加载作品文档失败')
      }
    },
    [notify],
  )

  const refreshWorks = useCallback(
    async (preferId?: string) => {
      setLoading(true)
      try {
        const res = await listWorks()
        setWorks(res.works)
        const targetId =
          preferId && res.works.some((w) => w.id === preferId)
            ? preferId
            : res.active_id && res.works.some((w) => w.id === res.active_id)
              ? res.active_id
              : res.works[0]?.id ?? ''
        setActiveId(targetId)
        await loadDoc(targetId)
      } catch (e) {
        notify('error', e instanceof Error ? e.message : '加载作品列表失败')
      } finally {
        setLoading(false)
      }
    },
    [loadDoc, notify],
  )

  useEffect(() => {
    void refreshWorks()
  }, [refreshWorks])

  async function handleCreateWork() {
    const title = newTitle.trim()
    if (!title) return
    try {
      const res = await createWork(title)
      setNewTitle('')
      notify('success', `已新建作品「${res.title}」。`)
      await refreshWorks(res.id)
    } catch (e) {
      notify('error', e instanceof Error ? e.message : '新建作品失败')
    }
  }

  async function handleSelectWork(workId: string) {
    if (workId === activeId) return
    try {
      await activateWork(workId)
      setActiveId(workId)
      await loadDoc(workId)
    } catch (e) {
      notify('error', e instanceof Error ? e.message : '切换作品失败')
    }
  }

  async function handleRenameWork() {
    if (!doc) return
    const next = window.prompt('请输入新的作品标题：', doc.title)
    if (!next || !next.trim() || next.trim() === doc.title) return
    try {
      await renameWork(doc.work_id, next.trim())
      notify('success', `已重命名为「${next.trim()}」。`)
      await refreshWorks(doc.work_id)
    } catch (e) {
      notify('error', e instanceof Error ? e.message : '重命名失败')
    }
  }

  async function handleDeleteWork() {
    if (!doc) return
    if (!window.confirm(`确定永久删除作品「${doc.title}」及其全部快照和 Wiki 吗？`)) return
    try {
      const res = await deleteWork(doc.work_id)
      notify('success', `已删除作品「${doc.title}」。`)
      await refreshWorks(res.active_id)
    } catch (e) {
      notify('error', e instanceof Error ? e.message : '删除作品失败')
    }
  }

  return (
    <div className="studio-shell">
      {/* 左侧作品库轨道 */}
      <aside className="studio-rail">
        <div className="panel-title" style={{ marginBottom: 4 }}>
          <span>作品库 // WORKS</span>
          <span className="badge mono">{works.length}</span>
        </div>

        <div className="row">
          <input
            className="input input-sm"
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            placeholder="新作品标题……"
            onKeyDown={(e) => {
              if (e.key === 'Enter') void handleCreateWork()
            }}
          />
          <button
            className="btn btn-primary btn-sm"
            onClick={handleCreateWork}
            disabled={!newTitle.trim()}
          >
            新建
          </button>
        </div>

        <div className="studio-work-list">
          {loading && works.length === 0 ? (
            <div className="row" style={{ color: 'var(--text-muted)', padding: 8 }}>
              <span className="spinner" /> 加载中…
            </div>
          ) : works.length === 0 ? (
            <div className="field-hint" style={{ padding: 8 }}>
              还没有作品，在上方输入标题新建第一部作品。
            </div>
          ) : (
            works.map((w) => (
              <button
                key={w.id}
                className={`studio-work-item ${w.id === activeId ? 'active' : ''}`}
                onClick={() => handleSelectWork(w.id)}
              >
                <span className="studio-work-title">{w.title}</span>
                <span className="studio-work-meta">
                  {(w.updated_at || w.created_at || '').replace('T', ' ').slice(0, 16)}
                </span>
              </button>
            ))
          )}
        </div>
      </aside>

      {/* 右侧主工作区 */}
      <main className="studio-main">
        {notice && (
          <div
            className={`alert ${
              notice.kind === 'error'
                ? 'alert-error'
                : notice.kind === 'success'
                  ? 'alert-success'
                  : 'alert-info'
            }`}
          >
            <span>{notice.msg}</span>
            <button className="btn btn-ghost btn-xs" onClick={() => setNotice(null)}>
              关闭
            </button>
          </div>
        )}

        {!doc ? (
          <div className="empty-state">
            <div className="empty-state-title">写作工坊已就绪</div>
            <div>请在左侧新建或选择一部作品，即可开始编辑正文、管理快照、维护世界 Wiki 与使用写作工具。</div>
          </div>
        ) : (
          <>
            <div className="studio-header">
              <div className="studio-header-top">
                <div>
                  <div className="page-eyebrow">STUDIO // 写作工坊</div>
                  <div className="row-wrap">
                    <h1 className="page-title" style={{ fontSize: 21 }}>
                      {doc.title}
                    </h1>
                    {doc.has_wiki && (
                      <span className="badge badge-info mono">Wiki v{doc.wiki_version}</span>
                    )}
                    {doc.active_style && (
                      <span className="badge badge-accent">风格：{doc.active_style}</span>
                    )}
                    {doc.has_reference && (
                      <span className="badge badge-info">同人：{doc.reference_title}</span>
                    )}
                    <span className="badge mono">{doc.word_count} 字</span>
                  </div>
                </div>
                <div className="row">
                  <button className="btn btn-sm" onClick={handleRenameWork}>
                    重命名
                  </button>
                  <button className="btn btn-danger btn-sm" onClick={handleDeleteWork}>
                    删除作品
                  </button>
                </div>
              </div>

              <div className="tabs">
                <button
                  className={`tab-btn ${tab === 'editor' ? 'active' : ''}`}
                  onClick={() => setTab('editor')}
                >
                  编辑器
                </button>
                <button
                  className={`tab-btn ${tab === 'collab' ? 'active' : ''}`}
                  onClick={() => setTab('collab')}
                >
                  协作流水线
                </button>
                <button
                  className={`tab-btn ${tab === 'cocreation' ? 'active' : ''}`}
                  onClick={() => setTab('cocreation')}
                >
                  共创续写
                </button>
                <button
                  className={`tab-btn ${tab === 'context' ? 'active' : ''}`}
                  onClick={() => setTab('context')}
                >
                  设定注入
                </button>
                <button
                  className={`tab-btn ${tab === 'wiki' ? 'active' : ''}`}
                  onClick={() => setTab('wiki')}
                >
                  世界 Wiki
                </button>
                <button
                  className={`tab-btn ${tab === 'tools' ? 'active' : ''}`}
                  onClick={() => setTab('tools')}
                >
                  写作工具
                </button>
                <button
                  className={`tab-btn ${tab === 'snapshots' ? 'active' : ''}`}
                  onClick={() => setTab('snapshots')}
                >
                  快照
                </button>
              </div>
            </div>

            {tab === 'editor' && (
              <EditorTab
                workId={doc.work_id}
                doc={doc}
                onDocUpdated={setDoc}
                onNotify={notify}
              />
            )}
            {tab === 'collab' && (
              <CollabTab
                workId={doc.work_id}
                doc={doc}
                onDocUpdated={setDoc}
                onNotify={notify}
              />
            )}
            {tab === 'cocreation' && (
              <CoCreationTab
                workId={doc.work_id}
                onDocUpdated={setDoc}
                onNotify={notify}
              />
            )}
            {tab === 'context' && (
              <ContextTab
                workId={doc.work_id}
                doc={doc}
                onRefreshDoc={() => loadDoc(doc.work_id)}
                onNotify={notify}
              />
            )}
            {tab === 'snapshots' && (
              <SnapshotsTab
                workId={doc.work_id}
                onDocUpdated={setDoc}
                onNotify={notify}
              />
            )}
            {tab === 'wiki' && (
              <WikiTab
                workId={doc.work_id}
                settingText={doc.setting_text}
                onRefreshDoc={() => loadDoc(doc.work_id)}
                onNotify={notify}
              />
            )}
            {tab === 'tools' && (
              <ToolsTab
                workId={doc.work_id}
                doc={doc}
                onRefreshDoc={() => loadDoc(doc.work_id)}
                onNotify={notify}
              />
            )}
          </>
        )}
      </main>
    </div>
  )
}
