import { useMemo } from 'react'
import { marked } from 'marked'

interface MarkdownViewProps {
  text: string
  className?: string
}

/** 使用 marked 同步渲染 Markdown 正文 */
export function MarkdownView({ text, className = '' }: MarkdownViewProps) {
  const html = useMemo(() => {
    if (!text.trim()) return '<p style="color: var(--text-muted)">（暂无内容）</p>'
    return marked.parse(text, { async: false, breaks: true }) as string
  }, [text])

  return <div className={`studio-prose ${className}`} dangerouslySetInnerHTML={{ __html: html }} />
}
