import { useState } from 'react';

export interface FeedbackPrompt {
  conversation_id: string;
  question: string;
  chips: string[];
  topic_label: string;
  language: string;
  trigger_reason: string;
}

interface FeedbackCardProps {
  prompt: FeedbackPrompt;
  brandColor: string;
  onSubmit: (payload: {
    rating: number;
    selected_tags: string[];
    comment: string;
  }) => Promise<void>;
  onDismiss: () => Promise<void>;
}

const STAR_LABELS: Record<number, string> = {
  1: 'Poor',
  2: 'Needs work',
  3: 'Okay',
  4: 'Good',
  5: 'Great!',
};

export default function FeedbackCard({
  prompt,
  brandColor,
  onSubmit,
  onDismiss,
}: FeedbackCardProps) {
  const [rating, setRating] = useState<number>(0);
  const [hoverRating, setHoverRating] = useState<number>(0);
  const [selectedTags, setSelectedTags] = useState<string[]>([]);
  const [comment, setComment] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const activeStar = hoverRating || rating;

  function toggleTag(tag: string) {
    setSelectedTags((prev) =>
      prev.includes(tag) ? prev.filter((t) => t !== tag) : [...prev, tag]
    );
  }

  async function handleSubmit() {
    if (rating < 1 || submitting) return;
    setSubmitting(true);
    try {
      await onSubmit({ rating, selected_tags: selectedTags, comment });
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      className="msg-animate"
      style={{
        maxWidth: 460,
        margin: '6px 0 16px',
        padding: '14px 16px',
        borderRadius: 14,
        background: '#ffffff',
        border: '1px solid #e2e8f0',
        boxShadow: '0 4px 14px rgba(15, 23, 42, 0.06)',
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 10 }}>
        <div>
          <div style={{ fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.4, color: brandColor }}>
            Quick Feedback
          </div>
          <div style={{ fontSize: 14, fontWeight: 600, color: '#0f172a', marginTop: 2 }}>
            {prompt.question}
          </div>
        </div>
        <button
          type="button"
          onClick={() => void onDismiss()}
          style={{
            background: 'none',
            border: 'none',
            color: '#94a3b8',
            fontSize: 12,
            cursor: 'pointer',
            padding: '2px 4px',
            whiteSpace: 'nowrap',
          }}
        >
          Not now
        </button>
      </div>

      {/* 1-5 Star Selector */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 10 }}>
        {[1, 2, 3, 4, 5].map((star) => (
          <button
            key={star}
            type="button"
            aria-label={`Rate ${star} stars`}
            onMouseEnter={() => setHoverRating(star)}
            onMouseLeave={() => setHoverRating(0)}
            onClick={() => setRating(star)}
            style={{
              background: 'none',
              border: 'none',
              cursor: 'pointer',
              fontSize: 26,
              lineHeight: 1,
              padding: '2px 3px',
              color: star <= activeStar ? '#f59e0b' : '#cbd5e1',
              transition: 'transform 0.12s ease, color 0.12s ease',
              transform: star <= activeStar ? 'scale(1.1)' : 'scale(1)',
            }}
          >
            ★
          </button>
        ))}
        {activeStar > 0 && (
          <span style={{ fontSize: 12, fontWeight: 600, color: '#475569', marginLeft: 4 }}>
            {STAR_LABELS[activeStar]}
          </span>
        )}
      </div>

      {/* Contextual 1-tap quick chips */}
      {prompt.chips.length > 0 && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 10 }}>
          {prompt.chips.map((chip) => {
            const active = selectedTags.includes(chip);
            return (
              <button
                key={chip}
                type="button"
                onClick={() => toggleTag(chip)}
                style={{
                  fontSize: 12,
                  padding: '5px 11px',
                  borderRadius: 999,
                  border: `1px solid ${active ? brandColor : '#cbd5e1'}`,
                  background: active ? `${brandColor}14` : '#f8fafc',
                  color: active ? brandColor : '#334155',
                  fontWeight: active ? 600 : 500,
                  cursor: 'pointer',
                }}
              >
                {active ? '✓ ' : ''}
                {chip}
              </button>
            );
          })}
        </div>
      )}

      {/* Optional note + submit appears smoothly once a star is picked */}
      {rating > 0 && (
        <div style={{ marginTop: 10, display: 'grid', gap: 8 }}>
          <input
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="Anything else you'd like to share? (optional)"
            style={{
              width: '100%',
              boxSizing: 'border-box',
              padding: '8px 11px',
              borderRadius: 8,
              border: '1px solid #cbd5e1',
              fontSize: 13,
            }}
          />
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <button
              type="button"
              onClick={() => void onDismiss()}
              style={{
                padding: '6px 12px',
                borderRadius: 8,
                border: '1px solid #e2e8f0',
                background: '#fff',
                color: '#64748b',
                fontSize: 12,
                cursor: 'pointer',
              }}
            >
              Skip
            </button>
            <button
              type="button"
              disabled={submitting}
              onClick={() => void handleSubmit()}
              style={{
                padding: '6px 14px',
                borderRadius: 8,
                border: 'none',
                background: brandColor,
                color: '#fff',
                fontSize: 12,
                fontWeight: 600,
                cursor: 'pointer',
              }}
            >
              {submitting ? 'Sending...' : 'Send Feedback'}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
