import { describe, expect, it } from "vitest";
import type { ManifestData, UnitPayload } from "../types/portal";

describe("Portal TypeScript contracts", () => {
  it("accepts a valid manifest and program unit payload", () => {
    const manifest: ManifestData = {
      batch_summary: { total_programs_found: 1, succeeded: 1 },
      programs: [
        {
          program_id: "PGMA",
          status: "SUCCESS",
          artifacts: { unit_data: "data/PGMA.js" },
        },
      ],
      jobs: [],
    };
    const unit: UnitPayload = {
      unit_type: "program",
      program_id: "PGMA",
      source: "       IDENTIFICATION DIVISION.",
    };
    expect(manifest.programs?.[0].program_id).toBe("PGMA");
    expect(unit.unit_type).toBe("program");
  });
});
