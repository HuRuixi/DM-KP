import { useMemo } from 'react'
import { marked } from 'marked'

marked.setOptions({
  breaks: true,
  gfm: true,
})

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

/** 轻量消毒：转义危险标签与事件处理器，保留常见 Markdown HTML 输出 */
function renderSafeMarkdown(text: string): string {
  const safeInput = escapeHtml(text)
  const html = marked.parse(safeInput, { async: false }) as string
  return html.replace(/href="javascript:[^"]*"/gi, 'href="#"')
}

interface MarkdownProps {
  text: string
  className?: string
  streaming?: boolean
}

export function Markdown({ text, className = '', streaming = false }: MarkdownProps) {
  const html = useMemo(() => renderSafeMarkdown(text), [text])
  return (
    <div className={`prose ${className}`}>
      <div dangerouslySetInnerHTML={{ __html: html }} />
      {streaming && <span className="streaming-cursor" aria-hidden="true" />}
    </div>
  )
}
