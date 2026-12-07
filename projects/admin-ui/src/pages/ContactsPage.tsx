import { ContactItem } from '../types/admin';

interface ContactsPageProps {
  contacts: ContactItem[];
}

export default function ContactsPage({ contacts }: ContactsPageProps) {
  return (
    <div>
      <h3>WhatsApp &amp; Omnichannel Contacts ({contacts.length})</h3>
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead>
          <tr style={{ textAlign: 'left', borderBottom: '1px solid #e5e7eb' }}>
            <th>Channel</th><th>Name</th><th>Phone / ID</th><th>Last Message</th><th>Unread</th>
          </tr>
        </thead>
        <tbody>
          {contacts.map((c) => (
            <tr key={c.id} style={{ borderBottom: '1px solid #f1f5f9' }}>
              <td style={{ padding: 8 }}><code>{c.channel}</code></td>
              <td>{c.display_name}</td>
              <td>{c.phone_e164 || '-'}</td>
              <td>{c.last_message_preview}</td>
              <td>{c.unread_count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

