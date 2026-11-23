import React from "react";

/** Minimal Markdown renderer for generated reports (headings, lists, tables, quotes, inline code/bold/italic). */
function inline(s: string): React.ReactNode[] {
  const parts = s.split(/(`[^`]+`|\*\*[^*]+\*\*|_[^_]+_)/g).filter(Boolean);
  return parts.map((p, i) => {
    if (p.startsWith("`")) return <code key={i} className="num rounded bg-slate-100 px-1 text-[0.85em] dark:bg-ink-800">{p.slice(1, -1)}</code>;
    if (p.startsWith("**")) return <strong key={i}>{p.slice(2, -2)}</strong>;
    if (p.startsWith("_") && p.endsWith("_") && p.length > 2) return <em key={i} className="text-slate-500">{p.slice(1, -1)}</em>;
    return <React.Fragment key={i}>{p}</React.Fragment>;
  });
}

export function Markdown({ text }: { text: string }) {
  const lines = text.split("\n");
  const out: React.ReactNode[] = [];
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (l.startsWith("|")) {
      const rows: string[][] = [];
      while (i < lines.length && lines[i].startsWith("|")) {
        if (!/^\|[-\s|:]+\|?$/.test(lines[i])) rows.push(lines[i].split("|").slice(1, -1).map((c) => c.trim()));
        i++;
      }
      out.push(
        <div key={i} className="my-3 overflow-x-auto"><table className="w-full text-xs">
          <thead><tr>{rows[0].map((c, j) => <th key={j} className="border-b border-slate-200 px-2 py-1.5 text-left font-medium dark:border-ink-700">{inline(c)}</th>)}</tr></thead>
          <tbody>{rows.slice(1).map((r, k) => <tr key={k} className="border-b border-slate-100 dark:border-ink-800">{r.map((c, j) => <td key={j} className="num px-2 py-1.5">{inline(c)}</td>)}</tr>)}</tbody>
        </table></div>
      );
      continue;
    }
    if (l.startsWith("- ")) {
      const items: string[] = [];
      while (i < lines.length && lines[i].startsWith("- ")) items.push(lines[i++].slice(2));
      out.push(<ul key={i} className="my-2 list-disc space-y-1 pl-5 text-sm">{items.map((t, k) => <li key={k}>{inline(t)}</li>)}</ul>);
      continue;
    }
    if (l.startsWith("# ")) out.push(<h1 key={i} className="mb-1 mt-2 text-xl font-semibold">{inline(l.slice(2))}</h1>);
    else if (l.startsWith("## ")) out.push(<h2 key={i} className="mb-1 mt-6 border-b border-slate-200 pb-1 text-base font-semibold dark:border-ink-700">{inline(l.slice(3))}</h2>);
    else if (l.startsWith("### ")) out.push(<h3 key={i} className="mb-1 mt-4 text-sm font-semibold text-teal-700 dark:text-signal">{inline(l.slice(4))}</h3>);
    else if (l.startsWith("> ")) out.push(<blockquote key={i} className="my-3 rounded-r border-l-2 border-amberx bg-amber-400/5 px-3 py-2 text-sm">{inline(l.slice(2))}</blockquote>);
    else if (l.trim()) out.push(<p key={i} className="my-1.5 text-sm leading-relaxed">{inline(l)}</p>);
    i++;
  }
  return <div>{out}</div>;
}
