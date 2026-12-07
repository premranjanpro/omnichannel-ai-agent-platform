import { CapabilityMatrixItem } from '../autopilotApi';

const MODE_META: Record<CapabilityMatrixItem['mode'], { label: string; bg: string; color: string }> = {
  live_api: { label: 'Live API', bg: '#dcfce7', color: '#166534' },
  knowledge_only: { label: 'Knowledge Only', bg: '#dbeafe', color: '#1e40af' },
  owner_manual: { label: 'Manual', bg: '#fef3c7', color: '#92400e' },
  unavailable: { label: 'Unavailable (Honest Fallback)', bg: '#fee2e2', color: '#991b1b' },
};

export default function CapabilityMatrix({ items }: { items: CapabilityMatrixItem[] }) {
  if (items.length === 0) {
    return (
      <div style={{ fontSize: 12.5, color: '#64748b', padding: 12, background: '#f8fafc', borderRadius: 8 }}>
        No capability matrix yet. Describe your business above so AI can map Live API vs Knowledge-only vs Unavailable capabilities.
      </div>
    );
  }

  return (
    <div style={{ display: 'grid', gap: 8 }}>
      {items.map((item) => {
        const meta = MODE_META[item.mode] || MODE_META.unavailable;
        return (
          <div
            key={item.capability_key}
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'flex-start',
              gap: 10,
              padding: '10px 12px',
              background: '#fff',
              border: '1px solid #e2e8f0',
              borderRadius: 8,
            }}
          >
            <div style={{ display: 'grid', gap: 3 }}>
              <div style={{ fontWeight: 600, fontSize: 13 }}>{item.title || item.capability_key}</div>
              {item.backing.length > 0 && (
                <div style={{ fontSize: 11.5, color: '#475569' }}>
                  Backed by: <code>{item.backing.join(', ')}</code>
                </div>
              )}
              {item.missing.length > 0 && (
                <div style={{ fontSize: 11.5, color: '#b45309' }}>
                  Missing: {item.missing.join(', ')}
                </div>
              )}
            </div>
            <div style={{ display: 'grid', justifyItems: 'end', gap: 4 }}>
              <span
                style={{
                  fontSize: 11,
                  fontWeight: 600,
                  padding: '2px 8px',
                  borderRadius: 999,
                  background: meta.bg,
                  color: meta.color,
                  whiteSpace: 'nowrap',
                }}
              >
                {meta.label}
              </span>
              <span style={{ fontSize: 10.5, color: '#64748b' }}>
                Confidence: {Math.round((item.confidence || 0) * 100)}%
              </span>
            </div>
          </div>
        );
      })}
    </div>
  );
}
