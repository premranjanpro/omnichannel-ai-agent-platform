import { PlanPreviewResponse } from '../autopilotApi';

interface Props {
  plan: PlanPreviewResponse;
  busy: boolean;
  onApplySafe: () => void;
  onApproveAll: () => void;
  onRollback: () => void;
  onUndoAction: (actionId: string) => void;
}

const RISK_STYLE: Record<string, { bg: string; color: string }> = {
  safe: { bg: '#dcfce7', color: '#166534' },
  review: { bg: '#fef3c7', color: '#92400e' },
  needs_secret: { bg: '#ede9fe', color: '#5b21b6' },
  blocked: { bg: '#fee2e2', color: '#991b1b' },
};

export default function PlanPreview({
  plan,
  busy,
  onApplySafe,
  onApproveAll,
  onRollback,
  onUndoAction,
}: Props) {
  return (
    <div className="card" style={{ padding: 14, display: 'grid', gap: 10 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
        <div>
          <strong style={{ fontSize: 14 }}>Setup Plan v{plan.version}</strong>
          <span className="badge" style={{ marginLeft: 8, textTransform: 'uppercase', fontSize: 10.5 }}>
            {plan.status}
          </span>
        </div>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          <button type="button" className="btn" disabled={busy} onClick={onApplySafe}>
            Apply Safe Only
          </button>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={onApproveAll}>
            Approve &amp; Apply All
          </button>
          <button type="button" className="btn" disabled={busy} onClick={onRollback}>
            Rollback Plan
          </button>
        </div>
      </div>

      <div style={{ display: 'grid', gap: 8 }}>
        {plan.actions.map((act) => {
          const rs = RISK_STYLE[act.risk] || RISK_STYLE.review;
          const canUndo = act.status === 'applied' && act.reversibility === 'reversible';
          return (
            <div
              key={act.id}
              style={{
                border: '1px solid #e2e8f0',
                borderRadius: 8,
                padding: '10px 12px',
                background: '#fff',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                gap: 10,
                flexWrap: 'wrap',
              }}
            >
              <div style={{ display: 'grid', gap: 3 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                  <strong style={{ fontSize: 13 }}>{act.title}</strong>
                  <span style={{ fontSize: 10.5, padding: '1px 7px', borderRadius: 999, background: rs.bg, color: rs.color }}>
                    {act.risk}
                  </span>
                  <span style={{ fontSize: 10.5, color: '#64748b' }}>
                    {act.reversibility === 'irreversible' ? 'Cannot be undone' : act.reversibility}
                  </span>
                </div>
                {act.why && <div style={{ fontSize: 12, color: '#475569' }}>{act.why}</div>}
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span className="badge" style={{ fontSize: 11 }}>{act.status}</span>
                {canUndo && (
                  <button
                    type="button"
                    className="btn"
                    style={{ padding: '3px 8px', fontSize: 11 }}
                    disabled={busy}
                    onClick={() => onUndoAction(act.id)}
                  >
                    Undo
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
