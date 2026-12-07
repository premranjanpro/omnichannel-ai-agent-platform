import { FormEvent, useCallback, useEffect, useState } from 'react';
import { API_BASE, apiRequest } from './api';

interface CatalogItemRow {
  id: string;
  item_type: string;
  sku_code: string;
  name: string;
  category: string;
  description: string;
  unit: string;
  base_price_minor: number;
  price_major: number;
  currency: string;
  tax_rate_bps: number;
  tax_pct: number;
  hsn_sac_code: string;
  stock_qty: number | null;
  checkout_mode: string;
  install_url_android: string;
  install_url_ios: string;
  attributes_json: Record<string, unknown>;
  is_active: boolean;
}

interface BusinessRuleRow {
  id: string;
  name: string;
  rule_type: string;
  applies_to_item_type: string;
  description: string;
  condition_json: Record<string, unknown>;
  action_json: Record<string, unknown>;
  priority: number;
  is_active: boolean;
}

interface ApiKeyRow {
  id: string;
  name: string;
  key_prefix: string;
  role_scope: string;
  scopes: string[];
  is_active: boolean;
  last_used_at: string | null;
  created_at: string;
}

interface QuotationRow {
  id: string;
  quote_number: string;
  version: number;
  status: string;
  domain_adapter: string;
  customer_name: string;
  customer_email: string;
  customer_phone: string;
  currency: string;
  total_minor: number;
  advance_due_minor: number;
  pdf_url: string;
  payment_url: string;
  created_at: string;
}

interface InvoiceRow {
  id: string;
  invoice_number: string;
  invoice_type: string;
  status: string;
  buyer: { name?: string; email?: string; phone?: string };
  currency: string;
  total_minor: number;
  paid_minor: number;
  balance_due_minor: number;
  tax_minor: number;
  pdf_url: string;
  issued_at: string;
}

const STARTER_DOMAINS = [
  { key: 'commerce', label: 'Shoes / D2C Commerce' },
  { key: 'app_sell', label: 'Mobile App / SaaS' },
  { key: 'cab', label: 'Cab / Fleet' },
  { key: 'clinic', label: 'Clinic / Hospital' },
  { key: 'b2b_service', label: 'B2B / Home Services' },
  { key: 'finance', label: 'Loans & Insurance' },
  { key: 'real_estate', label: 'Real Estate' },
];

