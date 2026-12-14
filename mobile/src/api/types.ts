export type UserRole = "PLATFORM_ADMIN" | "ORG_ADMIN" | "OFFICER";

export interface Unit {
  pu_id: string;
  state: string;
  lga: string;
  ward: string;
  registered_voters: number;
}

export interface Assignment {
  id: string;
  election_id: string;
  pu_id: string;
  unit: Unit;
  is_post_freeze: boolean;
  assigned_at: string;
}

export interface ActiveDevice {
  id: string;
  key_fingerprint: string;
  registered_at: string;
}

export interface UserMe {
  id: string;
  pseudonym: string;
  display_name: string;
  email: string | null;
  phone: string | null;
  role: UserRole;
  org: {
    id: string;
    name: string;
    type: "PLATFORM" | "INEC" | "PARTY" | "OBSERVER";
    status: "PENDING" | "APPROVED" | "SUSPENDED";
    party_label: string | null;
  };
  assignments: Assignment[];
  active_device: ActiveDevice | null;
}

export interface TokenResponse {
  access_token: string;
  token_type: "Bearer";
  expires_in: number;
  refresh_token: string;
  refresh_expires_in: number;
  user: UserMe;
}

export interface DeviceResponse {
  id: string;
  key_fingerprint: string;
  registered_at: string;
}

export interface ApiErrorBody {
  error?: {
    code?: string;
    message?: string;
    request_id?: string;
    details?: unknown;
  };
}
