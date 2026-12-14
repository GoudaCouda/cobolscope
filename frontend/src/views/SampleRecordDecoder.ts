import type { DictionaryRow } from "../types/portal";

export interface DecodedSampleField {
  kind: "empty" | "binary" | "group" | "text" | "short";
  display: string;
  matched88?: string;
}

export function decodeSampleFieldValue(
  row: DictionaryRow,
  rawLine: string,
): DecodedSampleField {
  const raw = rawLine || "";
  if (!raw) {
    return { kind: "empty", display: "" };
  }

  const startPos = Math.max(Number(row.start_pos) || 1, 1);
  const byteLen = Math.max(Number(row.byte_length) || 0, 0);
  const endPos = Math.max(Number(row.end_pos) || startPos + byteLen - 1, startPos);

  const usageUpper = String(row.usage || "").toUpperCase();
  const typeUpper = String(row.logical_type || "").toUpperCase();
  if (
    usageUpper.includes("COMP-3") ||
    usageUpper.includes("PACKED") ||
    usageUpper.includes("BINARY") ||
    usageUpper === "COMP" ||
    usageUpper === "COMP-4" ||
    typeUpper.includes("PACKED") ||
    typeUpper.includes("BINARY")
  ) {
    return { kind: "binary", display: "(binary/packed)" };
  }

  if (row.has_children || (!row.pic && byteLen > 0)) {
    const slice = raw.slice(startPos - 1, endPos);
    return { kind: "group", display: slice };
  }

  if (byteLen <= 0) {
    return { kind: "empty", display: "" };
  }

  if (raw.length < startPos) {
    return { kind: "short", display: "(beyond line)" };
  }

  const slice = raw.slice(startPos - 1, endPos);
  const trimmed = slice.trim();
  const conds = Array.isArray(row.conditions_88) ? row.conditions_88 : [];
  let matched88: string | undefined;
  for (const cond of conds) {
    const vals = Array.isArray(cond.values) ? cond.values : [];
    const hit = vals.some((v) => {
      const clean = String(v).replace(/^['"]|['"]$/g, "");
      return clean === slice || clean === trimmed;
    });
    if (hit) {
      matched88 = cond.name;
      break;
    }
  }

  return { kind: "text", display: slice, matched88 };
}
