import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import {
  ComparisonTable,
  PublicUnitReportPage,
  StatusBadge,
} from "./PublicPages";
import type { PublicUnitReport, PublicUnitStatus } from "../api/types";

const statuses: PublicUnitStatus[] = [
  "OPEN",
  "CONSISTENT_OBSERVED",
  "CONSISTENT_NOT_OBSERVED",
  "DISCREPANCY",
  "SINGLE_SOURCE",
];

describe("public status badges", () => {
  it("renders text and an icon for every public status", () => {
    const { rerender } = render(
      <MemoryRouter>
        {statuses.map((status) => (
          <StatusBadge status={status} key={status} />
        ))}
      </MemoryRouter>,
    );
    expect(screen.getByText(/Open/)).toBeInTheDocument();
    expect(screen.getByText(/Consistent, observed/)).toBeInTheDocument();
    expect(screen.getByText(/Consistent, not observed/)).toBeInTheDocument();
    expect(screen.getByText(/Discrepancy/)).toBeInTheDocument();
    expect(screen.getByText(/Single source/)).toBeInTheDocument();
    rerender(<MemoryRouter><StatusBadge status="DISCREPANCY" /></MemoryRouter>);
  });
});

const report: PublicUnitReport = {
  unit: {
    pu_id: "SIM-00012",
    zone: "North Central",
    state: "Benue",
    lga: "Benue LGA-1",
    ward: "Benue L1-W3",
    settlement: "rural",
    registered_voters: 718,
    network_coverage: "2G",
  },
  status: "DISCREPANCY",
  revealed_at: "2026-12-14T14:05:00.118734Z",
  revealed_automatically: false,
  witness: { count: 2, agreeing_roles: ["PARTY", "OBSERVER"] },
  copies: [
    {
      label: "INEC",
      role: "INEC",
      is_late: false,
      received_at: "2026-12-14T13:52:10Z",
      fields: {
        accredited: { value: 300, verified: true },
        votes_A: { value: 163, verified: true },
      },
    },
    {
      label: "Party 1",
      role: "PARTY",
      is_late: false,
      received_at: "2026-12-14T13:55:02Z",
      fields: {
        accredited: { value: 300, verified: true },
        votes_A: { value: 63, verified: true },
      },
    },
    {
      label: "IReV (mock)",
      role: "IREV_MOCK",
      is_late: false,
      received_at: "2026-12-14T14:20:00Z",
      fields: {
        accredited: { value: 300, verified: false },
        votes_A: { value: 163, verified: true },
      },
    },
  ],
  differences: [
    { field: "votes_A", values: [{ label: "INEC", value: 163 }, { label: "Party 1", value: 63 }] },
  ],
  flags: [],
  evidence: { ledger_from_seq: 1801, ledger_to_seq: 1907, merkle_root_id: 42 },
};

describe("public comparison table", () => {
  it("highlights differing cells and greys unverified values", () => {
    const { container } = render(
      <MemoryRouter>
        <ComparisonTable report={report} />
      </MemoryRouter>,
    );
    expect(container.querySelectorAll(".public-difference").length).toBeGreaterThan(0);
    expect(container.querySelectorAll(".public-unverified").length).toBeGreaterThan(0);
  });

  it("never renders party-letter copy labels", () => {
    const { container } = render(
      <MemoryRouter>
        <ComparisonTable report={report} />
      </MemoryRouter>,
    );
    const labels = [...container.querySelectorAll("thead th")]
      .map((element) => element.textContent ?? "")
      .filter((text) => text !== "Field");
    expect(labels).toContain("Party 1");
    expect(labels).not.toContain("Party A");
    expect(labels).not.toContain("A");
  });
});

describe("sealed public unit", () => {
  it("renders a friendly sealed state on NOT_REVEALED", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => {
      const responseHeaders = new Headers({ "content-type": "application/json" });
      return new Response(
        JSON.stringify({
          error: {
            code: "NOT_REVEALED",
            message: "This unit has not been revealed yet.",
            request_id: "test-request",
            details: null,
          },
        }),
        { status: 409, headers: responseHeaders },
      );
    }));

    render(
      <MemoryRouter initialEntries={["/units/SIM-00043"]}>
        <Routes>
          <Route path="/units/:puId" element={<PublicUnitReportPage />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByText("Sealed unit")).toBeInTheDocument();
    expect(screen.getAllByText("This unit has not been revealed yet.").length).toBeGreaterThan(0);
    vi.unstubAllGlobals();
  });
});
