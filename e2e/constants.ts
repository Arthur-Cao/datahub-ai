/** Shared by the global set-up and the specs (Phase 9b, ADR-036). */
export const E2E_PORT = 3100;
export const BASE_URL = `http://127.0.0.1:${E2E_PORT}`;
/** Password given to every synthetic user in the E2E database only (cheap hash). Not a secret. */
export const E2E_PASSWORD = "e2e-test-password-0123";

export const USERS = {
  business: "jill.rhodes",        // U003, Business User
  requester: "robert.robinson",   // U005, Business User
  hod: "erin.herrera",            // U047, robert.robinson's head of department in hr_employees.csv (ADR-040)
  governance: "linda.wolfe",      // U010, Data Governance Officer
} as const;
