import { FormEvent, useEffect, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';

interface HookBranch {
  email: { enabled: boolean; subject: string; template: string };
  sms: { enabled: boolean; template: string };
  whatsapp: { enabled: boolean; template_name: string; message: string };
  ai_reaction: string;
}

const EMPTY_BRANCH = (): HookBranch => ({
  email: { enabled: false, subject: '', template: '' },
  sms: { enabled: false, template: '' },
  whatsapp: { enabled: false, template_name: '', message: '' },
  ai_reaction: '',
});

const EVENT_PRESETS: Record<string, { label: string; on_success: HookBranch; on_failure: HookBranch }> = {
  lead: {
    label: 'Lead Capture',
    on_success: {
      email: { enabled: true, subject: 'Thank you for contacting us', template: 'Hi {{customer_name}}, we received your inquiry and our advisor will follow up shortly.' },
      sms: { enabled: true, template: 'Thanks {{customer_name}}! Your inquiry is registered. We will reach out soon.' },
      whatsapp: { enabled: true, template_name: 'lead_welcome', message: 'Hi {{customer_name}}, thanks for reaching out! Our team has your details.' },
      ai_reaction: 'Thank the customer warmly, summarize what we captured, and ask if they want to book an appointment or demo.',
    },
    on_failure: {
      ...EMPTY_BRANCH(),
      ai_reaction: 'Apologize politely, collect their phone or email manually, and assure them a team member will follow up.',
    },
  },
  appointment: {
    label: 'Appointment',
    on_success: {
      email: { enabled: true, subject: 'Appointment Confirmed', template: 'Hi {{customer_name}}, your slot is confirmed. Ref: {{booking_id}}' },
      sms: { enabled: true, template: 'Confirmed! Slot ref {{booking_id}}. Reply HELP for changes.' },
      whatsapp: { enabled: true, template_name: 'appointment_confirmed', message: 'Your appointment ({{booking_id}}) is confirmed!' },
      ai_reaction: 'Share the confirmation reference clearly and offer to send a payment link or calendar reminder.',
    },
    on_failure: {
      ...EMPTY_BRANCH(),
      ai_reaction: 'Explain that the slot could not be booked and suggest the next available time or human assistance.',
    },
  },
  order: {
    label: 'Product Order',
    on_success: {
      email: { enabled: true, subject: 'Order Confirmed', template: 'Hi {{customer_name}}, your order has been placed successfully.' },
      sms: { enabled: true, template: 'Order confirmed! Track updates on WhatsApp.' },
      whatsapp: { enabled: true, template_name: 'order_confirmed', message: 'Your order is confirmed and being prepared!' },
      ai_reaction: 'Confirm the order items, share delivery timeline, and provide payment link if unpaid.',
    },
    on_failure: {
      ...EMPTY_BRANCH(),
      ai_reaction: 'Inform the user the item or order failed, check stock alternatives, and offer human support.',
    },
  },
  payment: {
    label: 'Payment Collection',
    on_success: {
      email: { enabled: true, subject: 'Payment Receipt', template: 'Hi {{customer_name}}, we received your payment. Thank you!' },
      sms: { enabled: true, template: 'Payment received. Thank you!' },
      whatsapp: { enabled: true, template_name: 'payment_receipt', message: 'Payment confirmed! Your service is now active.' },
      ai_reaction: 'Confirm payment receipt, thank the customer, and proceed with the next service step.',
    },
    on_failure: {
      ...EMPTY_BRANCH(),
      ai_reaction: 'Reassure the customer no amount was lost, offer an alternate UPI/card payment link, or connect support.',
    },
  },
};

export default function ApiEventsModal({
  token,
  tool,
  onClose,
  onSaved,
}: {
  token: string;
  tool: { id: string; name: string } | null;
  onClose: () => void;
  onSaved: (msg: string) => void;
}) {
  const [branchTab, setBranchTab] = useState<'on_success' | 'on_failure'>('on_success');
  const [notificationOwner, setNotificationOwner] = useState<'platform_on_success' | 'api_native' | 'off'>('platform_on_success');
  const [onSuccess, setOnSuccess] = useState<HookBranch>(EMPTY_BRANCH);
  const [onFailure, setOnFailure] = useState<HookBranch>(EMPTY_BRANCH);

  useEffect(() => {
    if (!tool) return;
    apiRequest<{ event_hooks: { notification_owner?: string; on_success?: HookBranch; on_failure?: HookBranch } }>(
      `/api/v1/tools/${tool.id}/events`,
      {},
      token,
    )
      .then((res) => {
        const owner = res.event_hooks?.notification_owner;
        setNotificationOwner(owner === 'api_native' || owner === 'off' ? owner : 'platform_on_success');
        setOnSuccess({ ...EMPTY_BRANCH(), ...(res.event_hooks?.on_success || {}) });
        setOnFailure({ ...EMPTY_BRANCH(), ...(res.event_hooks?.on_failure || {}) });
      })
      .catch(() => {
        setNotificationOwner('platform_on_success');
        setOnSuccess(EMPTY_BRANCH());
        setOnFailure(EMPTY_BRANCH());
      });
  }, [tool, token]);

  const current = branchTab === 'on_success' ? onSuccess : onFailure;
  const setCurrent = branchTab === 'on_success' ? setOnSuccess : setOnFailure;

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    if (!tool) return;
    await apiRequest(
      `/api/v1/tools/${tool.id}/events`,
      {
        method: 'PATCH',
        body: JSON.stringify({
          event_hooks: {
            notification_owner: notificationOwner,
            on_success: onSuccess,
            on_failure: onFailure,
          },
        }),
      },
      token,
    );
    onSaved(`Saved Email/SMS/WhatsApp events & AI reaction for ${tool.name}`);
    onClose();
  }

  return (
    <Modal
      title={tool ? `API Events & AI Reaction — ${tool.name}` : 'API Events'}
      open={Boolean(tool)}
      onClose={onClose}
    >
      <form onSubmit={handleSave} style={{ display: 'grid', gap: 10 }}>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
          <span style={{ fontSize: 11, color: '#64748b', fontWeight: 600 }}>1-Click Preset:</span>
          {Object.entries(EVENT_PRESETS).map(([k, p]) => (
            <button
              key={k}
              type="button"
              className="btn"
              style={{ fontSize: 11, padding: '4px 8px' }}
              onClick={() => {
                setOnSuccess(p.on_success);
                setOnFailure(p.on_failure);
              }}
            >
              {p.label}
            </button>
          ))}
        </div>

        <div style={{ display: 'grid', gap: 4 }}>
          <label style={{ fontSize: 12, fontWeight: 600 }}>Email Notification Ownership (Anti-Duplicate Guard)</label>
          <select
            value={notificationOwner}
            onChange={(e) => setNotificationOwner(e.target.value as 'platform_on_success' | 'api_native' | 'off')}
          >
            <option value="platform_on_success">Platform Sends Email After API Success (if enabled below)</option>
            <option value="api_native">Client Business API Already Sends Email (Suppress Platform Duplicate)</option>
            <option value="off">Disabled</option>
          </select>
        </div>

        <div style={{ display: 'flex', gap: 8 }}>
          <button
            type="button"
            className={`btn ${branchTab === 'on_success' ? 'btn-primary' : ''}`}
            onClick={() => setBranchTab('on_success')}
          >
            On API Success
          </button>
          <button
            type="button"
            className={`btn ${branchTab === 'on_failure' ? 'btn-primary' : ''}`}
            onClick={() => setBranchTab('on_failure')}
          >
            On API Failure
          </button>
        </div>

        <div style={{ border: '1px solid #e2e8f0', borderRadius: 8, padding: 10, display: 'grid', gap: 8 }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 13, fontWeight: 600 }}>
            <input
              type="checkbox"
              checked={current.email.enabled}
              onChange={(e) => setCurrent({ ...current, email: { ...current.email, enabled: e.target.checked } })}
            />
            Send Email Notification
          </label>
          {current.email.enabled && (
            <>
              <input
                value={current.email.subject}
                onChange={(e) => setCurrent({ ...current, email: { ...current.email, subject: e.target.value } })}
                placeholder="Email Subject"
              />
              <textarea
                rows={2}
                value={current.email.template}
                onChange={(e) => setCurrent({ ...current, email: { ...current.email, template: e.target.value } })}
                placeholder="Hi {{customer_name}}, ..."
              />
            </>
          )}

          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 13, fontWeight: 600 }}>
            <input
              type="checkbox"
              checked={current.sms.enabled}
              onChange={(e) => setCurrent({ ...current, sms: { ...current.sms, enabled: e.target.checked } })}
            />
            Send SMS Notification
          </label>
          {current.sms.enabled && (
            <input
              value={current.sms.template}
              onChange={(e) => setCurrent({ ...current, sms: { ...current.sms, template: e.target.value } })}
              placeholder="SMS text (supports {{customer_name}}, {{booking_id}})"
            />
          )}

          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 13, fontWeight: 600 }}>
            <input
              type="checkbox"
              checked={current.whatsapp.enabled}
              onChange={(e) => setCurrent({ ...current, whatsapp: { ...current.whatsapp, enabled: e.target.checked } })}
            />
            Send WhatsApp Notification
          </label>
          {current.whatsapp.enabled && (
            <div style={{ display: 'grid', gap: 6 }}>
              <input
                value={current.whatsapp.template_name}
                onChange={(e) => setCurrent({ ...current, whatsapp: { ...current.whatsapp, template_name: e.target.value } })}
                placeholder="WA Template Name (optional)"
              />
              <input
                value={current.whatsapp.message}
                onChange={(e) => setCurrent({ ...current, whatsapp: { ...current.whatsapp, message: e.target.value } })}
                placeholder="WhatsApp message text"
              />
            </div>
          )}

          <label style={{ fontSize: 12, fontWeight: 600, marginTop: 4 }}>
            How AI Should React After This Event
          </label>
          <textarea
            rows={2}
            value={current.ai_reaction}
            onChange={(e) => setCurrent({ ...current, ai_reaction: e.target.value })}
            placeholder="e.g. Share confirmation ID and offer payment link..."
          />
        </div>

        <button type="submit" className="btn btn-primary">Save Events &amp; AI Reaction</button>
      </form>
    </Modal>
  );
}
