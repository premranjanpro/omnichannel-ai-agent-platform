import { ApprovalItem } from '../types/admin';

interface ApprovalsPageProps {
  approvals: ApprovalItem[];
  onDecide: (approvalId: string, decision: 'approve' | 'reject') => void;
}

export default function ApprovalsPage({ approvals, onDecide }: ApprovalsPageProps) {
  return (
    <div className="card">
      <h3 style={{ marginTop: 0 }}>Human-in-the-Loop Tool Approvals ({approvals.length})</h3>
      <table className="data-table">
        <thead>
          <tr><th>Tool</th><th>Status</th><th>Arguments</th><th>Action</th></tr>
        </thead>
        <tbody>
          {approvals.map((a) => (
            <tr key={a.id}>
              <td><code>{a.tool_name}</code></td>
              <td><span className={`badge ${a.status === 'pending' ? 'badge-warn' : 'badge-ok'}`}>{a.status}</span></td>
              <td><code>{JSON.stringify(a.arguments_json || {})}</code></td>
              <td style={{ display: 'flex', gap: 6 }}>
                {a.status === 'pending' && (
                  <>
                    <button className="btn btn-success" onClick={() => onDecide(a.id, 'approve')}>Approve</button>
                    <button className="btn btn-danger" onClick={() => onDecide(a.id, 'reject')}>Reject</button>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

