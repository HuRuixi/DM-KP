import type { CheckResult } from '../api/types'
import {
  CHECK_KIND_LABELS,
  DIFFICULTY_LABELS,
  OUTCOME_BADGE_CLASS,
  OUTCOME_LABELS,
} from '../lib/labels'

interface CheckCardProps {
  result: CheckResult
  animated?: boolean
}

export function CheckCard({ result, animated = false }: CheckCardProps) {
  const { request, outcome, total, target_value, rolls, detail, applied } = result
  const kindLabel = CHECK_KIND_LABELS[request.kind] ?? request.kind
  const badgeClass = OUTCOME_BADGE_CLASS[outcome] ?? 'badge'
  const outcomeLabel = OUTCOME_LABELS[outcome] ?? outcome

  return (
    <div className={`check-card check-card--${outcome}${animated ? ' anim-dice-pop' : ''}`}>
      <div className="check-card-head">
        <div className="row-wrap" style={{ gap: 8 }}>
          <span>🎲</span>
          <strong>{request.actor}</strong>
          <span className="badge">{kindLabel}</span>
          {request.target && <span style={{ color: 'var(--text-primary)' }}>{request.target}</span>}
          {request.difficulty !== 'regular' && (
            <span className="badge badge-warning">{DIFFICULTY_LABELS[request.difficulty]}</span>
          )}
          <span className={`badge ${badgeClass}`}>{outcomeLabel}</span>
        </div>

        <div className="row" style={{ gap: 8, alignItems: 'baseline' }}>
          <span className="check-total">{total}</span>
          {target_value != null && (
            <span style={{ color: 'var(--text-muted)', fontSize: 12 }}>
              / 目标 {target_value}
            </span>
          )}
        </div>
      </div>

      <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
        {detail || `骰点：[${rolls.join(', ')}]`}
        {request.reason ? ` — ${request.reason}` : ''}
      </div>

      {applied && applied.length > 0 && (
        <div className="row-wrap" style={{ gap: 6, marginTop: 2 }}>
          {applied.map((item, i) => (
            <span key={i} className="badge badge-accent">
              {item}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
