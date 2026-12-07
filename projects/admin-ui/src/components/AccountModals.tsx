import { FormEvent, useEffect, useState } from 'react';
import { apiRequest } from '../api';
import Modal from '../Modal';
import { MeInfo } from '../types/admin';

interface ProfileModalProps {
  open: boolean;
  token: string;
  me: MeInfo;
  onClose: () => void;
  onUpdated: (updated: MeInfo) => void;
  onNotice: (msg: string) => void;
}

export function ProfileModal({ open, token, me, onClose, onUpdated, onNotice }: ProfileModalProps) {
  const [editFullName, setEditFullName] = useState(me.full_name || '');

  useEffect(() => {
    if (open) setEditFullName(me.full_name || '');
  }, [open, me.full_name]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const updated = await apiRequest<MeInfo>(
      '/api/v1/auth/me',
      { method: 'PATCH', body: JSON.stringify({ full_name: editFullName }) },
      token,
    );
    onUpdated(updated);
    onClose();
    onNotice('Profile updated!');
  }

  return (
    <Modal title="Update My Profile" open={open} onClose={onClose}>
      <form onSubmit={handleSubmit} style={{ display: 'grid', gap: 10 }}>
        <input value={editFullName} onChange={(e) => setEditFullName(e.target.value)} placeholder="Full Name" required />
        <button type="submit" className="btn-primary">Save Profile</button>
      </form>
    </Modal>
  );
}

interface ChangePasswordModalProps {
  open: boolean;
  token: string;
  onClose: () => void;
  onNotice: (msg: string) => void;
}

export function ChangePasswordModal({ open, token, onClose, onNotice }: ChangePasswordModalProps) {
  const [curPwd, setCurPwd] = useState('');
  const [newPwd, setNewPwd] = useState('');

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    await apiRequest(
      '/api/v1/auth/change-password',
      { method: 'POST', body: JSON.stringify({ current_password: curPwd, new_password: newPwd }) },
      token,
    );
    setCurPwd('');
    setNewPwd('');
    onClose();
    onNotice('Password changed successfully!');
  }

  return (
    <Modal title="Change Password" open={open} onClose={onClose}>
      <form onSubmit={handleSubmit} style={{ display: 'grid', gap: 10 }}>
        <input type="password" value={curPwd} onChange={(e) => setCurPwd(e.target.value)} placeholder="Current Password" required />
        <input type="password" value={newPwd} onChange={(e) => setNewPwd(e.target.value)} placeholder="New Password (min 8 chars)" minLength={8} required />
        <button type="submit" className="btn-primary">Update Password</button>
      </form>
    </Modal>
  );
}

interface EmailVerificationBannerProps {
  token: string;
  me: MeInfo;
  onVerified: (updated: MeInfo) => void;
  onNotice: (msg: string) => void;
}

export function EmailVerificationBanner({ token, me, onVerified, onNotice }: EmailVerificationBannerProps) {
  const [verifyCode, setVerifyCode] = useState('');

  if (me.email_verified || me.is_superadmin) return null;

  async function handleVerify(e: FormEvent) {
    e.preventDefault();
    await apiRequest('/api/v1/auth/verify-email', {
      method: 'POST',
      body: JSON.stringify({ email: me.email, code: verifyCode }),
    }, token);
    onVerified({ ...me, email_verified: true });
    setVerifyCode('');
    onNotice('Email verified successfully!');
  }

  async function handleResend() {
    await apiRequest('/api/v1/auth/resend-verification', {
      method: 'POST',
      body: JSON.stringify({ email: me.email }),
    }, token);
    onNotice(`Verification code sent to ${me.email}`);
  }

  return (
    <form onSubmit={handleVerify} className="card" style={{ display: 'flex', gap: 8, alignItems: 'center', background: '#fffbeb', borderColor: '#fde68a', flexWrap: 'wrap' }}>
      <span style={{ fontSize: 13, color: '#92400e', fontWeight: 600 }}>
        Verify your email ({me.email}):
      </span>
      <input value={verifyCode} onChange={(e) => setVerifyCode(e.target.value)} placeholder="6-digit OTP" style={{ width: 130 }} required />
      <button type="submit" className="btn btn-primary">Verify</button>
      <button type="button" className="btn" onClick={() => void handleResend()}>Resend Code</button>
    </form>
  );
}

