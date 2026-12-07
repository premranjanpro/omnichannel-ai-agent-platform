import React from 'react';

function renderInline(text: string): React.ReactNode[] {
  // Split on **bold** and `code` cleanly without using dangerouslySetInnerHTML
  const tokens = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return tokens.map((tok, i) => {
    if (tok.startsWith('**') && tok.endsWith('**') && tok.length > 4) {
      return <strong key={i}>{tok.slice(2, -2)}</strong>;
    }
    if (tok.startsWith('`') && tok.endsWith('`') && tok.length > 2) {
      return (
        <code
          key={i}
          style={{
            background: '#f1f5f9',
            padding: '1px 5px',
            borderRadius: 4,
            fontSize: '0.9em',
            fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
          }}
        >
          {tok.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={i}>{tok}</React.Fragment>;
  });
}

function parsePipeRow(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((c) => c.trim());
}

function isSeparatorRow(line: string): boolean {
  const cleaned = line.trim().replace(/\|/g, '').replace(/-/g, '').replace(/:/g, '').trim();
  return cleaned.length === 0 && line.includes('-');
}

export default function FormattedMessage({ text }: { text: string }) {
  const lines = (text || '').split(/\r?\n/);
  const blocks: React.ReactNode[] = [];
  let idx = 0;

  while (idx < lines.length) {
    const line = lines[idx];
    const trimmed = line.trim();

    // Detect Markdown table block: header row followed by |---|---| separator row
    if (
      trimmed.startsWith('|') &&
      idx + 1 < lines.length &&
      lines[idx + 1].trim().startsWith('|') &&
      isSeparatorRow(lines[idx + 1])
    ) {
      const headers = parsePipeRow(line);
      idx += 2;
      const rows: string[][] = [];
      while (idx < lines.length && lines[idx].trim().startsWith('|')) {
        rows.push(parsePipeRow(lines[idx]));
        idx += 1;
      }
      blocks.push(
        <div key={`tbl-${idx}`} style={{ overflowX: 'auto', margin: '8px 0' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
            <thead>
              <tr style={{ background: '#f8fafc', borderBottom: '1px solid #cbd5e1' }}>
                {headers.map((h, hi) => (
                  <th
                    key={hi}
                    style={{ textAlign: 'left', padding: '6px 8px', fontWeight: 700, color: '#0f172a' }}
                  >
                    {renderInline(h)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri} style={{ borderBottom: '1px solid #e2e8f0' }}>
                  {headers.map((_, ci) => (
                    <td key={ci} style={{ padding: '6px 8px', color: '#334155', verticalAlign: 'top' }}>
                      {renderInline(r[ci] || '')}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Bullet / numbered lists
    if (/^[-*•]\s+/.test(trimmed) || /^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      const isOrdered = /^\d+\.\s+/.test(trimmed);
      while (
        idx < lines.length &&
        (/^[-*•]\s+/.test(lines[idx].trim()) || /^\d+\.\s+/.test(lines[idx].trim()))
      ) {
        items.push(lines[idx].trim().replace(/^([-*•]|\d+\.)\s+/, ''));
        idx += 1;
      }
      const ListTag = isOrdered ? 'ol' : 'ul';
      blocks.push(
        <ListTag key={`list-${idx}`} style={{ margin: '6px 0', paddingLeft: 20 }}>
          {items.map((it, li) => (
            <li key={li} style={{ marginBottom: 3, lineHeight: 1.45 }}>
              {renderInline(it)}
            </li>
          ))}
        </ListTag>
      );
      continue;
    }

    // Markdown headings
    if (/^#{1,4}\s+/.test(trimmed)) {
      const headingText = trimmed.replace(/^#{1,4}\s+/, '');
      blocks.push(
        <div key={`h-${idx}`} style={{ fontWeight: 700, fontSize: 14, margin: '8px 0 4px', color: '#0f172a' }}>
          {renderInline(headingText)}
        </div>
      );
      idx += 1;
      continue;
    }

    // Empty line -> small spacing
    if (!trimmed) {
      blocks.push(<div key={`sp-${idx}`} style={{ height: 6 }} />);
      idx += 1;
      continue;
    }

    blocks.push(
      <div key={`p-${idx}`} style={{ lineHeight: 1.5 }}>
        {renderInline(line)}
      </div>
    );
    idx += 1;
  }

  return <div>{blocks}</div>;
}
