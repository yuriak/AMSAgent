import { memo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { SourceTarget, WorkspaceFile } from "./types";
const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
export function linkCitations(text: string, files: WorkspaceFile[]) {
  const names = new Map<string, string>();
  for (const f of files) {
    names.set(f.path, f.path);
    const base = f.path.split("/").at(-1)!;
    if (files.filter((x) => x.path.split("/").at(-1) === base).length === 1)
      names.set(base, f.path);
  }
  const pattern = names.size
    ? new RegExp(
        "(?<![\\w/.-])`?(" +
          [...names.keys()]
            .sort((a, b) => b.length - a.length)
            .map(escape)
            .join("|") +
          ")`?(?:\\s*[,;(]?\\s*(?:ids?|row\\s+ids?)\\s*=?\\s*`?(\\d+)`?(?:\\s*[–-]\\s*`?(\\d+)`?)?)?(?![\\w/-]|\\.[\\w])",
        "gi",
      )
    : null;
  // Preserve existing links and fenced code; only explicit references become controls.
  return text
    .split(/(```[\s\S]*?```|~~~[\s\S]*?~~~|!?\[[^\]]*\]\([^)]*\))/g)
    .map((part, i) => {
      if (i % 2) return part;
      const linked = pattern
        ? part.replace(
            pattern,
            (_match, name: string, start?: string, end?: string) => {
              const path =
                names.get(name) ||
                [...names.entries()].find(
                  ([k]) => k.toLowerCase() === name.toLowerCase(),
                )?.[1];
              if (!path) return _match;
              const query = new URLSearchParams({
                path,
                ...(start ? { start } : {}),
                ...(end ? { end } : {}),
              });
              return `[${name}${start ? ` · id ${start}${end ? `–${end}` : ""}` : ""}](#source?${query})`;
            },
          )
        : part;
      return linked.replace(
        /`?\b(CK-[a-f0-9]{20})\b`?/g,
        (_match, id: string) => `[${id}](#knowledge?${id})`,
      );
    })
    .join("");
}
export const Markdown = memo(function Markdown({
  text,
  files = [],
  onSource,
  onKnowledge,
}: {
  text: string;
  files?: WorkspaceFile[];
  onSource?: (t: SourceTarget) => void;
  onKnowledge?: (id: string) => void;
}) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        skipHtml
        components={{
          a: ({ href, children }) => {
            if (href?.startsWith("#source?")) {
              const p = new URLSearchParams(href.slice(8));
              return (
                <button
                  className="citation source"
                  onClick={() =>
                    onSource?.({
                      path: p.get("path") || "",
                      start: p.get("start") || undefined,
                      end: p.get("end") || undefined,
                    })
                  }
                >
                  {children}
                </button>
              );
            }
            if (href?.startsWith("#knowledge?"))
              return (
                <button
                  className="citation knowledge"
                  onClick={() => onKnowledge?.(href.slice(11))}
                >
                  {children}
                </button>
              );
            return (
              <a href={href} target="_blank" rel="noreferrer">
                {children}
              </a>
            );
          },
          img: ({ alt }) => <span>{alt || "Image"}</span>,
        }}
      >
        {linkCitations(text, files)}
      </ReactMarkdown>
    </div>
  );
});
