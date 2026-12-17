export type UnitScope = "programs" | "jobs";
export type ProgramArtifactType = "call_graph" | "source" | "data_dictionary" | "workspace";
export type JobArtifactType = "jcl_graph" | "jcl_steps" | "source";
export type ArtifactType = ProgramArtifactType | JobArtifactType;

export interface ProgramArtifacts {
  call_graph?: string;
  source?: string;
  data_dictionary?: string;
  data_dictionary_html?: string;
  unit_data?: string;
  reachability?: string;
}

export interface JobArtifacts {
  html?: string;
  graph?: string;
  source?: string;
  ir?: string;
  unit_data?: string;
}

export interface JclInvocation {
  job_name: string;
  step_name?: string;
}

export interface ProgramEntry {
  program_id: string;
  status: "SUCCESS" | "FAILED" | string;
  error?: string;
  total_paragraphs?: number;
  total_statements?: number;
  has_call_graph?: boolean;
  jcl_invocations?: JclInvocation[];
  file_mappings?: Record<string, unknown>[];
  artifacts?: ProgramArtifacts;
}

export interface JobEntry {
  job_name: string;
  source_file?: string;
  steps_count?: number;
  programs_executed?: string[];
  artifacts?: JobArtifacts;
}

export interface CallBinding {
  caller_program?: string;
  caller?: string;
  callee_program?: string;
  callee?: string;
}

export interface PortfolioSummary {
  call_bindings?: CallBinding[];
  [key: string]: unknown;
}

export interface BatchSummary {
  source_directory?: string;
  total_programs_found?: number;
  succeeded?: number;
  failed?: number;
  total_jobs_found?: number;
  format?: string;
  duration_ms?: number;
  portfolio_graph_js?: string;
  portfolio_graph_json?: string;
  portal?: string;
  wasm_enabled?: boolean;
  demo_mode?: boolean;
  builder_mode?: boolean;
  copybooks_js?: string;
}

export interface CobolRsLocation {
  startLine?: number;
  endLine?: number;
  startColumn?: number;
  endColumn?: number;
  sourceFile?: string;
}

export interface CobolRsCondition88 {
  id?: string;
  parentFieldId?: string;
  name?: string;
  values?: string[];
  valueIntervals?: Array<{ from?: string; thru?: string }>;
}

export interface CobolRsDataItem {
  id?: string;
  qualifiedName?: string;
  level?: number;
  name?: string;
  pic?: string;
  usage?: string;
  value?: string;
  redefines?: string;
  logicalType?: string;
  byteOffset?: number;
  relativeOffset?: number;
  byteLength?: number;
  elementByteLength?: number;
  occursMin?: number;
  occursMax?: number;
  dependingOn?: string;
  isFiller?: boolean;
  conditions88?: CobolRsCondition88[];
  children?: CobolRsDataItem[];
  location?: CobolRsLocation;
}

export interface CobolRsFileSectionEntry {
  name?: string;
  selectName?: string;
  assignTo?: string;
  location?: CobolRsLocation;
  records?: CobolRsDataItem[];
}

export interface CobolRsDataDictionary {
  workingStorageBytes?: number;
  fileSection?: CobolRsFileSectionEntry[];
  workingStorageSection?: CobolRsDataItem[];
  linkageSection?: CobolRsDataItem[];
  localStorageSection?: CobolRsDataItem[];
}

export interface CobolRsStatement {
  type?: string;
  target?: string;
  thru?: string;
  dependingOn?: string;
  untilCondition?: string;
  varyingExpr?: string;
  program?: string;
  subsystem?: string;
  rawPayload?: string;
  rawText?: string;
  sourceFieldIds?: string[];
  targetFieldIds?: string[];
  location?: CobolRsLocation;
  thenStatements?: CobolRsStatement[];
  elseStatements?: CobolRsStatement[];
  nestedStatements?: CobolRsStatement[];
  whenBranches?: Array<{ values?: string[]; statements?: CobolRsStatement[] }>;
  searchWhenBranches?: Array<{ condition?: string; statements?: CobolRsStatement[] }>;
  whenOtherStatements?: CobolRsStatement[];
  invalidKeyStatements?: CobolRsStatement[];
  notInvalidKeyStatements?: CobolRsStatement[];
  onExceptionStatements?: CobolRsStatement[];
  notOnExceptionStatements?: CobolRsStatement[];
  atEndStatements?: CobolRsStatement[];
  notAtEndStatements?: CobolRsStatement[];
  onSizeErrorStatements?: CobolRsStatement[];
  notOnSizeErrorStatements?: CobolRsStatement[];
  onOverflowStatements?: CobolRsStatement[];
  notOnOverflowStatements?: CobolRsStatement[];
  auxNestedStatements?: CobolRsStatement[];
}

