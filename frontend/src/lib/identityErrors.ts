/** Centralised fatal identity error handling.

USER_IDENTITY_MISMATCH (403) means the browser's claimed identity no
longer matches the target resource.  Per ADR-0020 the only correct
response is: clear local context, clear memory state, and return to
the start page so the user can re-establish identity.

The optional callback `onClear` lets each consumer inject its own
state cleanup (e.g. nullifying React state).
*/

import { clearCurrentUser } from './currentUser';

/** Check whether an API error is a fatal identity mismatch. */
export function isFatalIdentityError(error: {
  status?: number;
  error?: string;
} | null): boolean {
  if (!error) return false;
  return (
    error.status === 403 ||
    error.error === 'USER_NOT_FOUND' ||
    error.error === 'USER_IDENTITY_MISMATCH'
  );
}

/** Clear local identity and navigate to the start page.
 *  Pass an optional callback to reset component-level state. */
export function handleFatalIdentityError(onClear?: () => void): void {
  clearCurrentUser();
  onClear?.();
  window.location.hash = '#/start';
}
