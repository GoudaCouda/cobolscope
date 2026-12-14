# Migration ledger

## STAGE1A-001 · Implicit parser selection

| Field | Record |
| --- | --- |
| Stage | 1A · Parser qualification |
| Owner | CobolScope build and release |
| Old behavior | Both scripts prefer a sibling cobol-rs checkout. The native script can reuse its existing executable or install from Git HEAD. WASM uses `2c9039d1fc7f31fc593c66105a32290b0178a6a2` when it needs a remote checkout. |
| Proposed change | Require the same full parser SHA for both builds, make development overrides explicit and verify staged artifact receipts. Treat the old WASM SHA as a provisional candidate. |
| Reason | Native and browser comparisons require attributable parser inputs and staged bytes. |
| Alternatives | Keep separate defaults and compare after staging, or vendor the parser in this repository. |
| Trade-offs | Fresh locked checkouts add build work and avoid changing existing checkouts. An optional bare Git mirror at `<work>/offline.git` supplies the pinned object without network access. A present mirror that lacks the object causes resolution to fail. |
| Independent evidence | [Source resolution tests](../../tests/test_parser_source.py) use a two-commit Git origin and verify that the resolver fetches the older pinned commit. The candidate pin also resolved cleanly from a local mirror. Independent build and runtime evidence is pending. |
| Affected targets | Local native and WASM builds, wheel and source packaging, CI, Pages and releases |
| Tests | Source resolution covers a conflicting sibling, a reused work directory, malformed pins, a missing lock file, a failed fetch, a dirty development override and offline mirror selection. Stale executable, modified loader and real native/WASM equivalence checks belong to later tasks. |
| Before/after metrics | Unmeasured. Performance baseline after qualification. |
| Review status | Open. Locked source resolution verified by resolver tests. Builder integration and qualification pending. |
| Follow-up | Wire both builders to the resolver, bind receipts to staged bytes and run qualification from a clean checkout. Link qualification reports and checksums when available. |

## STAGE1A-002 · Private TT35522 graph coverage

| Field | Record |
| --- | --- |
| Stage | 1A · Reference coverage inventory |
| Owner | CobolScope graph verification |
| Old behavior | The regression reads TT35522.cbl from a private machine-local checkout and skips when absent. It checks that parsing a single wrapper section preserves multiple nodes, including 0000-MAIN and 1000-GET-DSN, a forward successor and reciprocal caller entry after exit collapse, and a total of 14 edges. |
| Proposed change | Add `tests/grammar_probe/fixtures/SINGLE-SECTION-WRAPPER.cbl` as a public fixed-format COBOL fixture with one wrapper section, direct PERFORM THRU calls into worker paragraphs, EXIT endpoints and a nested worker call. Use a hand-labelled graph for the public source and run it through the native parser and graph builder. |
| Reason | A clean checkout must be able to verify section classification and parser-to-graph integration. |
| Alternatives | Use the existing model-only synthetic check alone, or distribute the private source subject to permission. |
| Trade-offs | A small public program provides independently reviewable semantics and its own edge count. The private sample retains value as additional corpus characterization. |
| Independent evidence | [Private check and public synthetic model](../../tests/test_single_section_collapse.py) document the asserted behavior. The synthetic model has the matching wrapper/worker/EXIT structure and can supply the scenario for the public source. The public SECTION-DISPATCH fixture has multiple sections and serves a different scenario. |
| Affected targets | Native parser reference and call graph qualification |
| Tests | Require the public source-based regression after it asserts paragraph-level classification, wrapper entry, surviving worker nodes, successor and caller links, collapsed EXIT endpoints and the independently counted edges for its own source. |
| Before/after metrics | Coverage currently includes the public model-level regression and conditionally includes the private parser integration. Post-change coverage is pending. Performance unmeasured. |
| Review status | Open. Replacement scenario identified. |
| Follow-up | Add and review the public source, verify it in a clean checkout, then require it for qualification. |
