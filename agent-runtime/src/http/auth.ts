import { timingSafeEqual } from "node:crypto";

/**
 * Validates a Bearer Authorization header without leaking timing information.
 * Returns false for missing, malformed, or mismatched credentials.
 */
export function isAuthorized(authorizationHeader: string | undefined, expectedToken: string): boolean {
  if (!authorizationHeader) {
    return false;
  }

  const match = /^Bearer\s+(.+)$/i.exec(authorizationHeader.trim());
  const providedToken = match?.[1];
  if (!providedToken) {
    return false;
  }

  const provided = Buffer.from(providedToken);
  const expected = Buffer.from(expectedToken);
  if (provided.length !== expected.length) {
    return false;
  }
  return timingSafeEqual(provided, expected);
}
