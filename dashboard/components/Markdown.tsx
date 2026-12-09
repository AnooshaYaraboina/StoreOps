// A tiny, safe markdown renderer for agent answers: paragraphs, line breaks, bullet and
// numbered lists, **bold**, *italic* and `code`. Everything is rendered as React text
// nodes - no HTML from the server is ever injected.
import type { ReactNode } from "react";

function inline(text: string, keyBase: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const tok = m[0];
    const k = `${keyBase}-${i++}`;
    if (tok.startsWith("**")) out.push(<strong key={k}>{tok.slice(2, -2)}</strong>);
    else if (tok.startsWith("`")) out.push(<code key={k}>{tok.slice(1, -1)}</code>);
    else out.push(<em key={k}>{tok.slice(1, -1)}</em>);
    last = m.index + tok.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

type Block = { type: "p"; lines: string[] } | { type: "ul" | "ol"; items: string[] } | { type: "h"; text: string };

function parse(src: string): Block[] {
  const blocks: Block[] = [];
  let cur: Block | null = null;
  const flush = () => {
    if (cur) blocks.push(cur);
    cur = null;
  };
  for (const raw of src.replace(/\r\n/g, "\n").split("\n")) {
    const line = raw.trimEnd();
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line);
    const numbered = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    const heading = /^\s*#{1,6}\s+(.*)$/.exec(line);
    if (!line.trim()) {
      flush();
    } else if (heading) {
      flush();
      blocks.push({ type: "h", text: heading[1] });
    } else if (bullet || numbered) {
      const type = bullet ? "ul" : "ol";
      const text = (bullet || numbered)![1];
      if (cur && cur.type === type) cur.items.push(text);
      else {
        flush();
        cur = { type, items: [text] };
      }
    } else if (cur && (cur.type === "ul" || cur.type === "ol") && /^\s{2,}/.test(raw)) {
      cur.items[cur.items.length - 1] += " " + line.trim();
    } else {
      if (cur && cur.type === "p") cur.lines.push(line);
      else {
        flush();
        cur = { type: "p", lines: [line] };
      }
    }
  }
  flush();
  return blocks;
}

export default function Markdown({ text, className }: { text: string | null | undefined; className?: string }) {
  if (!text) return null;
  return (
    <div className={`md ${className || ""}`}>
      {parse(text).map((b, bi) => {
        if (b.type === "h") return <p key={bi} className="md-h">{inline(b.text, `h${bi}`)}</p>;
        if (b.type === "p")
          return (
            <p key={bi}>
              {b.lines.map((l, li) => (
                <span key={li}>
                  {li > 0 && <br />}
                  {inline(l, `${bi}-${li}`)}
                </span>
              ))}
            </p>
          );
        const Tag = b.type;
        return (
          <Tag key={bi}>
            {b.items.map((it, ii) => (
              <li key={ii}>{inline(it, `${bi}-${ii}`)}</li>
            ))}
          </Tag>
        );
      })}
    </div>
  );
}