export interface CobolRsParagraph {
  name?: string;
  sectionParent?: string;
  location?: CobolRsLocation;
  calledBy?: string[];
  successors?: string[];
  isTerminal?: boolean;
  fallthroughSuccessor?: string;
  statements?: CobolRsStatement[];
}

export interface CobolRsSection {
  name?: string;
  location?: CobolRsLocation;
  paragraphNames?: string[];
  statements?: CobolRsStatement[];
}

export interface CobolRsIr {
  irSchemaVersion?: number;
  format?: string;
  programId?: string;
  dataDictionary?: CobolRsDataDictionary;
  sections?: CobolRsSection[];
  paragraphs?: CobolRsParagraph[];
}

export interface ManifestData {
  batch_summary?: BatchSummary;
  programs?: ProgramEntry[];
  jobs?: JobEntry[];
  portfolio?: PortfolioSummary;
}

export interface DictionaryRow {
  id?: string;
  level?: number;
  name?: string;
  qualified_name?: string;
  section?: string;
  logical_type?: string;
  pic?: string;
  usage?: string;
  byte_offset?: number;
  relative_offset?: number;
  fm_type?: string;
  start_pos?: number;
  end_pos?: number;
  byte_length?: number;
  depth?: number;
  has_children?: boolean;
  is_filler?: boolean;
  occurs?: string;
  occurs_str?: string;
  redefines?: string;
  initial_value?: string;
  value?: string;
  conditions_88?: Array<{ name: string; values: string[] }>;
  start_line?: number;
  end_line?: number;
  references?: string[];
  parent_id?: string | null;
  child_count?: number;
  in_redefines?: boolean;
  is_redefines_root?: boolean;
  source_file?: string;
  is_from_copybook?: boolean;
  copy_line?: number | null;
}

export interface ParagraphLocation {
  source_file?: string;
  start_line: number;
  end_line?: number;
}

export interface DataDictionarySummary {
  total_fields?: number;
  ws_bytes?: number;
  total_redefines?: number;
  total_88s?: number;
}

export interface DataDictionaryPayload {
  program_id?: string;
  summary?: DataDictionarySummary;
  dictionary_rows?: DictionaryRow[];
  available_sections?: string[];
  available_types?: string[];
  paragraph_locations?: Record<string, ParagraphLocation>;
  xlsx_base64?: string;
  root_copybooks?: Record<string, string>;
  record_filter_groups?: Record<string, Array<{ value: string; label: string }>>;
  memory_sections?: Array<{ value: string; label: string }>;
}

export interface ProcedureTransfer {
  source: string;
  edge_type: string;
  line_number: number;
  operand: string;
  thru?: string;
}

export interface CallGraphPayload {
  graph?: {
    program_id?: string;
    nodes?: unknown[];
    edges?: unknown[];
    unresolved?: ProcedureTransfer[];
    analysis?: {
      returns: Array<{ caller: number; call_line: number; call_column: number; end: number; resume_line: number | null }>;
      fallthrough: Array<[number, number]>;
      uncertain_lines: number[];
    };
  };
  cytoElements?: Record<string, unknown>[];
  canonicalElements?: Record<string, unknown>[];
  clonedElements?: Record<string, unknown>[];
  initialEnableCloning?: boolean;
  layoutHeuristics?: Record<string, unknown>;
  initialEnginePreference?: "dagre" | "elk" | "breadthfirst" | string;
}

export interface JclDdStatement {
  ddname?: string;
  dsn?: string;
  disp?: string | string[];
  is_sysin?: boolean;
}

export interface JclStep {
  step_name?: string;
  target?: string;
  step_type?: string;
  dd_statements?: JclDdStatement[];
}

export interface JclModel {
  job_name?: string;
  steps?: JclStep[];
}

export interface UnitPayload {
  unit_type: "program" | "job";
  program_id?: string;
  job_name?: string;
  source?: string;
  copybook_sources?: Record<string, string>;
  programs_executed?: string[];
  data_dictionary?: DataDictionaryPayload;
  call_graph?: CallGraphPayload;
  jcl_graph?: Record<string, unknown>[];
  jcl_model?: JclModel;
}

declare global {
  interface Window {
    __COBOLSCOPE_LOAD_UNIT__?: (unitKey: string, payload: UnitPayload) => void;
    __COBOLSCOPE_LOAD_COPYBOOKS__?: (copybooks: Record<string, string>) => void;
    COBOLSCOPE_PORTFOLIO_GRAPH?: PortfolioSummary;
    cytoscape?: unknown;
    dagre?: unknown;
    ELK?: unknown;
  }
}
