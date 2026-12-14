export const CONSOLE_ERROR_MESSAGES: Record<string, string> = {
  VALIDATION_FAILED: "Some submitted information is invalid. Review the highlighted fields.",
  AUTH_REQUIRED: "Your session has expired. Please sign in again.",
  INVALID_CREDENTIALS: "The email or password is incorrect.",
  REFRESH_INVALID: "Your session is no longer valid. Please sign in again.",
  FORBIDDEN: "You do not have permission to perform this action.",
  ORG_PENDING: "Your organisation is awaiting approval.",
  ACCOUNT_DISABLED: "This account is disabled.",
  NOT_FOUND: "The requested information could not be found.",
  NOT_REVEALED: "This polling unit has not been revealed yet.",
  CONFLICT: "The information changed. Reload and try again.",
  SAME_APPROVER: "Another admin in your organisation must approve this invite.",
  INVITE_NOT_APPROVABLE: "This invite is no longer waiting for approval.",
  INVITE_CODE_INVALID: "The invite code is unknown, expired, revoked or already used.",
  ROSTER_FROZEN: "After the roster freeze, enter a reason of at least 10 characters.",
  ALREADY_ASSIGNED: "This organisation already has an active uploader for the unit.",
  NOT_ASSIGNED: "The officer is not assigned to this unit.",
  DEVICE_REVOKED: "This signing device is revoked or unknown.",
  DEVICE_LIMIT: "The user already has an active device.",
  SIGNATURE_INVALID: "The capture signature or image hash could not be verified.",
  METADATA_PRESENT: "The image contains location or device metadata.",
  IMAGE_INVALID: "The image is not a readable JPEG or PNG, or is larger than 8 MB.",
  DUPLICATE_IMAGE: "This image has already been uploaded for the unit.",
  UNIT_ALREADY_CLOSED: "This unit is already closed or revealed.",
  ALREADY_RESPONDED: "You have already responded to this closure.",
  ELECTION_NOT_ACTIVE: "This action is not allowed in the current election phase.",
  RATE_LIMITED: "Too many requests were made. Please wait and try again.",
  INTERNAL: "An unexpected error occurred. Please try again.",
};

export function errorMessage(code: string): string {
  return CONSOLE_ERROR_MESSAGES[code] ?? "The request could not be completed.";
}
