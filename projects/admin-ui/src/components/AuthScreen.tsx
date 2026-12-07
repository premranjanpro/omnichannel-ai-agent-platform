import { FormEvent, useState } from 'react';
import { apiRequest } from '../api';
import { AuthMode } from '../utils/navigation';

interface AuthScreenProps {
  authMode: AuthMode;
  setAuthMode: (mode: AuthMode) => void;
  onAuthenticated: (accessToken: string) => void;
}

export default function AuthScreen({ authMode, setAuthMode, onAuthenticated }: AuthScreenProps) {
  const [email, setEmail] = useState('premranjan.pro@gmail.com');
  const [password, setPassword] = useState('');
  const [resetCode, setResetCode] = useState('');
  const [resetNewPassword, setResetNewPassword] = useState('');
  const [signupTenantName, setSignupTenantName] = useState('');
  const [signupTenantSlug, setSignupTenantSlug] = useState('');
  const [signupFullName, setSignupFullName] = useState('');
  const [signupIndustry, setSignupIndustry] = useState('general');
  const [authError, setAuthError] = useState('');
  const [authInfoMsg, setAuthInfoMsg] = useState('');
  const [authLoading, setAuthLoading] = useState(false);

  async function handleLogin(e: FormEvent) {
    e.preventDefault();
    setAuthError('');
    setAuthLoading(true);
    try {
      const res = await apiRequest<{ access_token: string }>('/api/v1/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email: email.trim(), password }),
      });
      onAuthenticated(res.access_token);
    } catch (err) {
      setAuthError((err as Error).message);
    } finally {
      setAuthLoading(false);
    }
  }

  async function handleSignup(e: FormEvent) {
    e.preventDefault();
    setAuthError('');
    setAuthLoading(true);
    try {
      const res = await apiRequest<{ access_token: string }>('/api/v1/auth/register-tenant', {
        method: 'POST',
        body: JSON.stringify({
          tenant_name: signupTenantName,
          tenant_slug: signupTenantSlug,
          full_name: signupFullName,
          email: email.trim(),
          password,
          industry: signupIndustry,
        }),
      });
      onAuthenticated(res.access_token);
    } catch (err) {
      setAuthError((err as Error).message);
    } finally {
      setAuthLoading(false);
    }
  }

  async function handleForgotPassword(e: FormEvent) {
    e.preventDefault();
    setAuthError('');
    setAuthInfoMsg('');
    try {
      await apiRequest('/api/v1/auth/forgot-password', {
        method: 'POST',
        body: JSON.stringify({ email }),
      });
      setAuthInfoMsg('If that email exists, a 6-digit reset code was sent.');
      setAuthMode('reset');
    } catch (err) {
      setAuthError((err as Error).message);
    }
  }

  async function handleResetPassword(e: FormEvent) {
    e.preventDefault();
    setAuthError('');
    setAuthInfoMsg('');
    try {
      await apiRequest('/api/v1/auth/reset-password', {
        method: 'POST',
        body: JSON.stringify({ email, code: resetCode, new_password: resetNewPassword }),
      });
      setAuthInfoMsg('Password updated! Please sign in with your new password.');
      setAuthMode('login');
    } catch (err) {
      setAuthError((err as Error).message);
    }
  }

  return (
    <div className="auth-shell">
      <div className="auth-card">
        <div style={{ display: 'flex', gap: 8, marginBottom: 16 }}>
          <button
            type="button"
            className={`btn ${authMode === 'login' ? 'btn-primary' : ''}`}
            style={{ flex: 1 }}
            onClick={() => { setAuthMode('login'); setAuthError(''); }}
          >
            Sign In
          </button>
          <button
            type="button"
            className={`btn ${authMode === 'signup' ? 'btn-primary' : ''}`}
            style={{ flex: 1 }}
            onClick={() => { setAuthMode('signup'); setAuthError(''); }}
          >
            Create Tenant
          </button>
        </div>
        <h2 style={{ marginTop: 0, marginBottom: 4 }}>
          {authMode === 'login' ? 'AgentOS Studio Login' : 'Create Your AI Workspace'}
        </h2>
        <p style={{ fontSize: 13, color: '#64748b', marginTop: 0 }}>
          {authMode === 'login'
            ? <>Sign in as Tenant Admin or Superuser (<code>premranjan.pro@gmail.com</code>).</>
            : 'Launch a multi-channel AI agent & WhatsApp CRM workspace in seconds.'}
        </p>
        {authMode === 'login' ? (
          <form onSubmit={handleLogin} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email" required />
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Password" required />
            {authError && <div style={{ color: '#dc2626', fontSize: 13 }}>{authError}</div>}
            {authInfoMsg && <div style={{ color: '#16a34a', fontSize: 13 }}>{authInfoMsg}</div>}
            <button type="submit" className="btn btn-primary" style={{ padding: 11 }} disabled={authLoading}>
              {authLoading ? 'Signing in...' : 'Sign In'}
            </button>
            <button
              type="button"
              onClick={() => { setAuthMode('forgot'); setAuthError(''); setAuthInfoMsg(''); }}
              style={{ background: 'none', border: 'none', color: '#4f46e5', fontSize: 12, cursor: 'pointer', textAlign: 'right' }}
            >
              Forgot Password?
            </button>
          </form>
        ) : authMode === 'forgot' ? (
          <form onSubmit={handleForgotPassword} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Account Email" required />
            {authError && <div style={{ color: '#dc2626', fontSize: 13 }}>{authError}</div>}
            <button type="submit" className="btn btn-primary" style={{ padding: 11 }}>
              Send Reset Code
            </button>
            <button type="button" className="btn" onClick={() => setAuthMode('login')}>Back to Sign In</button>
          </form>
        ) : authMode === 'reset' ? (
          <form onSubmit={handleResetPassword} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Account Email" required />
            <input value={resetCode} onChange={(e) => setResetCode(e.target.value)} placeholder="6-digit Reset Code" required />
            <input type="password" value={resetNewPassword} onChange={(e) => setResetNewPassword(e.target.value)} placeholder="New Password (min 8 chars)" required />
            {authError && <div style={{ color: '#dc2626', fontSize: 13 }}>{authError}</div>}
            {authInfoMsg && <div style={{ color: '#16a34a', fontSize: 13 }}>{authInfoMsg}</div>}
            <button type="submit" className="btn btn-primary" style={{ padding: 11 }}>
              Update Password
            </button>
          </form>
        ) : (
          <form onSubmit={handleSignup} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <input value={signupTenantName} onChange={(e) => setSignupTenantName(e.target.value)} placeholder="Business / Workspace Name" required />
            <input value={signupTenantSlug} onChange={(e) => setSignupTenantSlug(e.target.value)} placeholder="Workspace Slug (e.g. acme-dental)" required />
            <select value={signupIndustry} onChange={(e) => setSignupIndustry(e.target.value)} aria-label="Business Industry">
              <option value="general">General Business (Default chat role: Customer)</option>
              <option value="cab">Cab &amp; Mobility (Default chat role: Passenger / Rider)</option>
              <option value="hospital">Hospital &amp; Clinic (Default chat role: Patient)</option>
              <option value="school">School &amp; EdTech (Default chat role: Parent / Guardian)</option>
              <option value="hotel">Hotel &amp; Hospitality (Default chat role: Hotel Guest)</option>
              <option value="ecommerce">E-Commerce &amp; Retail (Default chat role: Shopper / Customer)</option>
              <option value="salon">Salon &amp; Spa (Default chat role: Salon Client)</option>
              <option value="realestate">Real Estate (Default chat role: Property Buyer / Tenant)</option>
              <option value="finance">Finance &amp; Loans (Default chat role: Applicant)</option>
              <option value="travel">Travel &amp; Tours (Default chat role: Traveler / Tourist)</option>
              <option value="auto">Auto &amp; EV Service (Default chat role: Vehicle Owner)</option>
            </select>
            <input value={signupFullName} onChange={(e) => setSignupFullName(e.target.value)} placeholder="Your Full Name" required />
            <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Work Email" required />
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Password" required />
            {authError && <div style={{ color: '#dc2626', fontSize: 13 }}>{authError}</div>}
            <button type="submit" className="btn btn-primary" style={{ padding: 11 }} disabled={authLoading}>
              {authLoading ? 'Creating Workspace...' : 'Create Workspace & Sign In'}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}

