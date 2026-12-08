import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import AnimatedAgentAvatar from './AnimatedAgentAvatar';
import CallModal from './CallModal';
import CheckoutView from './CheckoutView';
import FeedbackCard, { FeedbackPrompt } from './FeedbackCard';
import FormattedMessage from './FormattedMessage';
import RichChatBlocks, { UiBlock } from './RichChatBlocks';

interface PastSessionSummary {
  conversation_id: string;
  session_number: number;
  session_summary: string;
  message_count: number;
  feedback?: {
    rating: number | null;
    selected_tags: string[];
    comment: string;
  } | null;
  created_at: string;
}

interface Citation {
  filename: string;
  page_number: number;
  score: number;
  excerpt: string;
}

interface UICard {
  type: 'calendar_event' | 'payment_link' | 'quotation' | 'invoice';
  title: string;
  status: string;
  event_id?: string;
  link?: string;
  pdf_url?: string;
}

interface ChatItem {
  id?: string;
  role: 'user' | 'assistant';
  text: string;
  provider?: string;
  reply_to_message_id?: string | null;
  citations?: Citation[];
  ui_cards?: UICard[];
  ui_blocks?: UiBlock[];
}

interface CampaignBanner {
  short_code: string;
  title: string;
  campaign_type: string;
  promo_headline: string;
  promo_cta_label: string;
  play_store_url?: string;
  app_store_url?: string;
  catalog_item?: {
    id: string;
    sku_code: string;
    title: string;
    base_price_minor: number;
    currency: string;
    summary: string;
  } | null;
}

interface AgentMeta {
  public_slug: string;
  name: string;
  industry: string;
  tenant_name: string;
  default_public_role?: string;
  default_public_role_name?: string;
  quick_replies?: string[];
  brand_color?: string;
  brand_logo_url?: string;
}

const API_BASE =
  (import.meta as unknown as { env: Record<string, string> }).env?.VITE_API_BASE_URL ||
  'http://localhost:8000';

function getSlugFromLocation(): string | null {
  const parts = window.location.pathname.split('/').filter(Boolean);
  if (parts[0] === 'chat' && parts[1]) return parts[1];
  const params = new URLSearchParams(window.location.search);
  return params.get('agent');
}

