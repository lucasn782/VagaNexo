# Account Lifecycle & Security — Password Policy Proposal

**Status:** proposed for product/security review; no policy change is implemented by this validation.

Adopt a policy aligned with current NIST SP 800-63B-4 and OWASP guidance:

- Require at least 15 characters for single-factor passwords; permit at least 8 when the password is used only as part of MFA.
- Permit a maximum length of at least 64 characters and accept Unicode; normalize Unicode consistently (NFC) before hashing and comparison.
- Reject common, compromised, and context-specific passwords using a maintained blocklist and give a useful error without disclosing account state.
- Do not impose character-class composition rules or periodic password changes absent evidence of compromise.
- Allow paste and password managers; avoid silent truncation and disclose any product-specific maximum clearly.
- Store passwords using the approved adaptive password hash configuration and review its parameters as hardware and threat guidance change.

Before adoption, confirm the product’s MFA semantics, existing account compatibility, maximum request/database lengths, Unicode behavior across browser/API/storage, blocklist source and update cadence, and migration/support implications. Add tests for boundary lengths, Unicode normalization, long values, paste, blocklist behavior, and legacy hashes.

Sources: [NIST SP 800-63B-4](https://pages.nist.gov/800-63-4/sp800-63b.html), [OWASP Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html), and [OWASP Password Storage Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html).

## Revalidation addendum — 2026-11-29

This proposal remains unimplemented and requires product/security approval. The E2E password reset flow passed for an account without MFA; reset behavior while MFA is active, Unicode normalization, blocklist updates, passphrase extremes, and legacy-account transition were not fully validated in the browser. No password policy change or claim of NIST conformance is made. See [PR8 final validation](PR8_FINAL_VALIDATION_REPORT.md).
