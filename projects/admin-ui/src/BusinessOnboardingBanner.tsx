import { FormEvent, useCallback, useEffect, useState } from 'react';
import { apiRequest } from './api';
import { OnboardingPipelineResponse, runTenantOnboardingPipeline } from './apiContracts';
import Modal from './Modal';

interface TenantProfile {
  id: string;
  name: string;
  slug: string;
  industry: string;
  timezone: string;
  language: string;
  description: string;
  onboarding_completed: boolean;
}

export default function BusinessOnboardingBanner({
  token,
  hasTenantContext,
  onApplied,
  onNotice,
}: {
  token: string;
  hasTenantContext: boolean;
  onApplied: () => Promise<void>;
  onNotice: (msg: string) => void;
}) {
  const [profile, setProfile] = useState<TenantProfile | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [name, setName] = useState('');
  const [industry, setIndustry] = useState('general');
  const [timezone, setTimezone] = useState('Asia/Kolkata');
  const [language, setLanguage] = useState('en');
  const [description, setDescription] = useState('');
  const [saving, setSaving] = useState(false);
  const [applyingTpl, setApplyingTpl] = useState<string | null>(null);
  const [pipelineResult, setPipelineResult] = useState<OnboardingPipelineResponse | null>(null);
  const [runningPipeline, setRunningPipeline] = useState(false);

  async function handleRunFullPipeline(tplKey: string) {
    setRunningPipeline(true);
    try {
      const res = await runTenantOnboardingPipeline({ template_key: tplKey, auto_publish: false }, token);
      setPipelineResult(res);
      onNotice(`Onboarding pipeline completed for ${tplKey} (${res.steps.length} steps).`);
      await onApplied();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Onboarding pipeline failed');
    } finally {
      setRunningPipeline(false);
    }
  }

  const loadProfile = useCallback(async () => {
    if (!token || !hasTenantContext) return;
    try {
      const p = await apiRequest<TenantProfile>('/api/v1/tenants/me/profile', {}, token);
      setProfile(p);
      setName(p.name);
      setIndustry(p.industry || 'general');
      setTimezone(p.timezone || 'Asia/Kolkata');
      setLanguage(p.language || 'en');
      setDescription(p.description || '');
    } catch {
      // ignore if user has no tenant context
    }
  }, [token, hasTenantContext]);

  useEffect(() => {
    void loadProfile();
  }, [loadProfile]);

  async function saveProfile(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      const updated = await apiRequest<TenantProfile>(
        '/api/v1/tenants/me/profile',
        {
          method: 'PATCH',
          body: JSON.stringify({
            name: name.trim(),
            industry,
            timezone,
            language,
            description: description.trim(),
            onboarding_completed: true,
          }),
        },
        token
      );
      setProfile(updated);
      setModalOpen(false);
      onNotice('Business profile saved');
      await onApplied();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to save profile');
    } finally {
      setSaving(false);
    }
  }

  async function applyTemplate(key: 'cab' | 'hospital' | 'ecommerce' | 'salon' | 'hotel' | 'school') {
    setApplyingTpl(key);
    try {
      await apiRequest('/api/v1/tenants/me/apply-template', { method: 'POST', body: JSON.stringify({ template_key: key, switch_public_agent: true }) }, token);
      onNotice(`Applied ${key.toUpperCase()} starter template (Agent + Knowledge Base + Roles created)`);
      await loadProfile();
      await onApplied();
      setModalOpen(false);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to apply template');
    } finally {
      setApplyingTpl(null);
    }
  }

  if (!hasTenantContext || !profile) return null;

  return (
    <>
      {!profile.onboarding_completed ? (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12,
            flexWrap: 'wrap',
            padding: '10px 14px',
            marginBottom: 14,
            borderRadius: 10,
            background: '#eff6ff',
            border: '1px solid #bfdbfe',
            fontSize: 13,
          }}
        >
          <div>
            <strong>Welcome to {profile.name}!</strong> Complete your business profile or apply a 1-click industry template (Cab, Hospital, E-commerce, Salon, Hotel, School).
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button type="button" className="btn btn-primary" style={{ padding: '5px 12px', fontSize: 12 }} onClick={() => setModalOpen(true)}>
              Setup Business Wizard
            </button>
          </div>
        </div>
      ) : (
        <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 8 }}>
          <button type="button" className="btn" style={{ padding: '4px 10px', fontSize: 11.5 }} onClick={() => setModalOpen(true)}>
            Business: <strong style={{ textTransform: 'capitalize', marginLeft: 4 }}>{profile.industry || 'general'}</strong> • Switch Industry / Template
          </button>
        </div>
      )}

      <Modal title="Business Onboarding & Industry Templates" open={modalOpen} onClose={() => setModalOpen(false)}>
        <div style={{ display: 'grid', gap: 14 }}>
          <div style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 8, padding: 10 }}>
            <div style={{ fontSize: 12.5, fontWeight: 700, marginBottom: 6 }}>1-Click Industry Starter Templates</div>
            <div style={{ fontSize: 11.5, color: '#64748b', marginBottom: 8 }}>
              Instantly provisions a starter Public Agent, Knowledge Base policy document, and Customer Roles.
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {(['cab', 'hospital', 'ecommerce', 'salon', 'hotel', 'school'] as const).map((tpl) => (
                <button
                  key={tpl}
                  type="button"
                  className="btn"
                  disabled={Boolean(applyingTpl) || runningPipeline}
                  onClick={() => void applyTemplate(tpl)}
                  style={{ fontSize: 12, padding: '5px 10px' }}
                >
                  {applyingTpl === tpl ? 'Applying...' : `Switch to ${tpl.charAt(0).toUpperCase() + tpl.slice(1)}`}
                </button>
              ))}
              <button
                type="button"
                className="btn btn-primary"
                disabled={runningPipeline}
                onClick={() => void handleRunFullPipeline(industry === 'general' ? 'cab' : industry)}
                style={{ fontSize: 12, padding: '5px 10px' }}
              >
                {runningPipeline ? 'Running Pipeline...' : 'Run Full Onboarding Pipeline'}
              </button>
            </div>
            {pipelineResult && (
              <div style={{ marginTop: 8, fontSize: 11.5, background: '#fff', border: '1px solid #cbd5e1', borderRadius: 6, padding: 8 }}>
                <strong>Pipeline Steps:</strong>{' '}
                {pipelineResult.steps.map((s) => `${s.step} (${s.status})`).join(' → ')}
              </div>
            )}
          </div>

          <form onSubmit={saveProfile} style={{ display: 'grid', gap: 10 }}>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Business Name</label>
              <input value={name} onChange={(e) => setName(e.target.value)} required style={{ width: '100%' }} />
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 8 }}>
              <div>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Industry</label>
                <select value={industry} onChange={(e) => setIndustry(e.target.value)} style={{ width: '100%' }}>
                  <option value="general">General</option>
                  <option value="cab">Cab / Mobility</option>
                  <option value="hospital">Hospital / Clinic</option>
                  <option value="ecommerce">E-Commerce</option>
                  <option value="salon">Salon &amp; Spa</option>
                  <option value="hotel">Hotel &amp; Hospitality</option>
                  <option value="travel">Travel</option>
                  <option value="school">School / EdTech</option>
                </select>
              </div>
              <div>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Timezone</label>
                <input value={timezone} onChange={(e) => setTimezone(e.target.value)} style={{ width: '100%' }} />
              </div>
              <div>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Primary Language</label>
                <select value={language} onChange={(e) => setLanguage(e.target.value)} style={{ width: '100%' }}>
                  <option value="en">English</option>
                  <option value="hi">Hindi / Hinglish</option>
                  <option value="en-hi">Bilingual (EN + HI)</option>
                </select>
              </div>
            </div>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Business Description</label>
              <textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Describe your business, services, and key policies..." style={{ width: '100%' }} />
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
              <button type="button" onClick={() => setModalOpen(false)}>Close</button>
              <button type="submit" className="btn btn-primary" disabled={saving}>
                {saving ? 'Saving...' : 'Save Business Profile'}
              </button>
            </div>
          </form>
        </div>
      </Modal>
    </>
  );
}