export default function CatalogRulesPanel({
  token,
  hasTenantContext,
  onNotice,
}: {
  token: string;
  hasTenantContext: boolean;
  onNotice: (msg: string) => void;
}) {
  const [subTab, setSubTab] = useState<'catalog' | 'rules' | 'quotes' | 'invoices' | 'tester' | 'keys'>('catalog');
  const [items, setItems] = useState<CatalogItemRow[]>([]);
  const [rules, setRules] = useState<BusinessRuleRow[]>([]);
  const [quotes, setQuotes] = useState<QuotationRow[]>([]);
  const [invoices, setInvoices] = useState<InvoiceRow[]>([]);
  const [apiKeys, setApiKeys] = useState<ApiKeyRow[]>([]);
  const [starterDomain, setStarterDomain] = useState('commerce');
  const [searchQ, setSearchQ] = useState('');

  // Quick Quote Creator
  const [qCustName, setQCustName] = useState('');
  const [qCustEmail, setQCustEmail] = useState('');
  const [qCustPhone, setQCustPhone] = useState('');
  const [qSku, setQSku] = useState('');
  const [qQty, setQQty] = useState('1');
  const [qSendEmail, setQSendEmail] = useState(true);

  // Add Catalog Item form
  const [sku, setSku] = useState('');
  const [name, setName] = useState('');
  const [itemType, setItemType] = useState('product');
  const [category, setCategory] = useState('general');
  const [unit, setUnit] = useState('unit');
  const [priceInr, setPriceInr] = useState('999');
  const [gstPct, setGstPct] = useState('18');
  const [hsn, setHsn] = useState('');
  const [stock, setStock] = useState('');
  const [checkoutMode, setCheckoutMode] = useState('quote_first');
  const [androidUrl, setAndroidUrl] = useState('');
  const [iosUrl, setIosUrl] = useState('');

  // Add Business Rule form
  const [ruleName, setRuleName] = useState('');
  const [ruleType, setRuleType] = useState('service_zone');
  const [ruleApplies, setRuleApplies] = useState('all');
  const [ruleCities, setRuleCities] = useState('Delhi, Noida, Gurgaon');
  const [ruleMinQty, setRuleMinQty] = useState('10');
  const [ruleDiscountPct, setRuleDiscountPct] = useState('10');
  const [ruleAdvanceInr, setRuleAdvanceInr] = useState('500');
  const [ruleAdvancePct, setRuleAdvancePct] = useState('');
  const [ruleMaxDiscPct, setRuleMaxDiscPct] = useState('5');

  // Rule & Math Tester
  const [testCity, setTestCity] = useState('Delhi');
  const [testQty, setTestQty] = useState('10');
  const [testDiscPct, setTestDiscPct] = useState('3');
  const [testResult, setTestResult] = useState('');

  // API Key form
  const [keyName, setKeyName] = useState('');
  const [keyScope, setKeyScope] = useState<'read' | 'operator' | 'admin'>('operator');
  const [createdKeySecret, setCreatedKeySecret] = useState('');

  const loadAll = useCallback(async () => {
    if (!hasTenantContext) return;
    const [catRows, ruleRows, keyRows, quoteRows, invRows] = await Promise.all([
      apiRequest<CatalogItemRow[]>(`/api/v1/commerce/catalog${searchQ ? `?q=${encodeURIComponent(searchQ)}` : ''}`, {}, token).catch(() => []),
      apiRequest<BusinessRuleRow[]>('/api/v1/commerce/rules', {}, token).catch(() => []),
      apiRequest<ApiKeyRow[]>('/api/v1/commerce/api-keys', {}, token).catch(() => []),
      apiRequest<QuotationRow[]>('/api/v1/commerce/quotations', {}, token).catch(() => []),
      apiRequest<InvoiceRow[]>('/api/v1/commerce/invoices', {}, token).catch(() => []),
    ]);
    setItems(catRows);
    setRules(ruleRows);
    setApiKeys(keyRows);
    setQuotes(quoteRows);
    setInvoices(invRows);
    if (!qSku && catRows.length > 0) setQSku(catRows[0].sku_code);
  }, [hasTenantContext, qSku, searchQ, token]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function handleSeedStarter() {
    const res = await apiRequest<{ items_created: number; rules_created: number }>(
      '/api/v1/commerce/catalog/seed-starter',
      { method: 'POST', body: JSON.stringify({ domain: starterDomain }) },
      token,
    );
    onNotice(`Seeded ${res.items_created} catalog item(s) and ${res.rules_created} business rule(s) for ${starterDomain}.`);
    await loadAll();
  }

  async function handleAddCatalog(e: FormEvent) {
    e.preventDefault();
    const baseMinor = Math.round((Number(priceInr) || 0) * 100);
    const taxBps = Math.round((Number(gstPct) || 0) * 100);
    await apiRequest(
      '/api/v1/commerce/catalog',
      {
        method: 'POST',
        body: JSON.stringify({
          sku_code: sku.trim().toUpperCase(),
          name: name.trim(),
          item_type: itemType,
          category: category.trim() || 'general',
          unit: unit.trim() || 'unit',
          base_price_minor: baseMinor,
          tax_rate_bps: taxBps,
          hsn_sac_code: hsn.trim(),
          stock_qty: stock.trim() === '' ? null : Number(stock),
          checkout_mode: checkoutMode,
          install_url_android: androidUrl.trim(),
          install_url_ios: iosUrl.trim(),
        }),
      },
      token,
    );
    setSku('');
    setName('');
    onNotice('Catalog item saved!');
    await loadAll();
  }

  async function handleAddRule(e: FormEvent) {
    e.preventDefault();
    let conditionJson: Record<string, unknown> = {};
    let actionJson: Record<string, unknown> = {};
    if (ruleType === 'service_zone') {
      conditionJson = { allowed_cities: ruleCities.split(',').map((c) => c.trim()).filter(Boolean) };
      actionJson = { message: `Service available only in: ${ruleCities}` };
    } else if (ruleType === 'bulk_discount') {
      conditionJson = { min_qty: Number(ruleMinQty) || 5 };
      actionJson = { discount_pct: Number(ruleDiscountPct) || 10 };
    } else if (ruleType === 'advance_policy') {
      conditionJson = { min_total_minor: 0 };
      actionJson = ruleAdvancePct.trim()
        ? { advance_pct: Number(ruleAdvancePct) }
        : { advance_minor: Math.round((Number(ruleAdvanceInr) || 500) * 100) };
    } else if (ruleType === 'max_negotiable_discount') {
      actionJson = { max_discount_pct: Number(ruleMaxDiscPct) || 5 };
    } else if (ruleType === 'approval_threshold') {
      conditionJson = { min_total_minor: Math.round((Number(ruleAdvanceInr) || 50000) * 100) };
    }

    await apiRequest(
      '/api/v1/commerce/rules',
      {
        method: 'POST',
        body: JSON.stringify({
          name: ruleName.trim(),
          rule_type: ruleType,
          applies_to_item_type: ruleApplies,
          condition_json: conditionJson,
          action_json: actionJson,
        }),
      },
      token,
    );
    setRuleName('');
    onNotice('Deterministic business rule created!');
    await loadAll();
  }

  async function handleRunEvalTest(e: FormEvent) {
    e.preventDefault();
    const sampleItem = items[0];
    const lineItems = sampleItem
      ? [
          {
            title: sampleItem.name,
            sku_code: sampleItem.sku_code,
            qty: Number(testQty) || 1,
            unit: sampleItem.unit,
            unit_price_minor: sampleItem.base_price_minor,
            tax_rate_bps: sampleItem.tax_rate_bps,
          },
        ]
      : [{ title: 'Sample Item', qty: Number(testQty) || 1, unit_price_minor: 100000, tax_rate_bps: 1800 }];

    const res = await apiRequest<unknown>(
      '/api/v1/commerce/evaluate',
      {
        method: 'POST',
        body: JSON.stringify({
          domain_adapter: starterDomain,
          item_type: sampleItem?.item_type || 'all',
          context: {
            city: testCity,
            qty: Number(testQty) || 1,
            requested_discount_pct: Number(testDiscPct) || 0,
          },
          line_items: lineItems,
        }),
      },
      token,
    );
    setTestResult(JSON.stringify(res, null, 2));
  }

  async function handleCreateApiKey(e: FormEvent) {
    e.preventDefault();
    const res = await apiRequest<{ api_key: string; name: string }>(
      '/api/v1/commerce/api-keys',
      {
        method: 'POST',
        body: JSON.stringify({
          name: keyName.trim(),
          role_scope: keyScope,
          scopes: keyScope === 'admin' ? ['mcp:*', 'commerce:*'] : keyScope === 'operator' ? ['mcp:read', 'commerce:write'] : ['mcp:read'],
        }),
      },
      token,
    );
    setCreatedKeySecret(res.api_key);
    setKeyName('');
    onNotice(`API Key "${res.name}" created. Copy it now — it will not be shown again!`);
    await loadAll();
  }

  if (!hasTenantContext) {
    return (
      <div className="card">
        <p style={{ margin: 0, color: '#64748b' }}>Select or switch to a tenant first to manage Catalog &amp; Business Rules.</p>
      </div>
    );
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h2 className="page-title">Catalog, Pricing &amp; Business Rules</h2>
          <p className="page-subtitle">
            Universal industry-agnostic products, services, apps, rate cards, deterministic rules, and scoped MCP API keys.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <select value={starterDomain} onChange={(e) => setStarterDomain(e.target.value)} style={{ fontSize: 12, padding: '6px 8px' }}>
            {STARTER_DOMAINS.map((d) => (
              <option key={d.key} value={d.key}>{d.label}</option>
            ))}
          </select>
          <button type="button" className="btn btn-primary" onClick={() => void handleSeedStarter()}>
            + 1-Click Starter Pack
          </button>
        </div>
      </div>

      <div style={{ display: 'flex', gap: 8, marginBottom: 14, flexWrap: 'wrap' }}>
        <button type="button" className={`btn ${subTab === 'catalog' ? 'btn-primary' : ''}`} onClick={() => setSubTab('catalog')}>
          Catalog Items ({items.length})
        </button>
        <button type="button" className={`btn ${subTab === 'rules' ? 'btn-primary' : ''}`} onClick={() => setSubTab('rules')}>
          Business Rules ({rules.length})
        </button>
        <button type="button" className={`btn ${subTab === 'quotes' ? 'btn-primary' : ''}`} onClick={() => setSubTab('quotes')}>
          Quotations ({quotes.length})
        </button>
        <button type="button" className={`btn ${subTab === 'invoices' ? 'btn-primary' : ''}`} onClick={() => setSubTab('invoices')}>
          Tax Invoices ({invoices.length})
        </button>
        <button type="button" className={`btn ${subTab === 'tester' ? 'btn-primary' : ''}`} onClick={() => setSubTab('tester')}>
          Rule &amp; Quote Math Tester
        </button>
        <button type="button" className={`btn ${subTab === 'keys' ? 'btn-primary' : ''}`} onClick={() => setSubTab('keys')}>
          Scoped MCP / API Keys ({apiKeys.filter((k) => k.is_active).length})
        </button>
      </div>

      {subTab === 'catalog' && (
        <div className="grid-2">
          <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
            <div style={{ padding: 10, borderBottom: '1px solid #e2e8f0' }}>
              <input value={searchQ} onChange={(e) => setSearchQ(e.target.value)} placeholder="Search SKU, product, service, app..." style={{ width: '100%' }} />
            </div>
            <table className="data-table">
              <thead>
                <tr><th>Item</th><th>Type / Mode</th><th>Price &amp; Tax</th><th>Stock</th><th>Actions</th></tr>
              </thead>
              <tbody>
                {items.map((it) => (
                  <tr key={it.id}>
                    <td>
                      <code>{it.sku_code}</code>
                      <div><strong>{it.name}</strong></div>
                      <div style={{ fontSize: 11, color: '#64748b' }}>{it.category} • per {it.unit}</div>
                    </td>
                    <td>
                      <span className="badge">{it.item_type}</span>
                      <div style={{ fontSize: 11, color: '#64748b', marginTop: 3 }}>{it.checkout_mode}</div>
                    </td>
                    <td>
                      <strong>{it.currency} {it.price_major.toLocaleString()}</strong>
                      <div style={{ fontSize: 11, color: '#64748b' }}>GST {it.tax_pct}% {it.hsn_sac_code ? `(${it.hsn_sac_code})` : ''}</div>
                    </td>
                    <td>{it.stock_qty === null ? 'Unlimited' : it.stock_qty}</td>
                    <td>
                      <button
                        type="button"
                        className="btn-danger"
                        style={{ fontSize: 11, padding: '3px 8px' }}
                        onClick={async () => {
                          await apiRequest(`/api/v1/commerce/catalog/${it.id}`, { method: 'DELETE' }, token);
                          onNotice(`Deleted ${it.name}`);
                          await loadAll();
                        }}
                      >
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
                {items.length === 0 && (
                  <tr><td colSpan={5} style={{ textAlign: 'center', padding: 20, color: '#64748b' }}>No catalog items yet. Add one or click "1-Click Starter Pack".</td></tr>
                )}
              </tbody>
            </table>
          </div>

          <form onSubmit={handleAddCatalog} className="card" style={{ display: 'grid', gap: 8, height: 'fit-content' }}>
            <h3 style={{ marginTop: 0 }}>+ Add Product / Service / App / Rate</h3>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              <input value={sku} onChange={(e) => setSku(e.target.value)} placeholder="SKU (e.g. SHOE-01)" required />
              <select value={itemType} onChange={(e) => setItemType(e.target.value)}>
                <option value="product">Product (Shoes, Goods)</option>
                <option value="app">Mobile App / Software</option>
                <option value="service">Service / Agency</option>
                <option value="rate_card">Rate Card (Cab / Fleet)</option>
                <option value="package">Package (Clinic / Tour / Loan)</option>
                <option value="subscription">Subscription</option>
              </select>
            </div>
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Item Name" required />
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 8 }}>
              <input value={priceInr} onChange={(e) => setPriceInr(e.target.value)} type="number" step="0.01" placeholder="Price (INR)" required />
              <input value={gstPct} onChange={(e) => setGstPct(e.target.value)} type="number" step="0.5" placeholder="GST %" />
              <input value={unit} onChange={(e) => setUnit(e.target.value)} placeholder="Unit (pair/km/visit)" />
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 8 }}>
              <input value={category} onChange={(e) => setCategory(e.target.value)} placeholder="Category" />
              <input value={hsn} onChange={(e) => setHsn(e.target.value)} placeholder="HSN / SAC" />
              <input value={stock} onChange={(e) => setStock(e.target.value)} type="number" placeholder="Stock (blank=∞)" />
            </div>
            <select value={checkoutMode} onChange={(e) => setCheckoutMode(e.target.value)}>
              <option value="quote_first">Quote First → Pay</option>
              <option value="instant_pay">Instant Payment Checkout</option>
              <option value="booking_advance">Booking with Advance</option>
              <option value="app_install">App Install + License</option>
            </select>
            {itemType === 'app' && (
              <>
                <input value={androidUrl} onChange={(e) => setAndroidUrl(e.target.value)} placeholder="Google Play Store URL" />
                <input value={iosUrl} onChange={(e) => setIosUrl(e.target.value)} placeholder="Apple App Store URL" />
              </>
            )}
            <button type="submit" className="btn btn-primary">Save Catalog Item</button>
          </form>
        </div>
      )}

      {subTab === 'rules' && (
        <div className="grid-2">
          <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
            <table className="data-table">
              <thead>
                <tr><th>Rule</th><th>Type</th><th>Condition / Action</th><th>Actions</th></tr>
              </thead>
              <tbody>
                {rules.map((r) => (
                  <tr key={r.id}>
                    <td><strong>{r.name}</strong><div style={{ fontSize: 11, color: '#64748b' }}>Applies: {r.applies_to_item_type}</div></td>
                    <td><span className="badge">{r.rule_type}</span></td>
                    <td style={{ fontSize: 11 }}><code>{JSON.stringify({ if: r.condition_json, do: r.action_json })}</code></td>
                    <td>
                      <button
                        type="button"
                        className="btn-danger"
                        style={{ fontSize: 11, padding: '3px 8px' }}
                        onClick={async () => {
                          await apiRequest(`/api/v1/commerce/rules/${r.id}`, { method: 'DELETE' }, token);
                          onNotice(`Deleted rule "${r.name}"`);
                          await loadAll();
                        }}
                      >
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
                {rules.length === 0 && (
                  <tr><td colSpan={4} style={{ textAlign: 'center', padding: 20, color: '#64748b' }}>No deterministic business rules configured yet.</td></tr>
                )}
              </tbody>
            </table>
          </div>

          <form onSubmit={handleAddRule} className="card" style={{ display: 'grid', gap: 8, height: 'fit-content' }}>
            <h3 style={{ marginTop: 0 }}>+ Add Business Rule</h3>
            <input value={ruleName} onChange={(e) => setRuleName(e.target.value)} placeholder="Rule Name (e.g. Delhi Only Zone)" required />
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              <select value={ruleType} onChange={(e) => setRuleType(e.target.value)}>
                <option value="service_zone">Service Zone (Allowed Cities)</option>
                <option value="advance_policy">Advance Payment Policy</option>
                <option value="bulk_discount">Bulk Quantity Discount</option>
                <option value="max_negotiable_discount">Max AI Negotiable Discount</option>
                <option value="approval_threshold">Owner Approval Threshold</option>
              </select>
              <select value={ruleApplies} onChange={(e) => setRuleApplies(e.target.value)}>
                <option value="all">All Item Types</option>
                <option value="product">Products</option>
                <option value="app">Apps</option>
                <option value="rate_card">Rate Cards</option>
                <option value="service">Services</option>
                <option value="package">Packages</option>
              </select>
            </div>
            {ruleType === 'service_zone' && (
              <input value={ruleCities} onChange={(e) => setRuleCities(e.target.value)} placeholder="Allowed Cities (comma-separated)" />
            )}
            {ruleType === 'bulk_discount' && (
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                <input value={ruleMinQty} onChange={(e) => setRuleMinQty(e.target.value)} type="number" placeholder="Min Qty" />
                <input value={ruleDiscountPct} onChange={(e) => setRuleDiscountPct(e.target.value)} type="number" placeholder="Discount %" />
              </div>
            )}
            {ruleType === 'advance_policy' && (
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                <input value={ruleAdvanceInr} onChange={(e) => setRuleAdvanceInr(e.target.value)} type="number" placeholder="Fixed Advance (INR)" />
                <input value={ruleAdvancePct} onChange={(e) => setRuleAdvancePct(e.target.value)} type="number" placeholder="OR Advance %" />
              </div>
            )}
            {ruleType === 'max_negotiable_discount' && (
              <input value={ruleMaxDiscPct} onChange={(e) => setRuleMaxDiscPct(e.target.value)} type="number" placeholder="Max Auto Discount %" />
            )}
            {ruleType === 'approval_threshold' && (
              <input value={ruleAdvanceInr} onChange={(e) => setRuleAdvanceInr(e.target.value)} type="number" placeholder="Threshold Amount (INR)" />
            )}
            <button type="submit" className="btn btn-primary">Create Rule</button>
          </form>
        </div>
      )}

      {subTab === 'quotes' && (
        <div className="grid-2">
          <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
            <table className="data-table">
              <thead>
                <tr><th>Quote</th><th>Customer</th><th>Total / Advance</th><th>Status</th><th>Actions</th></tr>
              </thead>
              <tbody>
                {quotes.map((q) => (
                  <tr key={q.id}>
                    <td><code>{q.quote_number}</code> <span className="badge">v{q.version}</span></td>
                    <td><strong>{q.customer_name || 'Customer'}</strong><div style={{ fontSize: 11, color: '#64748b' }}>{q.customer_email || q.customer_phone}</div></td>
                    <td>
                      <strong>{q.currency} {(q.total_minor / 100).toLocaleString()}</strong>
                      <div style={{ fontSize: 11, color: '#64748b' }}>Advance: {q.currency} {(q.advance_due_minor / 100).toLocaleString()}</div>
                    </td>
                    <td><span className={`badge ${q.status === 'paid' ? 'badge-ok' : ''}`}>{q.status}</span></td>
                    <td style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      {q.pdf_url && (
                        <a className="btn" style={{ fontSize: 11, padding: '3px 8px', textDecoration: 'none' }} href={`${API_BASE}${q.pdf_url}`} target="_blank" rel="noreferrer">
                          PDF
                        </a>
                      )}
                      {q.status !== 'paid' && (
                        <button
                          type="button"
                          className="btn btn-primary"
                          style={{ fontSize: 11, padding: '3px 8px' }}
                          onClick={async () => {
                            const res = await apiRequest<{ invoice_number?: string }>(`/api/v1/commerce/quotations/${q.id}/mark-paid`, {
                              method: 'POST',
                              body: JSON.stringify({ amount_minor: q.total_minor, reference_note: 'Marked paid via Admin' }),
                            }, token);
                            onNotice(`Settled ${q.quote_number} -> Issued Invoice ${res.invoice_number || ''}!`);
                            await loadAll();
                          }}
                        >
                          Mark Paid &amp; Invoice
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {quotes.length === 0 && (
                  <tr><td colSpan={5} style={{ textAlign: 'center', padding: 20, color: '#64748b' }}>No quotations created yet.</td></tr>
                )}
              </tbody>
            </table>
          </div>

          <form
            onSubmit={async (e) => {
              e.preventDefault();
              const res = await apiRequest<{ quote_number: string }>(
                '/api/v1/commerce/quotations',
                {
                  method: 'POST',
                  body: JSON.stringify({
                    domain_adapter: starterDomain,
                    customer_name: qCustName,
                    customer_email: qCustEmail,
                    customer_phone: qCustPhone,
                    items: [{ sku_code: qSku, qty: Number(qQty) || 1 }],
                    create_payment_link: true,
                    send_email: qSendEmail,
                  }),
                },
                token,
              );
              setQCustName('');
              setQCustEmail('');
              setQCustPhone('');
              onNotice(`Created Quotation ${res.quote_number} with PDF & Payment Link!`);
              await loadAll();
            }}
            className="card"
            style={{ display: 'grid', gap: 8, height: 'fit-content' }}
          >
            <h3 style={{ marginTop: 0 }}>+ Create Branded Quotation</h3>
            <input value={qCustName} onChange={(e) => setQCustName(e.target.value)} placeholder="Customer Name" required />
            <input value={qCustEmail} onChange={(e) => setQCustEmail(e.target.value)} type="email" placeholder="Customer Email (for PDF delivery)" />
            <input value={qCustPhone} onChange={(e) => setQCustPhone(e.target.value)} placeholder="Customer Mobile" />
            <div style={{ display: 'grid', gridTemplateColumns: '2fr 1fr', gap: 8 }}>
              <select value={qSku} onChange={(e) => setQSku(e.target.value)} required>
                <option value="">Select Catalog Item</option>
                {items.map((it) => (
                  <option key={it.id} value={it.sku_code}>{it.name} ({it.currency} {it.price_major})</option>
                ))}
              </select>
              <input value={qQty} onChange={(e) => setQQty(e.target.value)} type="number" min={1} placeholder="Qty" required />
            </div>
            <label style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 12 }}>
              <input type="checkbox" checked={qSendEmail} onChange={(e) => setQSendEmail(e.target.checked)} />
              Email Quote PDF &amp; Payment Link automatically
            </label>
            <button type="submit" className="btn btn-primary" disabled={!qSku}>Generate Quote + Payment Link</button>
          </form>
        </div>
      )}

      {subTab === 'invoices' && (
        <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <div style={{ padding: 10, borderBottom: '1px solid #e2e8f0', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <strong>Issued Customer Tax Invoices &amp; Receipts</strong>
            <button
              type="button"
              className="btn"
              onClick={async () => {
                const res = await apiRequest<{ download_url: string; count: number }>('/api/v1/commerce/invoices/export/gst-csv', {}, token);
                window.open(`${API_BASE}${res.download_url}`, '_blank', 'noopener,noreferrer');
                onNotice(`Exported ${res.count} GST invoice(s) to CSV.`);
              }}
            >
              Export GST CSV
            </button>
          </div>
          <table className="data-table">
            <thead>
              <tr><th>Invoice No</th><th>Buyer</th><th>Total / GST</th><th>Paid / Balance</th><th>Status</th><th>PDF</th></tr>
            </thead>
            <tbody>
              {invoices.map((inv) => (
                <tr key={inv.id}>
                  <td><code>{inv.invoice_number}</code><div style={{ fontSize: 11, color: '#64748b' }}>{inv.invoice_type}</div></td>
                  <td><strong>{inv.buyer?.name || 'Customer'}</strong><div style={{ fontSize: 11, color: '#64748b' }}>{inv.buyer?.email || inv.buyer?.phone}</div></td>
                  <td><strong>{inv.currency} {(inv.total_minor / 100).toLocaleString()}</strong><div style={{ fontSize: 11, color: '#64748b' }}>GST: {(inv.tax_minor / 100).toLocaleString()}</div></td>
                  <td>Paid: {(inv.paid_minor / 100).toLocaleString()}<div style={{ fontSize: 11, color: '#64748b' }}>Due: {(inv.balance_due_minor / 100).toLocaleString()}</div></td>
                  <td><span className={`badge ${inv.status === 'paid' ? 'badge-ok' : 'badge-warn'}`}>{inv.status}</span></td>
                  <td>
                    {inv.pdf_url && (
                      <a className="btn" style={{ fontSize: 11, padding: '3px 8px', textDecoration: 'none' }} href={`${API_BASE}${inv.pdf_url}`} target="_blank" rel="noreferrer">
                        Download PDF
                      </a>
                    )}
                  </td>
                </tr>
              ))}
              {invoices.length === 0 && (
                <tr><td colSpan={6} style={{ textAlign: 'center', padding: 20, color: '#64748b' }}>No invoices issued yet. Settling a quotation automatically generates a Tax Invoice PDF!</td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {subTab === 'tester' && (
        <div className="card" style={{ display: 'grid', gap: 10 }}>
          <h3 style={{ marginTop: 0 }}>Deterministic Rule + GST Quote Preview</h3>
          <form onSubmit={handleRunEvalTest} style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <input value={testCity} onChange={(e) => setTestCity(e.target.value)} placeholder="City (e.g. Delhi / Mumbai)" />
            <input value={testQty} onChange={(e) => setTestQty(e.target.value)} type="number" placeholder="Qty" style={{ width: 90 }} />
            <input value={testDiscPct} onChange={(e) => setTestDiscPct(e.target.value)} type="number" placeholder="Extra Disc %" style={{ width: 120 }} />
            <button type="submit" className="btn btn-primary">Evaluate Rules &amp; Math</button>
          </form>
          {testResult && (
            <pre style={{ background: '#0f172a', color: '#e2e8f0', padding: 12, borderRadius: 8, overflowX: 'auto', fontSize: 12 }}>
              {testResult}
            </pre>
          )}
        </div>
      )}

      {subTab === 'keys' && (
        <div className="grid-2">
          <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
            <table className="data-table">
              <thead>
                <tr><th>Name</th><th>Prefix</th><th>Scope</th><th>Status</th><th>Action</th></tr>
              </thead>
              <tbody>
                {apiKeys.map((k) => (
                  <tr key={k.id}>
                    <td><strong>{k.name}</strong></td>
                    <td><code>{k.key_prefix}...</code></td>
                    <td><span className="badge">{k.role_scope}</span></td>
                    <td><span className={`badge ${k.is_active ? 'badge-ok' : 'badge-warn'}`}>{k.is_active ? 'Active' : 'Revoked'}</span></td>
                    <td>
                      {k.is_active && (
                        <button
                          type="button"
                          className="btn-danger"
                          style={{ fontSize: 11, padding: '3px 8px' }}
                          onClick={async () => {
                            await apiRequest(`/api/v1/commerce/api-keys/${k.id}`, { method: 'DELETE' }, token);
                            onNotice(`Revoked key "${k.name}"`);
                            await loadAll();
                          }}
                        >
                          Revoke
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {apiKeys.length === 0 && (
                  <tr><td colSpan={5} style={{ textAlign: 'center', padding: 20, color: '#64748b' }}>No scoped MCP/API keys generated yet.</td></tr>
                )}
              </tbody>
            </table>
          </div>

          <form onSubmit={handleCreateApiKey} className="card" style={{ display: 'grid', gap: 10, height: 'fit-content' }}>
            <h3 style={{ marginTop: 0 }}>+ Generate Scoped MCP / API Key</h3>
            <input value={keyName} onChange={(e) => setKeyName(e.target.value)} placeholder="Key Label (e.g. Claude Desktop Ops)" required />
            <select value={keyScope} onChange={(e) => setKeyScope(e.target.value as 'read' | 'operator' | 'admin')}>
              <option value="read">Read-Only (Knowledge &amp; Catalog)</option>
              <option value="operator">Operator (Quotes, Records, Payments)</option>
              <option value="admin">Admin (Full Scoped Access)</option>
            </select>
            <button type="submit" className="btn btn-primary">Generate Key</button>
            {createdKeySecret && (
              <div style={{ background: '#fefce8', border: '1px solid #fde047', padding: 10, borderRadius: 8, fontSize: 12 }}>
                <strong>Copy this secret now (shown once):</strong>
                <div style={{ marginTop: 4, wordBreak: 'break-all' }}><code>{createdKeySecret}</code></div>
              </div>
            )}

            <div style={{ marginTop: 6, padding: 12, borderRadius: 10, background: '#f8fafc', border: '1px solid #e2e8f0', fontSize: 12 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                <strong>Connect External AI (MCP v2 / A2A)</strong>
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  onClick={() => {
                    const endpoint = `${window.location.origin.replace(':5173', ':8000')}/mcp/v2`;
                    const cfg = JSON.stringify(
                      {
                        mcpServers: {
                          'agentos-business-brain': {
                            url: endpoint,
                            headers: {
                              Authorization: `Bearer ${createdKeySecret || '<PASTE_YOUR_ag_mcp_live_KEY>'}`,
                            },
                          },
                        },
                      },
                      null,
                      2
                    );
                    void navigator.clipboard?.writeText(cfg);
                    onNotice('Copied Claude / Codex / Antigravity MCP v2 JSON config!');
                  }}
                >
                  Copy Claude / Codex / Antigravity Config
                </button>
              </div>
              <div style={{ color: '#475569', lineHeight: 1.45 }}>
                Endpoint: <code>{window.location.origin.replace(':5173', ':8000')}/mcp/v2</code><br />
                Exposes <code>business://brain</code>, <code>business://records/schema</code>, <code>business://analytics/today</code>, and 12 live commerce/API tools.
              </div>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
