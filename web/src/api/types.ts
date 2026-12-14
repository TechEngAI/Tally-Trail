export type PublicUnitStatus =
  | "OPEN"
  | "CONSISTENT_OBSERVED"
  | "CONSISTENT_NOT_OBSERVED"
  | "DISCREPANCY"
  | "SINGLE_SOURCE";

export interface PublicUnit {
  pu_id: string;
  state: string;
  lga: string;
  ward: string;
  copies: {
    INEC: number;
    PARTY: number;
    OBSERVER: number;
    IREV_MOCK: number;
  };
  closed: boolean;
  revealed: boolean;
  status: PublicUnitStatus;
  witness_count: number | null;
  flag_count: number | null;
}

export interface PublicUnitsPage {
  items: PublicUnit[];
  next_cursor: string | null;
}

export interface Election {
  id: string;
  name: string;
  polls_open_at: string;
  polls_close_at: string;
  roster_freeze_at: string | null;
  auto_reveal_after_hours: number;
  phase: "BEFORE_FREEZE" | "FROZEN" | "POLLING" | "CLOSED";
}

export interface PublicFlag {
  check_code: string;
  severity: "INFO" | "LOW" | "MEDIUM" | "HIGH";
  explanation: string;
  benign_causes: string[];
  details: Record<string, unknown>;
}

export interface PublicCopyField {
  value: number | string;
  verified: boolean;
}

export interface PublicCopy {
  label: string;
  role: "INEC" | "PARTY" | "OBSERVER" | "IREV_MOCK";
  is_late: boolean;
  received_at: string;
  fields: Record<string, PublicCopyField>;
}

export interface PublicUnitReport {
  unit: {
    pu_id: string;
    zone: string;
    state: string;
    lga: string;
    ward: string;
    settlement: string;
    registered_voters: number;
    network_coverage: string;
  };
  status: PublicUnitStatus;
  revealed_at: string;
  revealed_automatically: boolean;
  witness: {
    count: number;
    agreeing_roles: Array<"INEC" | "PARTY" | "OBSERVER" | "IREV_MOCK">;
  };
  copies: PublicCopy[];
  differences: Array<{
    field: string;
    values: Array<{ label: string; value: number | string }>;
  }>;
  flags: PublicFlag[];
  evidence: {
    ledger_from_seq: number;
    ledger_to_seq: number;
    merkle_root_id: number;
  };
}

export interface MerkleRoot {
  id: number;
  from_seq: number;
  to_seq: number;
  root: string;
  key_id: string;
  server_signature: string;
  published_at: string;
  anchor_url: string | null;
}

export interface ServerKey {
  key_id: string;
  algorithm: string;
  public_key: string;
}
