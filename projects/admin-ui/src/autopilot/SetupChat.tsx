import { FormEvent, useState } from 'react';
import { SetupQuestionItem } from '../autopilotApi';

interface Props {
  busy: boolean;
  questions: SetupQuestionItem[];
  onSubmitBusiness: (payload: {
    text: string;
    api_name?: string;
    swagger_spec?: Record<string, unknown>;
  }) => Promise<void>;
  onAnswerQuestion: (questionId: string, answer: string) => Promise<void>;
}

export default function SetupChat({ busy, questions, onSubmitBusiness, onAnswerQuestion }: Props) {
  const [text, setText] = useState('');
  const [apiName, setApiName] = useState('Business API');
  const [swaggerRaw, setSwaggerRaw] = useState('');
  const [showSwagger, setShowSwagger] = useState(false);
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
    await onSubmitBusiness({ text: text.trim(), api_name: apiName.trim() || 'Business API', swagger_spec: parsedSpec });
  }

  return (
    <div className="card" style={{ padding: 16, display: 'grid', gap: 12 }}>
      <div>
        <strong style={{ fontSize: 15 }}>Describe Your Business — AI Builds Everything</strong>
        <div style={{ fontSize: 12, color: '#64748b', marginTop: 2 }}>
          Explain what you sell, your policies, and optionally paste your Swagger/OpenAPI JSON. AI will design roles, knowledge, agents, workflows, and tests.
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
            {showSwagger ? 'Hide Swagger JSON' : '+ Attach Swagger / OpenAPI JSON'}
          </button>
          {hasSpeech && (
            <button type="button" className="btn" disabled={listening || busy} onClick={startVoiceInput}>
              {listening ? 'Listening...' : 'Voice Input'}
            </button>
          )}
        </div>

        {showSwagger && (
          <div style={{ display: 'grid', gap: 6, padding: 10, background: '#f8fafc', borderRadius: 8 }}>
            <input
              value={apiName}
              onChange={(e) => setApiName(e.target.value)}
              placeholder="API Name (e.g. Booking Core API)"
              disabled={busy}
            />
            <textarea
              rows={5}
              value={swaggerRaw}
              onChange={(e) => setSwaggerRaw(e.target.value)}
              placeholder='Paste OpenAPI 3.0 JSON here {"openapi": "3.0.0", "paths": {...}}'
              disabled={busy}
              style={{ fontFamily: 'monospace', fontSize: 11.5 }}
            />
            {parseErr && <div style={{ color: '#dc2626', fontSize: 12 }}>{parseErr}</div>}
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
                    <div style={{ fontSize: 11, color: '#047857' }}>
                      Stored encrypted in Secret Vault — never saved as plaintext.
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
