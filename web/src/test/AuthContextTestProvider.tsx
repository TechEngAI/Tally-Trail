import type { ReactNode } from "react";
import { AuthContextTestContext } from "./authTestContext";
import type { Role, UserMe } from "../console/types";

export function AuthContextTestProvider({ role, children }: { role: Role; children: ReactNode }) {
  const user: UserMe = {
    id: "test-user",
    pseudonym: role === "PLATFORM_ADMIN" ? "ADM-c41d09" : "ADM-77b2e0",
    display_name: "Test Admin",
    email: "admin@example.org",
    phone: null,
    role,
    org: {
      id: "test-org",
      name: "Test Organisation",
      type: role === "PLATFORM_ADMIN" ? "PLATFORM" : "PARTY",
      status: "APPROVED",
      party_label: role === "PLATFORM_ADMIN" ? null : "A",
    },
    assignments: [],
    active_device: null,
  };
  return <AuthContextTestContext.Provider value={{ user, loading: false, login: async () => {}, logout: async () => {}, refresh: async () => true }}>{children}</AuthContextTestContext.Provider>;
}
