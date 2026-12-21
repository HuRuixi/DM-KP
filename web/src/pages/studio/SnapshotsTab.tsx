import { useCallback, useEffect, useState } from 'react'
import {
  createSnapshot,
  deleteSnapshot,
  listSnapshots,
  restoreSnapshot,
  type SnapshotItem,
  type WorkDocument,
} from '../../api/studio'

interface SnapshotsTabProps {
  workId: string
  onDocUpdated: (next: WorkDocument) => void
  onNotify: (kind: 'success' | 'error' | 'info', msg: string) => void
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  return `${(bytes / 1024).toFixed(1)} KB`
}

export function SnapshotsTab({ workId, onDocUpdated, onNotify }: SnapshotsTabProps) {
  const [snapshots, setSnapshots] = useState<SnapshotItem[]>([])
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [reason, setReason] = useState('manual')

  const refresh = useCallback(async () => {
    setLoading(true)
    try {
      const res = await listSnapshots(workId)
      setSnapshots(res.snapshots)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '加载快照失败')
    } finally {
      setLoading(false)
    }
  }, [workId, onNotify])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function handleCreate() {
    setBusy('__create__')
    try {
      const res = await createSnapshot(workId, reason.trim() || 'manual')
      setSnapshots(res.snapshots)
      onNotify('success', `已创建快照：${res.name}`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '创建快照失败')
    } finally {
      setBusy(null)
    }
  }

  async function handleRestore(name: string) {
    if (!window.confirm(`确定用快照「${name}」覆盖当前主文本吗？`)) return
    setBusy(name)
    try {
      const res = await restoreSnapshot(workId, name)
      onDocUpdated(res.document)
      onNotify('success', `已恢复快照：${name}`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '恢复快照失败')
    } finally {
      setBusy(null)
    }
  }

  async function handleDelete(name: string) {
    if (!window.confirm(`确定永久删除快照「${name}」吗？`)) return
    setBusy(name)
    try {
      await deleteSnapshot(workId, name)
      setSnapshots((prev) => prev.filter((s) => s.name !== name))
      onNotify('success', `已删除快照：${name}`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '删除快照失败')
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="stack">
      <div className="card">
        <div className="panel-title">
          <span>创建手动快照</span>
          <span className="field-hint">自动快照仅保留最新一份，手动快照不限量</span>
        </div>
        <div className="row-wrap">
          <input
            className="input input-sm"
            style={{ maxWidth: 260 }}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="快照标签（如：定稿前 / 第三章）"
          />
          <button
            className="btn btn-primary btn-sm"
            onClick={handleCreate}
            disabled={busy !== null}
          >
            {busy === '__create__' && <span className="spinner" />}
            创建快照
          </button>
          <button className="btn btn-sm" onClick={refresh} disabled={loading}>
            刷新
          </button>
        </div>
      </div>

      <div className="card stack">
        <div className="panel-title">
          <span>历史快照列表</span>
          <span className="badge mono">{snapshots.length}</span>
        </div>

        {loading && snapshots.length === 0 ? (
          <div className="row" style={{ color: 'var(--text-muted)' }}>
            <span className="spinner" /> 加载中…
          </div>
        ) : snapshots.length === 0 ? (
          <div className="empty-state">
            <div className="empty-state-title">暂无快照</div>
            <div>在大改正文前可先保存一份手动快照，方便随时回退。</div>
          </div>
        ) : (
          <div className="stack">
            {snapshots.map((snap) => (
              <div key={snap.name} className="studio-snap-row">
                <div style={{ minWidth: 0 }}>
                  <div className="row-wrap">
                    <span className="mono" style={{ fontSize: 12.5 }}>
                      {snap.name}
                    </span>
                    <span className={`badge ${snap.is_auto ? 'badge-warning' : 'badge-info'}`}>
                      {snap.is_auto ? '自动' : '手动'}
                    </span>
                    <span className="badge mono">{formatBytes(snap.size)}</span>
                  </div>
                  <div className="field-hint mono" style={{ marginTop: 2 }}>
                    {snap.created_at ? snap.created_at.replace('T', ' ').slice(0, 19) : ''}
                  </div>
                </div>
                <div className="row">
                  <button
                    className="btn btn-sm"
                    onClick={() => handleRestore(snap.name)}
                    disabled={busy !== null}
                  >
                    恢复到正文
                  </button>
                  <button
                    className="btn btn-danger btn-sm"
                    onClick={() => handleDelete(snap.name)}
                    disabled={busy !== null}
                  >
                    删除
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