export default function App() {
  const payMatch = window.location.pathname.match(/^\/pay\/([a-zA-Z0-9_-]+)/);
  if (payMatch) {
    return <CheckoutView shortCode={payMatch[1]} />;
  }

  const [publicSlug, setPublicSlug] = useState<string>(() => getSlugFromLocation() || 'demo-agent');
  const sessionId = useMemo(() => {
    const key = `pub_sess_${publicSlug}`;
    const existing = localStorage.getItem(key);
    if (existing) return existing;
    const created = `sess_${Math.random().toString(36).slice(2, 11)}`;
    localStorage.setItem(key, created);
    return created;
  }, [publicSlug]);

  const [agent, setAgent] = useState<AgentMeta | null>(null);
  const [campaignBanner, setCampaignBanner] = useState<CampaignBanner | null>(null);
  const [error, setError] = useState<string>('');
  const [messages, setMessages] = useState<ChatItem[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [replyTo, setReplyTo] = useState<ChatItem | null>(null);
  const [hasMoreHistory, setHasMoreHistory] = useState(false);
  const [nextBeforeId, setNextBeforeId] = useState<string | null>(null);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const chatScrollRef = useRef<HTMLElement | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const skipNextAutoScrollRef = useRef(false);

  useEffect(() => {
    const campCode = new URLSearchParams(window.location.search).get('campaign');
    if (!campCode) return;
    fetch(`${API_BASE}/api/v1/public/campaigns/${encodeURIComponent(campCode)}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data && data.short_code) setCampaignBanner(data as CampaignBanner);
      })
      .catch(() => {});
  }, []);

  // First-time Mobile + OTP OR Password Login state
  const [authMethod, setAuthMethod] = useState<'otp' | 'password'>('otp');
  const [customerPassword, setCustomerPassword] = useState('');
  const [customerName, setCustomerName] = useState<string>(
    () => localStorage.getItem(`cust_name_${publicSlug}`) || ''
  );
  const [customerRoleName, setCustomerRoleName] = useState<string>(
    () => localStorage.getItem(`cust_role_${publicSlug}`) || ''
  );
  const [identifier, setIdentifier] = useState('');
  const [otpCode, setOtpCode] = useState('1234');
  const [otpSent, setOtpSent] = useState(false);
  const [otpNote, setOtpNote] = useState('');
  const [showCallModal, setShowCallModal] = useState(false);

  // Smart non-irritating feedback + returning customer session history
  const [feedbackPrompt, setFeedbackPrompt] = useState<FeedbackPrompt | null>(null);
  const [feedbackThanks, setFeedbackThanks] = useState<string>('');
  const [pastSessions, setPastSessions] = useState<PastSessionSummary[]>([]);
  const [showHistoryDrawer, setShowHistoryDrawer] = useState(false);
  const [customerToken, setCustomerToken] = useState<string | null>(() =>
    localStorage.getItem(`cust_tok_${publicSlug}`)
  );
  const [verifiedId, setVerifiedId] = useState<string | null>(() =>
    localStorage.getItem(`cust_id_${publicSlug}`)
  );

  useEffect(() => {
    const explicit = getSlugFromLocation();
    if (!explicit) {
      fetch(`${API_BASE}/api/v1/public/resolve-host?host=${encodeURIComponent(window.location.hostname)}`)
        .then((r) => (r.ok ? r.json() : null))
        .then((resolved) => {
          if (resolved?.public_slug) setPublicSlug(resolved.public_slug);
        })
        .catch(() => undefined);
    }
  }, []);

  useEffect(() => {
    setError('');
    fetch(`${API_BASE}/api/v1/public/agents/${encodeURIComponent(publicSlug)}`)
      .then(async (res) => {
        if (!res.ok) throw new Error('Public agent not found or unavailable');
        return res.json();
      })
      .then((data: AgentMeta) => setAgent(data))
      .catch((err: Error) => setError(err.message));
  }, [publicSlug]);

  useEffect(() => {
    if (!customerToken || !publicSlug) return;
    fetch(
      `${API_BASE}/api/v1/public/chat/${encodeURIComponent(publicSlug)}/history?limit=20&session_id=${encodeURIComponent(sessionId)}`,
      { headers: { Authorization: `Bearer ${customerToken}` } },
    )
      .then((r) => (r.ok ? r.json() : null))
      .then((hist) => {
        if (!hist) return;
        if (hist.conversation_id) setConversationId(hist.conversation_id);
        if (Array.isArray(hist.messages) && hist.messages.length > 0) {
          setMessages(hist.messages);
          setHasMoreHistory(Boolean(hist.has_more));
          setNextBeforeId(hist.next_before_id || null);
          setTimeout(() => {
            if (chatScrollRef.current) {
              chatScrollRef.current.scrollTop = chatScrollRef.current.scrollHeight;
            }
          }, 50);
        }
      })
      .catch(() => {});
  }, [customerToken, publicSlug, sessionId]);

  const loadOlderMessages = useCallback(async () => {
    if (!customerToken || !hasMoreHistory || !nextBeforeId || loadingOlder) return;
    const container = chatScrollRef.current;
    const prevScrollHeight = container ? container.scrollHeight : 0;
    setLoadingOlder(true);
    try {
      const res = await fetch(
        `${API_BASE}/api/v1/public/chat/${encodeURIComponent(publicSlug)}/history?limit=20&before_id=${encodeURIComponent(nextBeforeId)}&session_id=${encodeURIComponent(sessionId)}`,
        { headers: { Authorization: `Bearer ${customerToken}` } },
      );
      if (!res.ok) return;
      const hist = await res.json();
      if (Array.isArray(hist.messages) && hist.messages.length > 0) {
        skipNextAutoScrollRef.current = true;
        setMessages((prev) => {
          const seen = new Set(prev.map((m) => m.id).filter(Boolean));
          const older = (hist.messages as ChatItem[]).filter((m) => !m.id || !seen.has(m.id));
          return [...older, ...prev];
        });
        setHasMoreHistory(Boolean(hist.has_more));
        setNextBeforeId(hist.next_before_id || null);
        requestAnimationFrame(() => {
          if (container) {
            container.scrollTop = container.scrollHeight - prevScrollHeight;
          }
        });
      } else {
        setHasMoreHistory(false);
      }
    } finally {
      setLoadingOlder(false);
    }
  }, [customerToken, hasMoreHistory, nextBeforeId, loadingOlder, publicSlug, sessionId]);

  function upsertMessageById(prev: ChatItem[], incoming: ChatItem): ChatItem[] {
    if (incoming.id) {
      const existingIdx = prev.findIndex((m) => m.id === incoming.id);
      if (existingIdx !== -1) {
        const next = [...prev];
        next[existingIdx] = {
          ...prev[existingIdx],
          ...incoming,
          citations: incoming.citations?.length ? incoming.citations : prev[existingIdx].citations,
          ui_cards: incoming.ui_cards?.length ? incoming.ui_cards : prev[existingIdx].ui_cards,
          ui_blocks: incoming.ui_blocks?.length ? incoming.ui_blocks : prev[existingIdx].ui_blocks,
        };
        return next;
      }
    }
    return [...prev, incoming];
  }

  useEffect(() => {
    if (skipNextAutoScrollRef.current) {
      skipNextAutoScrollRef.current = false;
      return;
    }
    const raf = requestAnimationFrame(() => {
      const el = chatScrollRef.current;
      if (el) {
        el.scrollTop = el.scrollHeight;
      }
      messagesEndRef.current?.scrollIntoView({ block: 'end' });
    });
    return () => cancelAnimationFrame(raf);
  }, [messages, loading, feedbackPrompt, feedbackThanks]);

  useEffect(() => {
    if (!customerToken) return;
    const wsUrl =
      API_BASE.replace(/^http/, 'ws') +
      `/ws/public/${encodeURIComponent(publicSlug)}?session_id=${encodeURIComponent(sessionId)}`;
    const ws = new WebSocket(wsUrl);
    ws.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data);
        if (data.event === 'new_message' && data.message) {
          setMessages((prev) => {
            if (prev.some((m) => m.id && m.id === data.message.id)) return prev;
            return upsertMessageById(prev, {
              id: data.message.id,
              role: data.message.role === 'user' ? 'user' : 'assistant',
              text: data.message.content,
              citations: data.message.citations || [],
            });
          });
        }
      } catch {
        // ignore malformed websocket event
      }
    };
    return () => ws.close();
  }, [publicSlug, sessionId, customerToken]);

  async function sendMessageText(userText: string) {
    if (!userText.trim() || loading) return;
    setLoading(true);
    // Quietly hide any open feedback card if the user continues chatting
    setFeedbackPrompt(null);
    const replyTargetId = replyTo?.id || null;
    setMessages((prev) => [...prev, { role: 'user', text: userText, reply_to_message_id: replyTargetId }]);
    setReplyTo(null);
    const controller = new AbortController();
    const timeoutId = window.setTimeout(() => controller.abort(), 45000);
    try {
      const headers: Record<string, string> = { 'Content-Type': 'application/json' };
      if (customerToken) headers.Authorization = `Bearer ${customerToken}`;

      const res = await fetch(`${API_BASE}/api/v1/public/chat/${encodeURIComponent(publicSlug)}`, {
        method: 'POST',
        headers,
        signal: controller.signal,
        body: JSON.stringify({
          message: userText,
          session_id: sessionId,
          conversation_id: conversationId,
          reply_to_message_id: replyTargetId,
          campaign_code: campaignBanner?.short_code || new URLSearchParams(window.location.search).get('campaign') || undefined,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Chat failed');
      setConversationId(data.conversation_id);
      setMessages((prev) =>
        upsertMessageById(prev, {
          id: data.message_id,
          role: 'assistant',
          text: data.reply,
          citations: data.citations || [],
          ui_cards: data.ui_cards || [],
          ui_blocks: data.ui_blocks || [],
        })
      );
      if (data.feedback_prompt) {
        setFeedbackPrompt(data.feedback_prompt);
        setFeedbackThanks('');
      }
      void loadCustomerSessions();
    } catch (err) {
      const msg = (err as Error).name === 'AbortError'
        ? 'Request timed out (45s). Please retry.'
        : (err as Error).message;
      setMessages((prev) => [...prev, { role: 'assistant', text: `Error: ${msg}` }]);
    } finally {
      window.clearTimeout(timeoutId);
      setLoading(false);
    }
  }

  const loadCustomerSessions = useCallback(async () => {
    if (!customerToken) return;
    try {
      const res = await fetch(
        `${API_BASE}/api/v1/public/chat/${encodeURIComponent(publicSlug)}/sessions?session_id=${encodeURIComponent(sessionId)}`,
        { headers: { Authorization: `Bearer ${customerToken}` } }
      );
      if (res.ok) {
        const data = await res.json();
        setPastSessions(data.sessions || []);
      }
    } catch {
      // non-blocking
    }
  }, [customerToken, publicSlug, sessionId]);

  useEffect(() => {
    void loadCustomerSessions();
  }, [loadCustomerSessions]);

  // Graceful idle trigger (75s after a resolved >=2-turn chat) — asks backend once
  useEffect(() => {
    if (!customerToken || !conversationId || feedbackPrompt || feedbackThanks || loading) return;
    const userCount = messages.filter((m) => m.role === 'user').length;
    if (userCount < 2) return;
    const timer = window.setTimeout(async () => {
      try {
        const res = await fetch(
          `${API_BASE}/api/v1/public/chat/${encodeURIComponent(publicSlug)}/feedback-prompt?conversation_id=${encodeURIComponent(conversationId)}&session_id=${encodeURIComponent(sessionId)}`,
          { headers: { Authorization: `Bearer ${customerToken}` } }
        );
        if (res.ok) {
          const data = await res.json();
          if (data.feedback_prompt) setFeedbackPrompt(data.feedback_prompt);
        }
      } catch {
        // silent
      }
    }, 75000);
    return () => window.clearTimeout(timer);
  }, [customerToken, conversationId, messages, feedbackPrompt, feedbackThanks, loading, publicSlug, sessionId]);

  async function handleStartNewSession() {
    if (!customerToken) return;
    try {
      const res = await fetch(
        `${API_BASE}/api/v1/public/chat/${encodeURIComponent(publicSlug)}/sessions/new`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${customerToken}`,
          },
          body: JSON.stringify({ session_id: sessionId }),
        }
      );
      if (res.ok) {
        const data = await res.json();
        setConversationId(data.conversation_id);
        setMessages([]);
        setFeedbackPrompt(null);
        setFeedbackThanks('');
        setHasMoreHistory(false);
        setNextBeforeId(null);
        setShowHistoryDrawer(false);
        void loadCustomerSessions();
      }
    } catch {
      // ignore
    }
  }

  async function handleOpenPastSession(targetConvId: string) {
    if (!customerToken) return;
    try {
      const res = await fetch(
        `${API_BASE}/api/v1/public/chat/${encodeURIComponent(publicSlug)}/history?limit=40&session_id=${encodeURIComponent(sessionId)}&conversation_id=${encodeURIComponent(targetConvId)}`,
        { headers: { Authorization: `Bearer ${customerToken}` } }
      );
      if (res.ok) {
        const data = await res.json();
        setConversationId(data.conversation_id);
        setMessages(data.messages || []);
        setHasMoreHistory(Boolean(data.has_more));
        setNextBeforeId(data.next_before_id || null);
        setFeedbackPrompt(null);
        setFeedbackThanks('');
        setShowHistoryDrawer(false);
      }
    } catch {
      // ignore
    }
  }

  async function handleFeedbackSubmit(payload: {
    rating: number;
    selected_tags: string[];
    comment: string;
  }) {
    if (!feedbackPrompt) return;
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (customerToken) headers.Authorization = `Bearer ${customerToken}`;
    await fetch(`${API_BASE}/api/v1/public/chat/${encodeURIComponent(publicSlug)}/feedback`, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        conversation_id: feedbackPrompt.conversation_id,
        session_id: sessionId,
        rating: payload.rating,
        selected_tags: payload.selected_tags,
        comment: payload.comment,
        dismissed: false,
        prompt_question: feedbackPrompt.question,
        topic_label: feedbackPrompt.topic_label,
      }),
    });
    setFeedbackPrompt(null);
    setFeedbackThanks(`Thanks for your ${payload.rating}★ feedback!`);
    void loadCustomerSessions();
  }

  async function handleFeedbackDismiss() {
    if (!feedbackPrompt) return;
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (customerToken) headers.Authorization = `Bearer ${customerToken}`;
    await fetch(`${API_BASE}/api/v1/public/chat/${encodeURIComponent(publicSlug)}/feedback`, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        conversation_id: feedbackPrompt.conversation_id,
        session_id: sessionId,
        dismissed: true,
        prompt_question: feedbackPrompt.question,
        topic_label: feedbackPrompt.topic_label,
      }),
    });
    setFeedbackPrompt(null);
  }

  async function handleSend(e: FormEvent) {
    e.preventDefault();
    const userText = input.trim();
    if (!userText) return;
    setInput('');
    await sendMessageText(userText);
  }

  async function handleSendOtp(e: FormEvent) {
    e.preventDefault();
    setOtpNote('');
    const res = await fetch(`${API_BASE}/api/v1/public/auth/${encodeURIComponent(publicSlug)}/send-otp`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ identifier }),
    });
    const data = await res.json();
    if (res.ok) {
      setOtpSent(true);
      setOtpCode('1234');
      setOtpNote(`OTP sent to ${identifier}! Use Demo OTP: 1234${data.dev_otp ? ` (or ${data.dev_otp})` : ''}`);
    } else {
      setOtpNote(data.detail || 'Failed to send OTP');
    }
  }

  async function handleVerifyOtp(e: FormEvent) {
    e.preventDefault();
    setOtpNote('');
    const res = await fetch(`${API_BASE}/api/v1/public/auth/${encodeURIComponent(publicSlug)}/verify-otp`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ identifier, otp: otpCode, name: customerName }),
    });
    const data = await res.json();
    if (res.ok) {
      const resolvedName = data.customer_name || customerName || data.verified_identifier;
      const resolvedRoleLabel = data.role_display_name || data.audience_role || '';
      localStorage.setItem(`cust_tok_${publicSlug}`, data.customer_token);
      localStorage.setItem(`cust_id_${publicSlug}`, data.verified_identifier);
      localStorage.setItem(`cust_name_${publicSlug}`, resolvedName);
      if (resolvedRoleLabel) localStorage.setItem(`cust_role_${publicSlug}`, resolvedRoleLabel);
      setCustomerToken(data.customer_token);
      setVerifiedId(data.verified_identifier);
      setCustomerName(resolvedName);
      setCustomerRoleName(resolvedRoleLabel);
      setOtpNote('');
    } else {
      setOtpNote(data.detail || 'Invalid OTP');
    }
  }

  async function handlePasswordLogin(e: FormEvent) {
    e.preventDefault();
    setOtpNote('');
    const res = await fetch(`${API_BASE}/api/v1/public/auth/${encodeURIComponent(publicSlug)}/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ identifier, password: customerPassword }),
    });
    const data = await res.json();
    if (res.ok) {
      const resolvedName = data.customer_name || data.verified_identifier;
      const resolvedRoleLabel = data.role_display_name || data.audience_role || '';
      localStorage.setItem(`cust_tok_${publicSlug}`, data.customer_token);
      localStorage.setItem(`cust_id_${publicSlug}`, data.verified_identifier);
      localStorage.setItem(`cust_name_${publicSlug}`, resolvedName);
      if (resolvedRoleLabel) localStorage.setItem(`cust_role_${publicSlug}`, resolvedRoleLabel);
      setCustomerToken(data.customer_token);
      setVerifiedId(data.verified_identifier);
      setCustomerName(resolvedName);
      setCustomerRoleName(resolvedRoleLabel);
      setCustomerPassword('');
      setOtpNote('');
    } else {
      setOtpNote(data.detail || 'Invalid credentials');
    }
  }

  function handleLogout() {
    localStorage.removeItem(`cust_tok_${publicSlug}`);
    localStorage.removeItem(`cust_id_${publicSlug}`);
    localStorage.removeItem(`cust_name_${publicSlug}`);
    localStorage.removeItem(`cust_role_${publicSlug}`);
    setCustomerToken(null);
    setVerifiedId(null);
    setCustomerRoleName('');
    setOtpSent(false);
    setMessages([]);
    setConversationId(null);
  }

  const brandColor = agent?.brand_color || '#4f46e5';
  const tenantDisplayName = agent?.tenant_name || 'AgentOS Workspace';
  const tenantInitial = tenantDisplayName.slice(0, 1).toUpperCase();
  const userDisplay = customerName || verifiedId || 'Guest';
  const userInitial = userDisplay.slice(0, 1).toUpperCase();

  // NOT LOGGED IN: Fancy Animated Tenant Branding + Mobile OTP (1234) Login Gate
  if (!customerToken) {
    return (
      <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 20 }}>
        <div className="glass-login-card">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 10, marginBottom: 18 }}>
            {agent?.brand_logo_url ? (
              <img src={agent.brand_logo_url} alt={tenantDisplayName} style={{ width: 42, height: 42, borderRadius: 12, objectFit: 'cover', boxShadow: '0 4px 12px rgba(0,0,0,0.1)' }} />
            ) : (
              <div style={{ width: 42, height: 42, borderRadius: 12, background: brandColor, color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800, fontSize: 18 }}>
                {tenantInitial}
              </div>
            )}
            <div>
              <div style={{ fontWeight: 800, fontSize: 18, color: '#0f172a' }}>{tenantDisplayName}</div>
              <div style={{ fontSize: 12, color: '#64748b' }}>AI Support &amp; Voice Portal</div>
            </div>
          </div>

          <div style={{ margin: '10px 0 18px', textAlign: 'center' }}>
            <AnimatedAgentAvatar brandColor={brandColor} size={84} active />
            <div style={{ fontWeight: 700, fontSize: 16, marginTop: 12 }}>
              {agent ? agent.name : 'AI Assistant'}
            </div>
            <div style={{ fontSize: 12, color: '#64748b' }}>
              Sign in with your mobile number to start chatting or calling
            </div>
          </div>

          {error && (
            <div style={{ padding: 10, borderRadius: 10, background: '#fef2f2', color: '#b91c1c', fontSize: 13, marginBottom: 12 }}>
              {error}
            </div>
          )}

          <div style={{ display: 'flex', gap: 6, marginBottom: 12 }}>
            <button
              type="button"
              onClick={() => { setAuthMethod('otp'); setOtpNote(''); }}
              style={{ flex: 1, padding: 8, borderRadius: 8, border: '1px solid #cbd5e1', background: authMethod === 'otp' ? brandColor : '#fff', color: authMethod === 'otp' ? '#fff' : '#334155', fontWeight: 600, fontSize: 12, cursor: 'pointer' }}
            >
              Mobile / OTP ({agent?.default_public_role_name || 'Customer'})
            </button>
            <button
              type="button"
              onClick={() => { setAuthMethod('password'); setOtpNote(''); }}
              style={{ flex: 1, padding: 8, borderRadius: 8, border: '1px solid #cbd5e1', background: authMethod === 'password' ? brandColor : '#fff', color: authMethod === 'password' ? '#fff' : '#334155', fontWeight: 600, fontSize: 12, cursor: 'pointer' }}
            >
              Account Password Login
            </button>
          </div>

          {authMethod === 'password' ? (
            <form onSubmit={handlePasswordLogin} style={{ display: 'grid', gap: 10 }}>
              <input
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder="Mobile Number or Email"
                required
                style={{ padding: '11px 13px', borderRadius: 10, border: '1px solid #cbd5e1', fontSize: 14 }}
              />
              <input
                type="password"
                value={customerPassword}
                onChange={(e) => setCustomerPassword(e.target.value)}
                placeholder="Password"
                required
                style={{ padding: '11px 13px', borderRadius: 10, border: '1px solid #cbd5e1', fontSize: 14 }}
              />
              <button
                type="submit"
                disabled={Boolean(error)}
                style={{ padding: 12, borderRadius: 10, border: 'none', background: brandColor, color: '#fff', fontWeight: 700, cursor: 'pointer', fontSize: 14 }}
              >
                Sign In with Role
              </button>
            </form>
          ) : !otpSent ? (
            <form onSubmit={handleSendOtp} style={{ display: 'grid', gap: 10 }}>
              <input
                value={customerName}
                onChange={(e) => setCustomerName(e.target.value)}
                placeholder="Your Name (e.g. Aarav)"
                style={{ padding: '11px 13px', borderRadius: 10, border: '1px solid #cbd5e1', fontSize: 14 }}
              />
              <input
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder="Mobile Number (e.g. +919876543210)"
                required
                style={{ padding: '11px 13px', borderRadius: 10, border: '1px solid #cbd5e1', fontSize: 14 }}
              />
              <button
                type="submit"
                disabled={Boolean(error)}
                style={{ padding: 12, borderRadius: 10, border: 'none', background: brandColor, color: '#fff', fontWeight: 700, cursor: 'pointer', fontSize: 14 }}
              >
                Send OTP (Demo: 1234)
              </button>
            </form>
          ) : (
            <form onSubmit={handleVerifyOtp} style={{ display: 'grid', gap: 10 }}>
              <input
                value={otpCode}
                onChange={(e) => setOtpCode(e.target.value)}
                placeholder="Enter OTP (1234)"
                required
                style={{ padding: '11px 13px', borderRadius: 10, border: '1px solid #cbd5e1', fontSize: 16, letterSpacing: 4, textAlign: 'center', fontWeight: 700 }}
              />
              <button
                type="submit"
                style={{ padding: 12, borderRadius: 10, border: 'none', background: '#16a34a', color: '#fff', fontWeight: 700, cursor: 'pointer', fontSize: 14 }}
              >
                Verify &amp; Enter Chat
              </button>
              <button
                type="button"
                onClick={() => setOtpSent(false)}
                style={{ background: 'none', border: 'none', color: '#64748b', fontSize: 12, cursor: 'pointer' }}
              >
                Change Mobile Number
              </button>
            </form>
          )}
          {otpNote && (
            <div style={{ marginTop: 10, fontSize: 12, textAlign: 'center', color: '#3730a3', background: '#eef2ff', padding: 8, borderRadius: 8 }}>
              {otpNote}
            </div>
          )}
        </div>
      </div>
    );
  }

  // LOGGED IN: Left Tenant Logo & Name | Right User Profile, Name, Call AI & Logout
  return (
    <div style={{ maxWidth: 860, margin: '0 auto', height: '100vh', display: 'flex', flexDirection: 'column', background: '#ffffff', boxShadow: '0 0 40px rgba(15,23,42,0.06)' }}>
      <header style={{ padding: '10px 18px', borderBottom: `2px solid ${brandColor}`, display: 'flex', justifyContent: 'space-between', alignItems: 'center', background: 'rgba(255,255,255,0.96)', gap: 12 }}>
        {/* Left: Tenant Logo & Name + Animated Agent */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          {agent?.brand_logo_url ? (
            <img src={agent.brand_logo_url} alt={tenantDisplayName} style={{ width: 38, height: 38, borderRadius: 10, objectFit: 'cover' }} />
          ) : (
            <div style={{ width: 38, height: 38, borderRadius: 10, background: brandColor, color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800 }}>
              {tenantInitial}
            </div>
          )}
          <div>
            <div style={{ fontWeight: 700, fontSize: 16, display: 'flex', alignItems: 'center', gap: 6 }}>
              {tenantDisplayName}
              <span style={{ width: 8, height: 8, borderRadius: 999, background: '#22c55e', display: 'inline-block' }} title="AI Online" />
            </div>
            <div style={{ fontSize: 11, color: '#64748b' }}>
              {agent ? `${agent.name} • ${agent.industry.toUpperCase()}` : publicSlug}
            </div>
          </div>
        </div>

        {/* Right: History + New Chat + Call AI + User Profile + Logout */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
          {pastSessions.length > 0 && (
            <button
              type="button"
              onClick={() => setShowHistoryDrawer((v) => !v)}
              style={{
                fontSize: 12,
                padding: '6px 11px',
                borderRadius: 999,
                border: '1px solid #cbd5e1',
                background: showHistoryDrawer ? '#eef2ff' : '#fff',
                color: '#334155',
                cursor: 'pointer',
                fontWeight: 600,
              }}
            >
              History ({pastSessions.length})
            </button>
          )}
          <button
            type="button"
            onClick={() => void handleStartNewSession()}
            disabled={Boolean(error)}
            style={{
              fontSize: 12,
              padding: '6px 11px',
              borderRadius: 999,
              border: `1px solid ${brandColor}`,
              background: '#fff',
              color: brandColor,
              cursor: 'pointer',
              fontWeight: 600,
            }}
          >
            + New Chat
          </button>
          <button
            type="button"
            onClick={() => setShowCallModal(true)}
            disabled={Boolean(error)}
            style={{ fontSize: 12, padding: '7px 13px', borderRadius: 999, border: 'none', background: brandColor, color: '#fff', cursor: 'pointer', fontWeight: 600 }}
          >
            Call AI
          </button>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '4px 10px 4px 5px', borderRadius: 999, background: '#f1f5f9', border: '1px solid #e2e8f0' }}>
            <div style={{ width: 28, height: 28, borderRadius: 999, background: '#0f172a', color: '#fff', fontSize: 12, fontWeight: 700, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              {userInitial}
            </div>
            <div style={{ lineHeight: 1.2 }}>
              <div style={{ fontSize: 12, fontWeight: 700 }}>
                {userDisplay}
                {customerRoleName && (
                  <span style={{ marginLeft: 6, fontSize: 10, padding: '1px 6px', borderRadius: 999, background: '#e0e7ff', color: '#3730a3' }}>
                    {customerRoleName}
                  </span>
                )}
              </div>
              {verifiedId && verifiedId !== userDisplay && (
                <div style={{ fontSize: 10, color: '#64748b' }}>{verifiedId}</div>
              )}
            </div>
          </div>
          <button
            type="button"
            onClick={handleLogout}
            style={{ fontSize: 12, padding: '6px 11px', borderRadius: 8, border: '1px solid #fecaca', background: '#fef2f2', color: '#dc2626', cursor: 'pointer', fontWeight: 600 }}
          >
            Logout
          </button>
        </div>
      </header>

      {campaignBanner && (
        <div
          style={{
            padding: '10px 18px',
            background: 'linear-gradient(90deg, #eef2ff 0%, #f0fdf4 100%)',
            borderBottom: '1px solid #c7d2fe',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: 10,
          }}
        >
          <div>
            <div style={{ fontSize: 13, fontWeight: 700, color: '#1e1b4b' }}>
              {campaignBanner.promo_headline || campaignBanner.title}
            </div>
            {campaignBanner.catalog_item && (
              <div style={{ fontSize: 12, color: '#334155' }}>
                {campaignBanner.catalog_item.title} · {campaignBanner.catalog_item.currency}{' '}
                {(campaignBanner.catalog_item.base_price_minor / 100).toLocaleString('en-IN')}
              </div>
            )}
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {campaignBanner.play_store_url && (
              <a
                href={campaignBanner.play_store_url}
                target="_blank"
                rel="noreferrer"
                style={{ fontSize: 12, padding: '6px 11px', borderRadius: 8, background: '#0f172a', color: '#fff', textDecoration: 'none', fontWeight: 600 }}
              >
                Google Play
              </a>
            )}
            {campaignBanner.app_store_url && (
              <a
                href={campaignBanner.app_store_url}
                target="_blank"
                rel="noreferrer"
                style={{ fontSize: 12, padding: '6px 11px', borderRadius: 8, background: '#1e293b', color: '#fff', textDecoration: 'none', fontWeight: 600 }}
              >
                App Store
              </a>
            )}
            <button
              type="button"
              onClick={() =>
                setInput(
                  `I came from campaign ${campaignBanner.short_code} for ${campaignBanner.catalog_item?.title || campaignBanner.title}. Please share price, quotation & payment link.`
                )
              }
              style={{ fontSize: 12, padding: '6px 12px', borderRadius: 8, border: 'none', background: brandColor, color: '#fff', fontWeight: 700, cursor: 'pointer' }}
            >
              {campaignBanner.promo_cta_label || 'Buy / Get Quote Now'}
            </button>
          </div>
        </div>
      )}

      {showHistoryDrawer && (
        <div style={{ padding: '12px 18px', background: '#f8fafc', borderBottom: '1px solid #e2e8f0', maxHeight: 220, overflowY: 'auto' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <strong style={{ fontSize: 13, color: '#0f172a' }}>Your Past Chat Sessions</strong>
            <button
              type="button"
              onClick={() => setShowHistoryDrawer(false)}
              style={{ background: 'none', border: 'none', color: '#64748b', cursor: 'pointer', fontSize: 12 }}
            >
              Close
            </button>
          </div>
          <div style={{ display: 'grid', gap: 6 }}>
            {pastSessions.map((s) => {
              const isCurrent = s.conversation_id === conversationId;
              return (
                <button
                  key={s.conversation_id}
                  type="button"
                  onClick={() => void handleOpenPastSession(s.conversation_id)}
                  style={{
                    textAlign: 'left',
                    padding: '8px 12px',
                    borderRadius: 10,
                    border: `1px solid ${isCurrent ? brandColor : '#e2e8f0'}`,
                    background: isCurrent ? '#eef2ff' : '#ffffff',
                    cursor: 'pointer',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    gap: 10,
                  }}
                >
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontSize: 12, fontWeight: 700, color: '#0f172a' }}>
                      Session #{s.session_number} {isCurrent ? '(Current)' : ''}
                    </div>
                    <div style={{ fontSize: 12, color: '#475569', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {s.session_summary}
                    </div>
                  </div>
                  <div style={{ textAlign: 'right', flexShrink: 0 }}>
                    {s.feedback?.rating ? (
                      <span style={{ fontSize: 11, fontWeight: 700, padding: '2px 7px', borderRadius: 999, background: '#fef3c7', color: '#b45309' }}>
                        ★ {s.feedback.rating}
                      </span>
                    ) : (
                      <span style={{ fontSize: 11, color: '#94a3b8' }}>{s.message_count} msgs</span>
                    )}
                    <div style={{ fontSize: 10, color: '#94a3b8', marginTop: 2 }}>
                      {new Date(s.created_at).toLocaleDateString()}
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}

      <main
        ref={chatScrollRef}
        onScroll={(e) => {
          if (e.currentTarget.scrollTop < 40 && hasMoreHistory && !loadingOlder) {
            void loadOlderMessages();
          }
        }}
        style={{ flex: 1, overflowY: 'auto', padding: 20, background: '#f8fafc' }}
      >
        {loadingOlder && (
          <div style={{ textAlign: 'center', fontSize: 12, color: '#64748b', marginBottom: 10 }}>
            Loading older messages...
          </div>
        )}
        {hasMoreHistory && !loadingOlder && messages.length > 0 && (
          <div style={{ textAlign: 'center', marginBottom: 10 }}>
            <button
              type="button"
              onClick={() => void loadOlderMessages()}
              style={{ fontSize: 11, padding: '4px 10px', borderRadius: 999, border: '1px solid #cbd5e1', background: '#fff', color: '#475569', cursor: 'pointer' }}
            >
              Load older messages
            </button>
          </div>
        )}
        {error && (
          <div style={{ padding: 14, borderRadius: 10, background: '#fef2f2', color: '#b91c1c', border: '1px solid #fecaca' }}>
            {error}
          </div>
        )}
        {!error && messages.length === 0 && (
          <div style={{ textAlign: 'center', color: '#64748b', marginTop: 32 }}>
            <AnimatedAgentAvatar brandColor={brandColor} size={78} active />
            <h3 style={{ margin: '14px 0 4px', color: '#0f172a' }}>Hi {userDisplay}!</h3>
            <p style={{ marginTop: 0, fontSize: 13 }}>Ask a question or pick a quick action below:</p>
            <div style={{ display: 'flex', gap: 8, justifyContent: 'center', flexWrap: 'wrap', marginTop: 14 }}>
              {(agent?.quick_replies || ['What services do you offer?', 'Book an appointment']).map((q) => (
                <button
                  key={q}
                  type="button"
                  onClick={() => void sendMessageText(q)}
                  style={{ padding: '8px 14px', borderRadius: 999, border: `1px solid ${brandColor}`, background: '#fff', color: brandColor, fontWeight: 600, cursor: 'pointer', fontSize: 13 }}
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m, idx) => (
          <div key={m.id || idx} className="msg-animate" style={{ display: 'flex', justifyContent: m.role === 'user' ? 'flex-end' : 'flex-start', marginBottom: 14 }}>
            <div style={{
              maxWidth: '80%',
              padding: '11px 15px',
              borderRadius: 14,
              background: m.role === 'user' ? brandColor : '#ffffff',
              color: m.role === 'user' ? '#ffffff' : '#111827',
              border: m.role === 'user' ? 'none' : '1px solid #e2e8f0',
              boxShadow: '0 2px 6px rgba(15,23,42,0.04)',
            }}>
              {m.role === 'assistant' ? (
                <FormattedMessage text={m.text} />
              ) : (
                <div style={{ whiteSpace: 'pre-wrap' }}>{m.text}</div>
              )}
              {m.id && (
                <div style={{ marginTop: 4, fontSize: 10, opacity: 0.8 }}>
                  <button type="button" onClick={() => setReplyTo(m)} style={{ background: 'none', border: 'none', color: 'inherit', cursor: 'pointer', padding: 0, textDecoration: 'underline' }}>
                    Reply
                  </button>
                </div>
              )}
              {m.ui_cards && m.ui_cards.map((card, cIdx) => (
                <div key={cIdx} style={{ marginTop: 10, padding: 10, borderRadius: 8, background: card.type === 'quotation' ? '#eff6ff' : '#f0fdf4', border: `1px solid ${card.type === 'quotation' ? '#bfdbfe' : '#bbf7d0'}`, fontSize: 13 }}>
                  <strong>
                    {card.type === 'calendar_event'
                      ? 'Calendar Confirmed'
                      : card.type === 'quotation'
                        ? 'Official Quotation'
                        : card.type === 'invoice'
                          ? 'Tax Invoice / Receipt'
                          : 'Payment Link'}
                  </strong>: {card.title} ({card.status})
                  <div style={{ display: 'flex', gap: 10, marginTop: 6, flexWrap: 'wrap' }}>
                    {card.link && (
                      <a href={card.link} target="_blank" rel="noreferrer" style={{ color: '#fff', background: brandColor, padding: '4px 10px', borderRadius: 6, textDecoration: 'none', fontWeight: 600, fontSize: 12 }}>
                        {card.type === 'quotation' ? 'Accept & Pay Now' : 'Open Link'}
                      </a>
                    )}
                    {card.pdf_url && (
                      <a href={`${API_BASE}${card.pdf_url}`} target="_blank" rel="noreferrer" style={{ color: brandColor, border: `1px solid ${brandColor}`, padding: '4px 10px', borderRadius: 6, textDecoration: 'none', fontWeight: 600, fontSize: 12 }}>
                        Download PDF
                      </a>
                    )}
                  </div>
                </div>
              ))}
              {m.role === 'assistant' && m.ui_blocks && m.ui_blocks.length > 0 && (
                <RichChatBlocks
                  blocks={m.ui_blocks}
                  onAction={(msgText) => void sendMessageText(msgText)}
                  onFormSubmit={(title, values) => {
                    const formatted = Object.entries(values)
                      .map(([k, v]) => `${k}: ${v}`)
                      .join(', ');
                    void sendMessageText(`${title} — ${formatted}`);
                  }}
                />
              )}
              {m.citations && m.citations.length > 0 && (
                <div style={{ marginTop: 8, paddingTop: 6, borderTop: '1px solid #e2e8f0', fontSize: 11, color: '#4b5563' }}>
                  <strong>Sources:</strong>{' '}
                  {m.citations.map((c, cIdx) => (
                    <span key={cIdx} style={{ marginRight: 8 }}>[{c.filename} p.{c.page_number}]</span>
                  ))}
                </div>
              )}
            </div>
          </div>
        ))}

        {feedbackPrompt && (
          <FeedbackCard
            prompt={feedbackPrompt}
            brandColor={brandColor}
            onSubmit={handleFeedbackSubmit}
            onDismiss={handleFeedbackDismiss}
          />
        )}

        {feedbackThanks && (
          <div
            className="msg-animate"
            style={{
              display: 'inline-block',
              margin: '4px 0 14px',
              padding: '7px 13px',
              borderRadius: 999,
              background: '#ecfdf5',
              border: '1px solid #a7f3d0',
              color: '#065f46',
              fontSize: 12,
              fontWeight: 600,
            }}
          >
            ✓ {feedbackThanks}
          </div>
        )}
        <div ref={messagesEndRef} />
      </main>

      <form onSubmit={handleSend} style={{ padding: 14, borderTop: '1px solid #e2e8f0', display: 'flex', flexDirection: 'column', gap: 8, background: '#ffffff' }}>
        {replyTo && (
          <div style={{ fontSize: 12, background: '#f1f5f9', padding: '4px 10px', borderRadius: 6, display: 'flex', justifyContent: 'space-between' }}>
            <span>Replying to: {replyTo.text.slice(0, 60)}...</span>
            <button type="button" onClick={() => setReplyTo(null)}>x</button>
          </div>
        )}
        <div style={{ display: 'flex', gap: 10 }}>
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Type your question..."
            disabled={Boolean(error) || loading}
            style={{ flex: 1, padding: '11px 14px', borderRadius: 10, border: '1px solid #cbd5e1', fontSize: 14 }}
          />
          <button
            type="submit"
            disabled={Boolean(error) || loading}
            style={{ padding: '11px 20px', borderRadius: 10, border: 'none', background: brandColor, color: '#fff', fontWeight: 700, cursor: 'pointer' }}
          >
            {loading ? 'Sending...' : 'Send'}
          </button>
        </div>
      </form>

      {showCallModal && (
        <CallModal
          publicSlug={publicSlug}
          agentName={agent ? agent.name : 'AI Assistant'}
          sessionId={sessionId}
          brandColor={brandColor}
          onClose={() => setShowCallModal(false)}
        />
      )}
    </div>
  );
}
