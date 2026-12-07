import { useEffect, useState } from 'react';
import { apiRequest } from './api';

interface FeedbackAnalyticsData {
  total_responses: number;
  dismissed_count: number;
  average_rating: number | null;
  distribution: Record<string, number>;
  sentiment: { positive: number; neutral: number; negative: number };
  top_tags: { tag: string; count: number }[];
  per_agent: { agent_id: string; agent_name: string; responses: number; average_rating: number }[];
  recent_low_ratings: {
    conversation_id: string;
    external_user_id: string | null;
    rating: number;
    selected_tags: string[];
    comment: string;
    topic_label: string;
    summary: string;
    created_at: string;
  }[];
}

export default function FeedbackAnalyticsCard({
  token,
  onOpenInbox,
}: {
  token: string;
  onOpenInbox?: () => void;
}) {
  const [data, setData] = useState<FeedbackAnalyticsData | null>(null);

  useEffect(() => {
    void apiRequest<FeedbackAnalyticsData>('/api/v1/feedback/analytics', {}, token)
      .then(setData)
      .catch(() => setData(null));
  }, [token]);

  if (!data) return null;

  return (
    <div className="card" style={{ marginBottom: 16 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12, gap: 10 }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 16 }}>Customer Ratings &amp; Contextual Feedback</h3>
          <div style={{ fontSize: 12, color: '#64748b' }}>
            Smart non-irritating post-chat ratings across all agents &amp; returning sessions
          </div>
        </div>
        {onOpenInbox && (
          <button className="btn" onClick={onOpenInbox} style={{ fontSize: 12 }}>
            View Session Logs →
          </button>
        )}
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: 12 }}>
        <div style={{ padding: 12, borderRadius: 10, background: '#fffbeb', border: '1px solid #fde68a' }}>
          <div style={{ fontSize: 11, fontWeight: 700, color: '#92400e', textTransform: 'uppercase' }}>
            Average Rating
          </div>
          <div style={{ fontSize: 26, fontWeight: 800, color: '#b45309', marginTop: 4 }}>
            {data.average_rating !== null ? `★ ${data.average_rating.toFixed(1)} / 5` : 'No ratings yet'}
          </div>
          <div style={{ fontSize: 11, color: '#92400e', marginTop: 2 }}>
            {data.total_responses} submitted • {data.dismissed_count} skipped
          </div>
        </div>

        <div style={{ padding: 12, borderRadius: 10, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
          <div style={{ fontSize: 11, fontWeight: 700, color: '#475569', textTransform: 'uppercase' }}>
            Sentiment Split
          </div>
          <div style={{ display: 'flex', gap: 10, marginTop: 8, fontSize: 13, fontWeight: 700 }}>
            <span style={{ color: '#15803d' }}>😊 {data.sentiment.positive}</span>
            <span style={{ color: '#b45309' }}>😐 {data.sentiment.neutral}</span>
            <span style={{ color: '#dc2626' }}>😟 {data.sentiment.negative}</span>
          </div>
          <div style={{ fontSize: 11, color: '#64748b', marginTop: 4 }}>
            4–5★ Positive • 3★ Neutral • 1–2★ Needs Attention
          </div>
        </div>

        <div style={{ padding: 12, borderRadius: 10, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
          <div style={{ fontSize: 11, fontWeight: 700, color: '#475569', textTransform: 'uppercase' }}>
            Top Feedback Themes
          </div>
          {data.top_tags.length === 0 ? (
            <div style={{ fontSize: 12, color: '#94a3b8', marginTop: 6 }}>No tags recorded yet</div>
          ) : (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 6 }}>
              {data.top_tags.slice(0, 5).map((t) => (
                <span
                  key={t.tag}
                  style={{
                    fontSize: 11,
                    padding: '2px 8px',
                    borderRadius: 999,
                    background: '#eef2ff',
                    color: '#3730a3',
                    fontWeight: 600,
                  }}
                >
                  {t.tag} ({t.count})
                </span>
              ))}
            </div>
          )}
        </div>

        <div style={{ padding: 12, borderRadius: 10, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
          <div style={{ fontSize: 11, fontWeight: 700, color: '#475569', textTransform: 'uppercase' }}>
            Agent Ratings
          </div>
          {data.per_agent.length === 0 ? (
            <div style={{ fontSize: 12, color: '#94a3b8', marginTop: 6 }}>Waiting for first rated chat</div>
          ) : (
            <div style={{ display: 'grid', gap: 4, marginTop: 6, fontSize: 12 }}>
              {data.per_agent.slice(0, 3).map((a) => (
                <div key={a.agent_id} style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: 130 }}>
                    {a.agent_name}
                  </span>
                  <strong style={{ color: '#b45309' }}>★ {a.average_rating.toFixed(1)}</strong>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {data.recent_low_ratings.length > 0 && (
        <div style={{ marginTop: 12, padding: 10, borderRadius: 8, background: '#fef2f2', border: '1px solid #fecaca' }}>
          <div style={{ fontSize: 12, fontWeight: 700, color: '#991b1b', marginBottom: 4 }}>
            Low Ratings Needing Review ({data.recent_low_ratings.length})
          </div>
          <div style={{ display: 'grid', gap: 4 }}>
            {data.recent_low_ratings.slice(0, 3).map((lr) => (
              <div key={lr.conversation_id} style={{ fontSize: 12, color: '#7f1d1d', display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                <span>
                  <strong>★ {lr.rating}</strong> — {lr.summary || lr.topic_label}
                  {lr.comment ? ` ("${lr.comment}")` : ''}
                </span>
                <span style={{ fontSize: 11, opacity: 0.8 }}>{lr.external_user_id || 'Guest'}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
