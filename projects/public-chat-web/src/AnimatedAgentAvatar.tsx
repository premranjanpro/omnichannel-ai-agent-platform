export default function AnimatedAgentAvatar({
  brandColor,
  size = 76,
  active = true,
}: {
  brandColor: string;
  size?: number;
  active?: boolean;
}) {
  return (
    <div style={{ position: 'relative', width: size, height: size, margin: '0 auto' }}>
      {active && (
        <span
          className="agent-pulse-ring"
          style={{ border: `2px solid ${brandColor}` }}
        />
      )}
      <div
        className="agent-float"
        style={{
          width: size,
          height: size,
          borderRadius: '999px',
          background: `linear-gradient(135deg, ${brandColor}, #0ea5e9)`,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          boxShadow: `0 12px 26px ${brandColor}44`,
          color: '#ffffff',
        }}
      >
        <svg
          width={Math.round(size * 0.56)}
          height={Math.round(size * 0.56)}
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <rect x="3" y="8" width="18" height="11" rx="4" />
          <path d="M12 2v4" />
          <circle cx="12" cy="2" r="1" fill="currentColor" />
          <circle cx="9" cy="13" r="1.2" fill="currentColor" />
          <circle cx="15" cy="13" r="1.2" fill="currentColor" />
          <path d="M9.5 16.5c1.5 1 3.5 1 5 0" />
        </svg>
      </div>
    </div>
  );
}
