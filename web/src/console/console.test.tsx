import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, Link } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { canAccessRole, CodeModal } from "./App";
import { CONSOLE_ERROR_MESSAGES, errorMessage } from "./errors";
import { apiRequest, setAccessToken } from "./api";

const CONTRACT_CODES = [
  "VALIDATION_FAILED", "AUTH_REQUIRED", "INVALID_CREDENTIALS", "REFRESH_INVALID", "FORBIDDEN",
  "ORG_PENDING", "ACCOUNT_DISABLED", "NOT_FOUND", "NOT_REVEALED", "CONFLICT", "SAME_APPROVER",
  "INVITE_NOT_APPROVABLE", "INVITE_CODE_INVALID", "ROSTER_FROZEN", "ALREADY_ASSIGNED", "NOT_ASSIGNED",
  "DEVICE_REVOKED", "DEVICE_LIMIT", "SIGNATURE_INVALID", "METADATA_PRESENT", "IMAGE_INVALID",
  "DUPLICATE_IMAGE", "UNIT_ALREADY_CLOSED", "ALREADY_RESPONDED", "ELECTION_NOT_ACTIVE",
  "RATE_LIMITED", "INTERNAL",
];

describe("console error mapping", () => {
  it("covers every error code in contract section 1.5", () => {
    for (const code of CONTRACT_CODES) {
      expect(CONSOLE_ERROR_MESSAGES).toHaveProperty(code);
      expect(CONSOLE_ERROR_MESSAGES[code].trim().length).toBeGreaterThan(0);
      expect(errorMessage(code)).not.toBe("The request could not be completed.");
    }
  });

  it("provides a non-empty message for every contract section 1.5 code", () => {
    for (const code of CONTRACT_CODES) {
      expect(errorMessage(code).trim()).not.toBe("");
    }
  });

  it("maps the two-person approval error plainly", () => {
    expect(errorMessage("SAME_APPROVER")).toBe("Another admin in your organisation must approve this invite.");
  });
});

describe("console role guards", () => {
  it("allows a platform admin to pass the platform guard", () => {
    expect(canAccessRole("PLATFORM_ADMIN", ["PLATFORM_ADMIN"])).toBe(true);
  });

  it("redirects an organisation admin from a platform-only route", () => {
    expect(canAccessRole("ORG_ADMIN", ["PLATFORM_ADMIN"])).toBe(false);
  });
});

describe("one-time code modal", () => {
  it("shows the code once and closes only after confirmation", () => {
    const close = vi.fn();
    const { rerender } = render(<CodeModal code="TT-7KQ2-M9XD-4RPA" onClose={close} />);
    expect(screen.getByTestId("one-time-code")).toHaveTextContent("TT-7KQ2-M9XD-4RPA");
    const closeButton = screen.getByRole("button", { name: "Close" });
    expect(closeButton).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox"));
    expect(closeButton).toBeEnabled();
    fireEvent.click(closeButton);
    expect(close).toHaveBeenCalledOnce();

    rerender(<div />);
    expect(screen.queryByTestId("one-time-code")).not.toBeInTheDocument();
  });
});

describe("console navigation", () => {
  it("keeps the access token across React Router navigation", async () => {
    setAccessToken("memory-access-token");
    const fetchMock = vi.fn().mockResolvedValue({
      status: 200,
      ok: true,
      headers: new Headers({ "content-type": "application/json" }),
      json: async () => ({ ok: true }),
    });
    vi.stubGlobal("fetch", fetchMock);

    function NavigationFixture() {
      return (
        <MemoryRouter initialEntries={["/console/units"]}>
          <Link to="/console/uploads">Uploads</Link>
          <Routes>
            <Route path="/console/units" element={<div>Units page</div>} />
            <Route path="/console/uploads" element={<div>Uploads page</div>} />
          </Routes>
        </MemoryRouter>
      );
    }

    render(<NavigationFixture />);
    fireEvent.click(screen.getByRole("link", { name: "Uploads" }));
    expect(screen.getByText("Uploads page")).toBeInTheDocument();

    await apiRequest<{ ok: boolean }>("/me");
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer memory-access-token");
    setAccessToken(null);
    vi.unstubAllGlobals();
  });
});
