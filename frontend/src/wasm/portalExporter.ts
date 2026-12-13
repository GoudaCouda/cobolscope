import { strToU8, zipSync } from "fflate";
import type {
  CallBinding,
  ManifestData,
  PortfolioSummary,
  ProgramEntry,
  UnitPayload,
} from "../types/portal";

const ALLOWED_CORE_ASSETS = new Set([
  "portal.bundle.js",
  "portal.css",
  "vendor.bundle.js",
]);

export interface PortalZipInput {
  htmlTemplate: string;
  manifest: ManifestData;
  units: Record<string, UnitPayload>;
  coreAssets: Record<string, Uint8Array>;
}

function safeJsonForHtmlScript(value: unknown): string {
  return (JSON.stringify(value) ?? "{}").replace(/<\//g, "<\\/");
}

function sanitizeFileStem(rawKey: string): string {
  const stripped = rawKey.replace(/^(program:|job:)/, "");
  const cleaned = stripped.replace(/\.\./g, "_").replace(/[\\/:*?"<>|]/g, "_");
  return cleaned || "PROGRAM";
}

function normalizeStaticManifest(manifest: ManifestData): ManifestData {
  const baseSummary = manifest.batch_summary ?? {};
  const {
    copybooks_js: _stripCopybooks,
    portfolio_graph_js: _stripPortfolioJs,
    portfolio_graph_json: _stripPortfolioJson,
    ...restSummary
  } = baseSummary;

  return {
    ...manifest,
    batch_summary: {
      ...restSummary,
      wasm_enabled: false,
      demo_mode: false,
    },
  };
}

function normalizeCoreAssetKey(rawKey: string): string | null {
  const normalized = rawKey.replace(/\\/g, "/").replace(/^\.?\//, "");
  if (normalized.includes("wasm/") || normalized.endsWith(".wasm")) {
    return null;
  }
  const stripped = normalized.startsWith("assets/")
    ? normalized.slice("assets/".length)
    : normalized;
  if (!ALLOWED_CORE_ASSETS.has(stripped)) {
    return null;
  }
  return `assets/${stripped}`;
}

function insertBeforeClosingTag(html: string, tag: string, snippet: string): string {
  const re = new RegExp(`</${tag}>`, "i");
  if (re.test(html)) {
    return html.replace(re, (match) => `${snippet}\n  ${match}`);
  }
  return `${html}\n${snippet}`;
}

function ensureRelativeScriptTag(
  html: string,
  assetRelPath: string,
  parentTag: "head" | "body"
): string {
  const escaped = assetRelPath.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const scriptRe = new RegExp(
    `(<script\\b[^>]*\\bsrc=)(["'])[^"']*${escaped}(?:\\?[^"']*)?\\2`,
    "gi"
  );
  if (scriptRe.test(html)) {
    return html.replace(scriptRe, (_m, prefix: string) => `${prefix}"${assetRelPath}"`);
  }
  return insertBeforeClosingTag(
    html,
    parentTag,
    `<script src="${assetRelPath}"></script>`
  );
}

function normalizeLinkHref(html: string, assetRelPath: string): string {
  const escaped = assetRelPath.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const linkRe = new RegExp(
    `(<link\\b[^>]*\\bhref=)(["'])[^"']*${escaped}(?:\\?[^"']*)?\\2`,
    "gi"
  );
  if (linkRe.test(html)) {
    return html.replace(linkRe, (_m, prefix: string) => `${prefix}"${assetRelPath}"`);
  }
  return insertBeforeClosingTag(
    html,
    "head",
    `<link rel="stylesheet" href="${assetRelPath}" />`
  );
}

/**
 * Builds a static, self-contained ManifestData snapshot with WASM/demo flags disabled
 * and copybook/portfolio script references removed.
 */
export function buildStaticManifest(
  baseManifest: ManifestData,
  programs: ProgramEntry[],
  callBindings: CallBinding[],
  title: string
): ManifestData {
  const normalizedBase = normalizeStaticManifest(baseManifest);
  const restSummary = normalizedBase.batch_summary ?? {};

  const normalizedPrograms: ProgramEntry[] = programs.map((prog) => {
    const stem = sanitizeFileStem(prog.program_id || "PROGRAM");
    const existingArtifacts = prog.artifacts ?? {};
    const unitDataPath = existingArtifacts.unit_data || `data/${stem}.js`;
    const artifacts =
      prog.status === "SUCCESS"
        ? {
            ...existingArtifacts,
            unit_data: unitDataPath,
            call_graph:
              existingArtifacts.call_graph ||
              `#program=${encodeURIComponent(prog.program_id)}&tab=call_graph`,
            source:
              existingArtifacts.source ||
              `#program=${encodeURIComponent(prog.program_id)}&tab=source`,
            data_dictionary:
              existingArtifacts.data_dictionary ||
              `#program=${encodeURIComponent(prog.program_id)}&tab=data_dictionary`,
          }
        : existingArtifacts;

    return {
      ...prog,
      artifacts,
    };
  });

  const portfolio: PortfolioSummary = {
    ...(baseManifest.portfolio ?? {}),
    call_bindings: [...callBindings],
  };

  return {
    batch_summary: {
      ...restSummary,
      source_directory: title || restSummary.source_directory || "CobolScope Export",
      total_programs_found: normalizedPrograms.length,
      succeeded: normalizedPrograms.filter((p) => p.status === "SUCCESS").length,
      failed: normalizedPrograms.filter((p) => p.status !== "SUCCESS").length,
      total_jobs_found: 0,
      wasm_enabled: false,
      demo_mode: false,
    },
    programs: normalizedPrograms,
    jobs: [],
    portfolio,
  };
}

function resetDirtyPortalDom(html: string): string {
  if (typeof DOMParser === "undefined") {
    return html;
  }
  const doc = new DOMParser().parseFromString(html, "text/html");

  doc.querySelectorAll("[data-initialized]").forEach((el) => {
    el.removeAttribute("data-initialized");
  });

  for (const id of ["native-graph-view", "native-dict-view", "native-jcl-view"]) {
    const el = doc.getElementById(id);
    if (el) {
      el.replaceChildren();
      el.style.display = "none";
    }
  }

  const sourceContainer = doc.getElementById("source-container");
  if (sourceContainer) {
    sourceContainer.querySelectorAll(".cm-viewer-mount").forEach((mount) => mount.remove());
    const tbody = doc.getElementById("portal-source-tbody");
    if (tbody) tbody.replaceChildren();
    const tabs = doc.getElementById("portal-source-tabs");
    if (tabs) {
      tabs.replaceChildren();
      tabs.setAttribute("hidden", "");
    }
    sourceContainer.style.display = "none";
  }

  for (const id of ["program-list", "job-list"]) {
    const el = doc.getElementById(id);
    if (el) el.replaceChildren();
  }

  for (const id of ["program-connections-bar", "portal-demo-controls", "live-workspace-drawer"]) {
    const el = doc.getElementById(id);
    if (el) {
      el.replaceChildren();
      el.style.display = "none";
    }
  }

  const liveDrawer = doc.getElementById("live-workspace-drawer");
  if (liveDrawer) {
    liveDrawer.classList.remove("live-workspace-drawer");
  }

  const blankState = doc.getElementById("blank-state-container");
  if (blankState) {
    blankState.style.removeProperty("display");
  }

  return doc.documentElement.outerHTML;
}

/**
 * Sanitizes an HTML portal shell for offline export: resets any live/mounted DOM state,
 * rewrites `#cobolscope-manifest` with `</` escaped, strips `data/*.js` / `assets/wasm/` /
 * `portfolio_graph.js` scripts, and ensures relative `assets/portal.css`,
 * `assets/vendor.bundle.js`, and `assets/portal.bundle.js`.
 */
export function sanitizeExportHtml(docHtml: string, manifest: ManifestData): string {
  const staticManifest = normalizeStaticManifest(manifest);
  const safeManifestJson = safeJsonForHtmlScript(staticManifest);
  const manifestScript = `<script id="cobolscope-manifest" type="application/json">\n    ${safeManifestJson}\n  </script>`;

  let html = resetDirtyPortalDom(docHtml);

  // Strip copybooks.js, cached lazy data/*.js unit scripts, wasm scripts, and portfolio_graph.js
  html = html.replace(
    /[ \t]*<script\b[^>]*\bsrc=["'][^"']*data\/[^"']+\.js(?:\?[^"']*)?["'][^>]*>\s*<\/script>\s*\r?\n?/gi,
    ""
  );
  html = html.replace(
    /[ \t]*<script\b[^>]*\bsrc=["'][^"']*assets\/wasm\/[^"']*["'][^>]*>\s*<\/script>\s*\r?\n?/gi,
    ""
  );
  html = html.replace(
    /[ \t]*<script\b[^>]*\bsrc=["'][^"']*portfolio_graph\.js(?:\?[^"']*)?["'][^>]*>\s*<\/script>\s*\r?\n?/gi,
    ""
  );

  // Rewrite or insert #cobolscope-manifest JSON block
  const manifestTagRe = /<script\b[^>]*\bid=["']cobolscope-manifest["'][^>]*>[\s\S]*?<\/script>/i;
  if (manifestTagRe.test(html)) {
    html = html.replace(manifestTagRe, () => manifestScript);
  } else {
    html = insertBeforeClosingTag(html, "body", manifestScript);
  }

  // Ensure relative core portal assets
  html = normalizeLinkHref(html, "assets/portal.css");
  html = ensureRelativeScriptTag(html, "assets/vendor.bundle.js", "body");
  html = ensureRelativeScriptTag(html, "assets/portal.bundle.js", "body");

  if (!/^\s*<!doctype\b/i.test(html)) {
    html = `<!DOCTYPE html>\n${html}`;
  }

  return html;
}

/**
 * Packages an offline self-contained static `.zip` portal archive using fflate,
 * excluding all WASM binaries and copybook bundle scripts.
 */
export function buildPortalZipBytes(input: PortalZipInput): Uint8Array {
  const staticManifest = normalizeStaticManifest(input.manifest);
  const files: Record<string, Uint8Array> = {};

  files["index.html"] = strToU8(sanitizeExportHtml(input.htmlTemplate, staticManifest));
  files["manifest.json"] = strToU8(JSON.stringify(staticManifest, null, 2));

  for (const [rawAssetKey, assetBytes] of Object.entries(input.coreAssets)) {
    const normalizedPath = normalizeCoreAssetKey(rawAssetKey);
    if (normalizedPath) {
      files[normalizedPath] = assetBytes;
    }
  }

  for (const [rawKey, payload] of Object.entries(input.units)) {
    const stem = sanitizeFileStem(rawKey);
    const unitKey =
      rawKey.startsWith("program:") || rawKey.startsWith("job:")
        ? rawKey
        : payload.unit_type === "job"
          ? `job:${rawKey}`
          : `program:${rawKey}`;
    const safeUnitJson = safeJsonForHtmlScript(payload);
    const scriptContent = `window.__COBOLSCOPE_LOAD_UNIT__(${JSON.stringify(unitKey)}, ${safeUnitJson});\n`;
    files[`data/${stem}.js`] = strToU8(scriptContent);
  }

  return zipSync(files, { level: 6 });
}

/**
 * Triggers a client-side browser file download from raw bytes or text.
 */
export function triggerBlobDownload(
  filename: string,
  data: Uint8Array | string,
  mimeType: string
): void {
  if (typeof Blob === "undefined" || typeof document === "undefined") {
    return;
  }
  const part: BlobPart = typeof data === "string" ? data : new Uint8Array(data);
  const blob = new Blob([part], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  const scheduleRevoke =
    typeof window !== "undefined" && typeof window.setTimeout === "function"
      ? window.setTimeout.bind(window)
      : setTimeout;
  scheduleRevoke(() => URL.revokeObjectURL(url), 1000);
}
