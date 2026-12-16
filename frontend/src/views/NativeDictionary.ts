import type { DataDictionaryPayload, DictionaryRow, ParagraphLocation } from "../types/portal";
import { createDataDictionaryView } from "./DataDictionaryView";

interface NativeDictionary {
  program_id: string;
  fields: DictionaryRow[];
  ws_bytes: number;
  xlsx_base64?: string;
  source: string;
  copybook_sources?: Record<string, string>;
  paragraph_locations: Record<string, ParagraphLocation>;
}

export function dictionaryPayload(input: DataDictionaryPayload): DataDictionaryPayload {
  if (input.available_sections && input.available_types) return input;
  const rows = input.dictionary_rows ?? [];
  const sections = new Set<string>();
  const types = new Set<string>();
  let redefines = 0;
  let conditions = 0;
  for (const row of rows) {
    if (row.section) sections.add(row.section);
    if (row.logical_type && !row.has_children) types.add(row.logical_type);
    if (row.is_redefines_root) redefines++;
    conditions += row.conditions_88?.length ?? 0;
  }
  return {
    ...input,
    summary: {
      total_fields: rows.length,
      ...input.summary,
      total_redefines: redefines,
      total_88s: conditions,
    },
    available_sections: [...sections],
    available_types: [...types].sort(),
  };
}

export function mountNativeDictionary(container: HTMLElement, input: NativeDictionary): void {
  document.title = input.program_id + " · CobolScope dictionary";
  const payload = dictionaryPayload({
    program_id: input.program_id,
    dictionary_rows: input.fields,
    xlsx_base64: input.xlsx_base64,
    paragraph_locations: input.paragraph_locations,
    summary: { ws_bytes: input.ws_bytes },
  });
  createDataDictionaryView().mount(container, payload, input.source, input.copybook_sources);
}
