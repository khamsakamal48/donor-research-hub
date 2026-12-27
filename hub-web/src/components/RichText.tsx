// Text written by Claude: bullets, numbered points, headings and **bold**, drawn as such instead of as raw symbols.
// It builds React elements, never HTML, so nothing in the text can run.
import type { ReactNode } from "react";

function inline(s: string): ReactNode[] {
  return s.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((x, i) =>
    /^\*\*[^*]+\*\*$/.test(x) ? <strong key={i}>{x.slice(2, -2)}</strong> : /^`[^`]+`$/.test(x) ? <code key={i}>{x.slice(1, -1)}</code> : x);
}

type Item = { text: string; sub: string[] };
type Part = { kind: "p"; text: string } | { kind: "h"; text: string } | { kind: "ul"; items: Item[] } | { kind: "ol"; items: Item[] };

function parse(text: string): Part[] {
  const out: Part[] = [];
  let gap = true;
  for (const line of text.split("\n")) {
    if (!line.trim()) { gap = true; continue; }
    const last = out[out.length - 1];
    const m = /^(\s*)(?:([-*\u2022])|\d+[.)])\s+(.*)$/.exec(line);
    if (m) {
      const kind = m[2] ? "ul" : "ol";
      if (m[1].length >= 2 && last && (last.kind === "ul" || last.kind === "ol")) last.items[last.items.length - 1].sub.push(m[3]);
      else if (last && last.kind === kind) last.items.push({ text: m[3], sub: [] });
      else out.push({ kind, items: [{ text: m[3], sub: [] }] });
    } else if (/^#{1,6}\s/.test(line)) out.push({ kind: "h", text: line.replace(/^#+\s+/, "") });
    else if (!gap && last?.kind === "p") last.text += `\n${line}`;
    else if (!gap && last && (last.kind === "ul" || last.kind === "ol")) last.items[last.items.length - 1].text += ` ${line.trim()}`;
    else out.push({ kind: "p", text: line });
    gap = false;
  }
  return out;
}

export default function RichText({ text, className = "" }: { text: string; className?: string }) {
  return (
    <div className={`rich ${className}`}>
      {parse(text).map((p, i) => {
        if (p.kind === "p") return <p key={i}>{inline(p.text)}</p>;
        if (p.kind === "h") return <p key={i}><strong>{inline(p.text)}</strong></p>;
        const List = p.kind;
        return (
          <List key={i}>
            {p.items.map((x, j) => (
              <li key={j}>{inline(x.text)}{x.sub.length > 0 && <ul>{x.sub.map((s, k) => <li key={k}>{inline(s)}</li>)}</ul>}</li>
            ))}
          </List>
        );
      })}
    </div>
  );
}
