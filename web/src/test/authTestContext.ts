import { createContext } from "react";
import type { UserMe } from "../console/types";

export const AuthContextTestContext = createContext<{
  user: UserMe | null;
  loading: boolean;
  login: (identifier: string, secret: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<boolean>;
} | null>(null);
