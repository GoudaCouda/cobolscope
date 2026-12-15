import type { ParagraphLocation } from "../types/portal";

export type CobolLink =
  | {
      kind: "copybook";
      targetKey: string;
      label: string;
      fromCol: number;
      toCol: number;
    }
  | {
      kind: "program";
      targetId: string;
      label: string;
      fromCol: number;
      toCol: number;
    }
  | {
      kind: "paragraph";
      targetName: string;
      line: number;
      label: string;
      fromCol: number;
      toCol: number;
    };

export interface CobolLinkContext {
  copybooks?: Record<string, string>;
  programIds?: Set<string>;
  paragraphLocations?: Record<string, ParagraphLocation>;
  sourceLines?: string[];
}

const PERFORM_EXCLUSIONS = new Set([
  "UNTIL",
  "VARYING",
  "TIMES",
  "WITH",
  "TEST",
  "BEFORE",
  "AFTER",
  "THRU",
  "THROUGH",
  "END-PERFORM",
]);

function matchCopybookKey(
  rawName: string,
  copybooks?: Record<string, string>
): string | null {
  if (!copybooks) return null;
  const target = rawName.trim().toUpperCase();
  if (!target) return null;
  const keys = Object.keys(copybooks);
  for (const k of keys) {
    if (k.toUpperCase() === target) return k;
  }
  const matches = keys.filter(k => {
    const base = k.split(/[\\/]/).pop() || k;
    const stem = base.replace(/\.[^.]+$/, "");
    return base.toUpperCase() === target || stem.toUpperCase() === target;
  });
  return matches.length === 1 ? matches[0] : null;
}

function findParagraphLine(
  paraName: string,
  ctx: CobolLinkContext
): number {
  const upper = paraName.toUpperCase();
  const mapped = ctx.paragraphLocations?.[upper]?.start_line;
  if (mapped && mapped > 0) return mapped;

  const lines = ctx.sourceLines || [];
  const escaped = upper.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const hdrRe = new RegExp(
    `^(?:[\\d ]{6}[ \\-])?\\s{0,6}${escaped}(?:\\s+SECTION)?\\s*\\.\\s*$`,
    "i"
  );
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.length >= 7 && (line[6] === "*" || line[6] === "/")) continue;
    if (/^\s*\*>/i.test(line)) continue;
    if (hdrRe.test(line)) return i + 1;
  }
  return 0;
}

export function resolveCobolLinkAt(
  lineText: string,
  chOffset: number,
  ctx: CobolLinkContext
): CobolLink | null {
  if (!lineText) return null;
  if (
    (lineText.length >= 7 && (lineText[6] === "*" || lineText[6] === "/") && /^[\dA-Za-z ]{6}$/.test(lineText.slice(0, 6))) ||
    /^\s*\*>/i.test(lineText)
  ) {
    return null;
  }

  // 1. COPY <copybook-name>
  const copyRe = /\b(?:COPY|EXEC\s+SQL\s+INCLUDE)\s+(['"]?)([A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)\1/gi;
  let m: RegExpExecArray | null;
  while ((m = copyRe.exec(lineText)) !== null) {
    const nameStart = m.index + m[0].length - m[2].length - m[1].length;
    const nameEnd = nameStart + m[2].length;
    if (chOffset >= nameStart && chOffset <= nameEnd) {
      const key = matchCopybookKey(m[2], ctx.copybooks);
      if (key) {
        return {
          kind: "copybook",
          targetKey: key,
          label: `Open copybook ${key}`,
          fromCol: nameStart,
          toCol: nameEnd,
        };
      }
    }
  }

  // 2. CALL '<program>' or CALL <program>
  const callRe = /\bCALL\s+(['"]?)([A-Za-z0-9_-]+)\1/gi;
  while ((m = callRe.exec(lineText)) !== null) {
    const nameStart = m.index + m[0].length - m[2].length - m[1].length;
    const nameEnd = nameStart + m[2].length;
    if (chOffset >= nameStart && chOffset <= nameEnd) {
      const progId = m[2].toUpperCase();
      if (ctx.programIds?.has(progId)) {
        return {
          kind: "program",
          targetId: progId,
          label: `Open program ${progId}`,
          fromCol: nameStart,
          toCol: nameEnd,
        };
      }
    }
  }

  // 3. PERFORM / THRU / THROUGH / GO TO <paragraph>
  const paraRe = /\b(?:PERFORM|THRU|THROUGH|GO\s+TO)\s+([A-Za-z0-9][A-Za-z0-9_-]*)/gi;
  while ((m = paraRe.exec(lineText)) !== null) {
    const nameStart = m.index + m[0].length - m[1].length;
    const nameEnd = nameStart + m[1].length;
    if (chOffset >= nameStart && chOffset <= nameEnd) {
      const para = m[1].toUpperCase();
      if (!PERFORM_EXCLUSIONS.has(para)) {
        const line = findParagraphLine(para, ctx);
        if (line > 0) {
          return {
            kind: "paragraph",
            targetName: para,
            line,
            label: `Jump to ${para} (L${line})`,
            fromCol: nameStart,
            toCol: nameEnd,
          };
        }
      }
    }
  }

  return null;
}
