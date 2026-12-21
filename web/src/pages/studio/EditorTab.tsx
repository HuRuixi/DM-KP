import { useEffect, useRef, useState } from 'react'
import {
  downloadDocxUrl,
  updateDocument,
  uploadDocx,
  type WorkDocument,
} from '../../api/studio'

interface EditorTabProps {
  workId: string
  doc: WorkDocument
  onDocUpdated: (next: WorkDocument) => void
  onNotify: (kind: 'success' | 'error' | 'info', msg: string) => void
}

export function EditorTab({ workId, doc, onDocUpdated, onNotify }: EditorTabProps) {
  const [docText, setDocText] = useState(doc.document_text)
  const [settingText, setSettingText] = useState(doc.setting_text)
  const [saving, setSaving] = useState(false)
  const [uploading, setUploading] = useState<'document' | 'setting' | null>(null)
  const docFileRef = useRef<HTMLInputElement>(null)
  const settingFileRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    setDocText(doc.document_text)
    setSettingText(doc.setting_text)
  }, [doc.work_id, doc.document_text, doc.setting_text])

  const dirty = docText !== doc.document_text || settingText !== doc.setting_text
  const localWordCount = docText.replace(/\s+/g, '').length
  const localSettingCount = settingText.replace(/\s+/g, '').length

  async function handleSave() {
    setSaving(true)
    try {
      const updated = await updateDocument(workId, {
        document_text: docText,
        setting_text: settingText,
      })
      onDocUpdated(updated)
      onNotify('success', '已保存主文本与设定文本。')
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '保存失败')
    } finally {
      setSaving(false)
    }
  }

  async function handleUpload(target: 'document' | 'setting', file: File | undefined) {
    if (!file) return
    setUploading(target)
    try {
      const res = await uploadDocx(workId, file, target)
      onDocUpdated(res.document)
      onNotify('success', `已从「${res.filename}」导入${target === 'setting' ? '设定文本' : '主文本'}。`)
    } catch (e) {
      onNotify('error', e instanceof Error ? e.message : '上传 .docx 失败')
    } finally {
      setUploading(null)
    }
  }

  return (
    <div className="stack">
      {/* 操作栏 */}
      <div className="card" style={{ padding: '12px 16px' }}>
        <div className="row-wrap">
          <button
            className="btn btn-primary btn-sm"
            onClick={handleSave}
            disabled={saving || !dirty}
          >
            {saving && <span className="spinner" />}
            {dirty ? '保存变更' : '已保存'}
          </button>
          <span className="badge mono">正文 {localWordCount} 字</span>
          <span className="badge mono">设定 {localSettingCount} 字</span>
          {doc.doc_stale && <span className="badge badge-warning">Wiki 主文本落后</span>}
          {doc.setting_stale && <span className="badge badge-info">Wiki 设定待同步</span>}
          {dirty && <span className="badge badge-accent">未保存</span>}
          <div className="spacer" />
          <input
            ref={docFileRef}
            type="file"
            accept=".docx"
            style={{ display: 'none' }}
            onChange={(e) => {
              void handleUpload('document', e.target.files?.[0])
              e.target.value = ''
            }}
          />
          <input
            ref={settingFileRef}
            type="file"
            accept=".docx"
            style={{ display: 'none' }}
            onChange={(e) => {
              void handleUpload('setting', e.target.files?.[0])
              e.target.value = ''
            }}
          />
          <button
            className="btn btn-sm"
            onClick={() => docFileRef.current?.click()}
            disabled={uploading !== null}
          >
            {uploading === 'document' && <span className="spinner" />}
            导入正文 .docx
          </button>
          <a
            className="btn btn-sm"
            href={downloadDocxUrl(workId, 'document')}
            download
          >
            导出正文 .docx
          </a>
          <button
            className="btn btn-sm"
            onClick={() => settingFileRef.current?.click()}
            disabled={uploading !== null}
          >
            {uploading === 'setting' && <span className="spinner" />}
            导入设定 .docx
          </button>
          <a
            className="btn btn-sm"
            href={downloadDocxUrl(workId, 'setting')}
            download
          >
            导出设定 .docx
          </a>
        </div>
      </div>

      {/* 双通道编辑区 */}
      <div className="studio-editor-grid">
        <div className="card stack">
          <div className="panel-title">
            <span>01 // 主文本（小说正文）</span>
            <span className="mono">{doc.paragraph_count} 段</span>
          </div>
          <textarea
            className="textarea studio-textarea-doc"
            value={docText}
            onChange={(e) => setDocText(e.target.value)}
            placeholder="在此输入或粘贴小说正文，段落之间以空行分隔……"
            onKeyDown={(e) => {
              if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
                e.preventDefault()
                if (dirty && !saving) void handleSave()
              }
            }}
          />
        </div>

        <div className="card stack">
          <div className="panel-title">
            <span>02 // 设定甲板（设定文本）</span>
            <span className="badge badge-info">独立通道</span>
          </div>
          <textarea
            className="textarea studio-textarea-setting"
            value={settingText}
            onChange={(e) => setSettingText(e.target.value)}
            placeholder="在此维护世界观设定、角色小传、硬性规则（用于 Wiki 生成、天意干预与设定评价）……"
            onKeyDown={(e) => {
              if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
                e.preventDefault()
                if (dirty && !saving) void handleSave()
              }
            }}
          />
        </div>
      </div>
    </div>
  )
}
