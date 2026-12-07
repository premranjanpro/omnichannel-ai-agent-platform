import { ChangeEvent, FormEvent, useState } from 'react';
import { SetupQuestionItem } from '../autopilotApi';

interface Props {
  busy: boolean;
  questions: SetupQuestionItem[];
  onSubmitBusiness: (payload: {
    text: string;
    api_name?: string;
    api_base_url?: string;
    swagger_url?: string;
    swagger_spec?: Record<string, unknown>;
    doc_texts?: Array<{ title: string; text: string }>;
    allow_private_network?: boolean;
  }) => Promise<void>;
  onAnswerQuestion: (questionId: string, answer: string) => Promise<void>;
}

export default function SetupChat({ busy, questions, onSubmitBusiness, onAnswerQuestion }: Props) {
  const [text, setText] = useState('');
  const [apiName, setApiName] = useState('Business API');
  const [apiBaseUrl, setApiBaseUrl] = useState('');
  const [swaggerUrl, setSwaggerUrl] = useState('');
  const [allowPrivateNetwork, setAllowPrivateNetwork] = useState(false);
  const [swaggerRaw, setSwaggerRaw] = useState('');
  const [policyTitle, setPolicyTitle] = useState('business_policies.txt');
  const [policyText, setPolicyText] = useState('');
  const [showSwagger, setShowSwagger] = useState(false);
  const [showPolicy, setShowPolicy] = useState(false);
  const [parseErr, setParseErr] = useState('');
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [listening, setListening] = useState(false);

  const hasSpeech =
    typeof window !== 'undefined' &&
    Boolean((window as unknown as Record<string, unknown>).SpeechRecognition || (window as unknown as Record<string, unknown>).webkitSpeechRecognition);

  function startVoiceInput() {
    const SpeechRec =
      (window as unknown as Record<string, unknown>).SpeechRecognition ||
      (window as unknown as Record<string, unknown>).webkitSpeechRecognition;
    if (!SpeechRec || typeof SpeechRec !== 'function') return;
    const rec = new (SpeechRec as new () => {
      lang: string;
      onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
      onend: () => void;
      start: () => void;
    })();
    rec.lang = 'en-IN';
    setListening(true);
    rec.onresult = (e) => {
      const transcript = e.results?.[0]?.[0]?.transcript || '';
      if (transcript) setText((prev) => (prev ? `${prev} ${transcript}` : transcript));
    };
    rec.onend = () => setListening(false);
    rec.start();
  }

  async function handleSwaggerFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const content = await file.text();
    setSwaggerRaw(content);
    setShowSwagger(true);
  }

  async function handlePolicyFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const content = await file.text();
    setPolicyTitle(file.name);
    setPolicyText(content.slice(0, 8000));
    setShowPolicy(true);
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setParseErr('');
    if (!text.trim()) return;
    let parsedSpec: Record<string, unknown> | undefined;
    if (swaggerRaw.trim()) {
      try {
        parsedSpec = JSON.parse(swaggerRaw.trim()) as Record<string, unknown>;
      } catch {
        setParseErr('Swagger / OpenAPI must be valid JSON.');
        return;
      }
    }
    await onSubmitBusiness({
      text: text.trim(),
      api_name: apiName.trim() || 'Business API',
      api_base_url: apiBaseUrl.trim() || undefined,
      swagger_url: !parsedSpec && swaggerUrl.trim() ? swaggerUrl.trim() : undefined,
      swagger_spec: parsedSpec,
      doc_texts: policyText.trim() ? [{ title: policyTitle || 'policies.txt', text: policyText.trim() }] : undefined,
      allow_private_network: allowPrivateNetwork,
    });
  }

  return (
    <div className="card" style={{ padding: 16, display: 'grid', gap: 12 }}>
      <div>
        <strong style={{ fontSize: 15 }}>Describe Your Business — AI Builds Everything</strong>
        <div style={{ fontSize: 12, color: '#64748b', marginTop: 2 }}>
          Explain what you sell, attach your live Swagger URL/JSON and business policy document. AI designs roles, knowledge, agents, workflows, and verification tests automatically.
        </div>
      </div>

      <form onSubmit={handleSubmit} style={{ display: 'grid', gap: 8 }}>
        <textarea
          rows={3}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Example: We run an airport transfer service in NCR with fixed fares, 15-minute free cancellation, and WhatsApp booking..."
          disabled={busy}
        />

        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <button type="submit" className="btn btn-primary" disabled={busy || text.trim().length < 5}>
            {busy ? 'Analyzing Business...' : 'Generate AI Setup Plan'}
          </button>
          <button type="button" className="btn" onClick={() => setShowSwagger((v) => !v)}>
            {showSwagger ? 'Hide API / Swagger' : '+ Connect Live API / Swagger'}
          </button>
          <button type="button" className="btn" onClick={() => setShowPolicy((v) => !v)}>
            {showPolicy ? 'Hide Policy Doc' : '+ Attach Policy Doc'}
          </button>
          {hasSpeech && (
            <button type="button" className="btn" disabled={listening || busy} onClick={startVoiceInput}>
              {listening ? 'Listening...' : 'Voice Input'}
            </button>
          )}
        </div>

        {showSwagger && (
          <div style={{ display: 'grid', gap: 6, padding: 10, background: '#f8fafc', borderRadius: 8, border: '1px solid #e2e8f0' }}>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              <input
                value={apiName}
                onChange={(e) => setApiName(e.target.value)}
                placeholder="API Name (e.g. Booking Core API)"
                disabled={busy}
              />
              <input
                value={apiBaseUrl}
                onChange={(e) => setApiBaseUrl(e.target.value)}
                placeholder="Live API Base URL (e.g. https://api.client.com)"
                disabled={busy}
              />
            </div>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <input
                value={swaggerUrl}
                onChange={(e) => setSwaggerUrl(e.target.value)}
                placeholder="Swagger / OpenAPI URL (e.g. https://api.client.com/openapi.json)"
                disabled={busy}
                style={{ flex: 1, minWidth: 240 }}
              />
              <label className="btn" style={{ fontSize: 11.5, cursor: 'pointer' }}>
                Upload .json
                <input type="file" accept=".json,application/json" style={{ display: 'none' }} onChange={(e) => void handleSwaggerFile(e)} />
              </label>
            </div>
            <label style={{ fontSize: 11.5, display: 'flex', gap: 6, alignItems: 'center', color: '#475569' }}>
              <input
                type="checkbox"
                checked={allowPrivateNetwork}
                onChange={(e) => setAllowPrivateNetwork(e.target.checked)}
                disabled={busy}
              />
              Allow local / private Docker network Swagger URL (e.g. <code>http://localhost:8001/openapi.json</code>)
            </label>
            <textarea
              rows={4}
              value={swaggerRaw}
              onChange={(e) => setSwaggerRaw(e.target.value)}
              placeholder='Or paste OpenAPI 3.0 JSON here {"openapi": "3.0.0", "paths": {...}}'
              disabled={busy}
              style={{ fontFamily: 'monospace', fontSize: 11.5 }}
            />
            {parseErr && <div style={{ color: '#dc2626', fontSize: 12 }}>{parseErr}</div>}
          </div>
        )}

        {showPolicy && (
          <div style={{ display: 'grid', gap: 6, padding: 10, background: '#f8fafc', borderRadius: 8, border: '1px solid #e2e8f0' }}>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <input
                value={policyTitle}
                onChange={(e) => setPolicyTitle(e.target.value)}
                placeholder="Policy filename (e.g. refunds_and_faq.txt)"
                disabled={busy}
                style={{ flex: 1 }}
              />
              <label className="btn" style={{ fontSize: 11.5, cursor: 'pointer' }}>
                Load .txt / .md
                <input type="file" accept=".txt,.md,.csv" style={{ display: 'none' }} onChange={(e) => void handlePolicyFile(e)} />
              </label>
            </div>
            <textarea
              rows={4}
              value={policyText}
              onChange={(e) => setPolicyText(e.target.value)}
              placeholder="Paste pricing rules, cancellation policy, SLAs, or FAQs here..."
              disabled={busy}
              style={{ fontSize: 12 }}
            />
          </div>
        )}
      </form>

      {questions.length > 0 && (
        <div style={{ display: 'grid', gap: 8, borderTop: '1px solid #e2e8f0', paddingTop: 10 }}>
          <strong style={{ fontSize: 13 }}>AI Questions ({questions.length})</strong>
          {questions.map((q) => (
            <div key={q.id} style={{ padding: 10, background: '#f8fafc', borderRadius: 8, display: 'grid', gap: 6 }}>
              <div style={{ fontSize: 12.5, fontWeight: 500 }}>{q.text}</div>
              {q.options && q.options.length > 0 ? (
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {q.options.map((opt) => (
                    <button
                      key={opt}
                      type="button"
                      className="btn"
                      style={{ fontSize: 11.5, padding: '4px 10px' }}
                      disabled={busy}
                      onClick={() => void onAnswerQuestion(q.id, opt)}
                    >
                      {opt}
                    </button>
                  ))}
                </div>
              ) : (
                <div style={{ display: 'grid', gap: 4 }}>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <input
                      type={q.kind === 'secret' ? 'password' : 'text'}
                      autoComplete="off"
                      value={answers[q.id] || ''}
                      onChange={(e) => setAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))}
                      placeholder={q.kind === 'secret' ? 'Enter secret / API key (encrypted in Secret Vault)...' : 'Type your answer...'}
                      style={{ flex: 1 }}
                    />
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={busy || !(answers[q.id] || '').trim()}
                      onClick={async () => {
                        const val = (answers[q.id] || '').trim();
                        await onAnswerQuestion(q.id, val);
                        setAnswers((prev) => ({ ...prev, [q.id]: '' }));
                      }}
                    >
                      {q.kind === 'secret' ? 'Save to Vault' : 'Save'}
                    </button>
                  </div>
                  {q.kind === 'secret' && (
                    <div style={{ fontSize: 11, color: '#5b21b6' }}>
                      Stored encrypted in your Secret Vault and automatically linked to API auth. Never stored in plaintext.
                    </div>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
