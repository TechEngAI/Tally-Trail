export type OrgStatus = "PENDING" | "APPROVED" | "SUSPENDED";
export type Role = "OFFICER" | "ORG_ADMIN" | "PLATFORM_ADMIN";

export interface Organisation {
  id: string;
  name: string;
  type: "PLATFORM" | "INEC" | "PARTY" | "OBSERVER";
  status: OrgStatus;
  party_label: string | null;
  created_at?: string;
  approved_at?: string | null;
}

export interface UserMe {
  id: string;
  pseudonym: string;
  display_name: string;
  email: string | null;
  phone: string | null;
  role: Role;
  org: Organisation;
  assignments: unknown[];
  active_device: unknown | null;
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

export interface Unit {
  pu_id: string;
  zone: string;
  state: string;
  lga: string;
  ward: string;
  settlement: string;
  registered_voters: number;
  network_coverage: string;
}

export interface UnitRow {
  unit: Unit;
  assignment: { pseudonym: string; display_name: string; assigned_at: string; is_post_freeze: boolean } | null;
  my_upload_count: number;
  my_flag_count: number;
  closed: boolean;
  revealed: boolean;
}

export interface Invite {
  id: string;
  org_id: string;
  election_id: string | null;
  role: "OFFICER" | "ORG_ADMIN";
  invitee_name: string;
  invitee_email: string | null;
  invitee_phone: string | null;
  pu_id: string | null;
  status: "PROPOSED" | "APPROVED" | "ACCEPTED" | "EXPIRED" | "REVOKED";
  proposed_by: string;
  approved_by: string | null;
  approved_at: string | null;
  is_post_freeze: boolean;
  reason: string | null;
  expires_at: string;
  accepted_by: string | null;
  accepted_at: string | null;
  created_at: string;
}

export interface Assignment {
  id: string;
  pu_id: string;
  unit: Unit;
  user: { pseudonym: string; display_name: string; phone: string | null; email: string | null };
  is_post_freeze: boolean;
  assigned_at: string;
  revoked_at: string | null;
}

export interface UploadSummary {
  id: string;
  pu_id: string;
  uploader: string;
  status: "QUEUED" | "PROCESSING" | "EXTRACTED" | "FAILED";
  is_late: boolean;
  server_received_at: string;
  flag_count: number;
  max_severity: "INFO" | "LOW" | "MEDIUM" | "HIGH" | null;
}

export interface UploadField {
  field: string;
  read1: number | string | null;
  read2: number | string | null;
  words: number | string | null;
  typed: number | string | null;
  final: number | string | null;
  confidence: "HIGH" | "MEDIUM" | "LOW";
  verified: boolean;
}

export interface UploadFlag {
  id: string;
  pu_id: string;
  upload_id: string | null;
  check_code: string;
  rule_version: string;
  severity: "INFO" | "LOW" | "MEDIUM" | "HIGH";
  status: "OPEN";
  explanation: string;
  benign_causes: string[];
  details: Record<string, unknown>;
  created_at: string;
}

export interface UploadDetail {
  id: string;
  pu_id: string;
  source: string;
  uploader: string;
  status: UploadSummary["status"];
  is_late: boolean;
  server_received_at: string;
  device_time: string;
  image_sha256: string;
  image_url: string;
  typed: Record<string, unknown>;
  fields: UploadField[];
  flags: UploadFlag[];
}
