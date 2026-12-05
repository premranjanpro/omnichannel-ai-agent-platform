import { FormEvent, useState } from 'react';

export interface UiBlock {
  type: 'kpi_row' | 'chart' | 'table' | 'form' | 'action_chips';
  title?: string;
  items?: { label: string; value: string }[];
  chart_type?: 'bar' | 'donut';
  series?: { label: string; value: number; color?: string }[];
  columns?: string[];
  rows?: string[][];
  submit_label?: string;
  fields?: { name: string; label: string; type?: string; placeholder?: string }[];
  chips?: { label: string; message: string }[];
}

export default function RichChatBlocks({
  blocks,
  onAction,
  onFormSubmit,
}: {
  blocks?: UiBlock[];
  onAction?: (message: string) => void;
  onFormSubmit?: (title: string, values: Record<string, string>) => void;
}) {
  const [formState, setFormState] = useState<Record<string, string>>({});
  const [submittedIdx, setSubmittedIdx] = useState<number | null>(null);

  if (!blocks || blocks.length === 0) return null;

  return (
    <div style={{ display: 'grid', gap: 10, marginTop: 10 }}>
      {blocks.map((b, idx) => {
        if (b.type === 'kpi_row' && b.items) {
          return (
            <div key={idx} style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(110px, 1fr))', gap: 8 }}>
              {b.items.map((it, i) => (
                <div key={i} style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 8, padding: '8px 10px' }}>
                  <div style={{ fontSize: 11, color: '#64748b' }}>{it.label}</div>
                  <div style={{ fontSize: 17, fontWeight: 800, color: '#0f172a' }}>{it.value}</div>
                </div>
              ))}
            </div>
          );
        }

        if (b.type === 'chart' && b.series && b.series.length > 0) {
          const maxVal = Math.max(1, ...b.series.map((s) => s.value));
          return (
            <div key={idx} style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 10, padding: 10 }}>
              {b.title && <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 8 }}>{b.title}</div>}
              <svg viewBox={`0 0 ${b.series.length * 76} 110`} style={{ width: '100%', maxHeight: 130 }}>
                {b.series.map((s, sIdx) => {
                  const barH = Math.max(6, Math.round((s.value / maxVal) * 68));
                  const x = sIdx * 76 + 16;
                  const y = 82 - barH;
                  return (
                    <g key={s.label}>
                      <rect x={x} y={y} width={44} height={barH} rx={6} fill={s.color || '#4f46e5'} />
                      <text x={x + 22} y={y - 4} textAnchor="middle" fontSize="11" fontWeight="700" fill="#0f172a">
                        {s.value}
                      </text>
                      <text x={x + 22} y={98} textAnchor="middle" fontSize="10" fill="#475569">
                        {s.label}
                      </text>
                    </g>
                  );
                })}
              </svg>
            </div>
          );
        }

        if (b.type === 'table' && b.columns && b.rows) {
          return (
            <div key={idx} style={{ border: '1px solid #e2e8f0', borderRadius: 10, overflowX: 'auto', background: '#fff' }}>
              {b.title && (
                <div style={{ padding: '7px 10px', fontSize: 12, fontWeight: 700, background: '#f8fafc', borderBottom: '1px solid #e2e8f0' }}>
                  {b.title}
                </div>
              )}
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                <thead>
                  <tr style={{ background: '#f8fafc', textAlign: 'left' }}>
                    {b.columns.map((c) => (
                      <th key={c} style={{ padding: '6px 8px', borderBottom: '1px solid #e2e8f0', color: '#475569' }}>{c}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {b.rows.map((r, rIdx) => (
                    <tr key={rIdx} style={{ borderBottom: '1px solid #f1f5f9' }}>
                      {r.map((cell, cIdx) => (
                        <td key={cIdx} style={{ padding: '6px 8px', color: '#0f172a' }}>{cell}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }

        if (b.type === 'form' && b.fields) {
          return (
            <form
              key={idx}
              onSubmit={(e: FormEvent) => {
                e.preventDefault();
                setSubmittedIdx(idx);
                onFormSubmit?.(b.title || 'Form', formState);
              }}
              style={{ background: '#f8fafc', border: '1px solid #c7d2fe', borderRadius: 10, padding: 10, display: 'grid', gap: 6 }}
            >
              {b.title && <div style={{ fontSize: 12, fontWeight: 700, color: '#3730a3' }}>{b.title}</div>}
              {b.fields.map((f) => (
                <input
                  key={f.name}
                  type={f.type || 'text'}
                  placeholder={f.placeholder || f.label}
                  value={formState[f.name] || ''}
                  onChange={(e) => setFormState((prev) => ({ ...prev, [f.name]: e.target.value }))}
                  style={{ padding: '6px 8px', borderRadius: 6, border: '1px solid #cbd5e1', fontSize: 12 }}
                  required
                />
              ))}
              <button
                type="submit"
                disabled={submittedIdx === idx}
                style={{ padding: '6px 12px', borderRadius: 6, border: 'none', background: '#4f46e5', color: '#fff', fontSize: 12, fontWeight: 600, cursor: 'pointer' }}
              >
                {submittedIdx === idx ? 'Submitted' : b.submit_label || 'Submit'}
              </button>
            </form>
          );
        }

        if (b.type === 'action_chips' && b.chips) {
          return (
            <div key={idx} style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
              {b.chips.map((c, cIdx) => (
                <button
                  key={cIdx}
                  type="button"
                  onClick={() => onAction?.(c.message)}
                  style={{
                    padding: '5px 10px',
                    borderRadius: 999,
                    border: '1px solid #c7d2fe',
                    background: '#eef2ff',
                    color: '#3730a3',
                    fontSize: 11,
                    fontWeight: 600,
                    cursor: 'pointer',
                  }}
                >
                  {c.label}
                </button>
              ))}
            </div>
          );
        }

        return null;
      })}
    </div>
  );
}
