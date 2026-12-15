import type { DataDictionaryPayload, DictionaryRow, ParagraphLocation } from "../types/portal";
import { createDataDictionaryView } from "./DataDictionaryView";

interface NativeDictionary {
  program_id: string;
  fields: DictionaryRow[];
  ws_bytes: number;
  source: string;
  paragraph_locations: Record<string, ParagraphLocation>;
}

export function mountNativeDictionary(container: HTMLElement, input: NativeDictionary): void {
  const sections = new Set<string>();
  const types = new Set<string>();
  let redefines = 0;
  let conditions = 0;
  for (const row of input.fields) {
    if (row.section) sections.add(row.section);
    if (row.logical_type && !row.has_children) types.add(row.logical_type);
    if (row.is_redefines_root) redefines++;
    conditions += row.conditions_88?.length ?? 0;
  }
  const payload: DataDictionaryPayload = {
    program_id: input.program_id,
    dictionary_rows: input.fields,
    paragraph_locations: input.paragraph_locations,
    summary: {
      total_fields: input.fields.length,
      ws_bytes: input.ws_bytes,
      total_redefines: redefines,
      total_88s: conditions,
    },
    available_sections: [...sections],
    available_types: [...types].sort(),
  };
  document.title = input.program_id + " · CobolScope dictionary";
  createDataDictionaryView().mount(container, payload, input.source);
}
