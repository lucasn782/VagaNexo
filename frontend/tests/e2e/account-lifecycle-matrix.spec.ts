import { execFileSync } from "node:child_process";
import { createHmac, randomUUID } from "node:crypto";
import { chromium, expect, test, type Browser, type Page } from "@playwright/test";

const webUrl = process.env.E2E_WEB_URL ?? "http://127.0.0.1:18030";
const mailpitUrl = process.env.E2E_MAILPIT_URL ?? "http://127.0.0.1:18025";
const databaseName = "vaganexo_security_validation";
const postgresContainer = "vaganexo-security-validation-postgres-1";
const testPassword = "Synthetic-Test-Password-2048!";

type MessageSummary = { ID?: string; Id?: string; id?: string; To?: unknown };

function uniqueEmail(prefix: string): string {
  return `${prefix}-${randomUUID()}@example.test`;
}

async function latestMessage(
  email: string,
  purpose: "verify-email" | "reset-password" = "verify-email",
): Promise<{ link: string; count: number }> {
  let selected: MessageSummary | undefined;
  let matchingCount = 0;
  await expect
    .poll(
      async () => {
        const response = await fetch(`${mailpitUrl}/api/v1/messages`);
        if (!response.ok) return false;
        const body = (await response.json()) as { messages?: MessageSummary[] };
        const matches = (body.messages ?? []).filter((message) =>
          JSON.stringify(message.To ?? "").toLowerCase().includes(email.toLowerCase()),
        );
        matchingCount = matches.length;
        selected = matches[0];
        return Boolean(selected);
      },
      { timeout: 20_000, message: "isolated Mailpit message was not received" },
    )
    .toBe(true);

  const body = (await (await fetch(`${mailpitUrl}/api/v1/messages`)).json()) as {
    messages?: MessageSummary[];
  };
  const candidates = (body.messages ?? []).filter((message) =>
    JSON.stringify(message.To ?? "").toLowerCase().includes(email.toLowerCase()),
  );
  for (const candidate of candidates) {
    const id = candidate.ID ?? candidate.Id ?? candidate.id;
    if (!id) continue;
    const response = await fetch(`${mailpitUrl}/api/v1/message/${id}`);
    if (!response.ok) continue;
    const detail = (await response.json()) as { Text?: string; HTML?: string };
    const content = `${detail.Text ?? ""}\n${detail.HTML ?? ""}`;
    const link = content.match(
      new RegExp(`http:\\/\\/127\\.0\\.0\\.1:\\d+\\/${purpose}#token=([^\\s\"&<>]+)`, "i"),
    )?.[0];
    if (link) return { link, count: matchingCount };
  }
  throw new Error(`expected local ${purpose} link was absent`);
}

async function registerFromUi(page: Page, email: string): Promise<void> {
  await page.goto(`${webUrl}/register`);
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: /create account/i }).click();
  await expect(page).toHaveURL(/\/verification-sent$/);
  await expect(page.getByText(/if your email is eligible/i)).toBeVisible();
}

async function verifyFromUi(page: Page, link: string, password = testPassword): Promise<void> {
  await page.goto(link);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password").fill(password);
  await page.getByRole("button", { name: /confirm email and set password/i }).click();
  await expect(page.getByText(/email address has been verified/i)).toBeVisible();
}

async function submitVerification(page: Page, link: string, password = testPassword): Promise<void> {
  await page.goto(link);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password").fill(password);
  await page.getByRole("button", { name: /confirm email and set password/i }).click();
}

async function createAndVerify(page: Page, prefix: string): Promise<{ email: string; password: string }> {
  const email = uniqueEmail(prefix);
  await registerFromUi(page, email);
  const { link } = await latestMessage(email);
  await verifyFromUi(page, link);
  return { email, password: testPassword };
}

async function signIn(page: Page, email: string, password: string): Promise<void> {
  await page.goto(`${webUrl}/login`);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

function base32Bytes(value: string): Buffer {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const char of value.replace(/=+$/g, "").toUpperCase()) {
    const index = alphabet.indexOf(char);
    if (index < 0) throw new Error("invalid base32 key in rendered enrollment data");
    bits += index.toString(2).padStart(5, "0");
  }
  const bytes: number[] = [];
  for (let offset = 0; offset + 8 <= bits.length; offset += 8) {
    bytes.push(Number.parseInt(bits.slice(offset, offset + 8), 2));
  }
  return Buffer.from(bytes);
}

function totpAt(secret: string, timestamp: number): string {
  const counter = BigInt(Math.floor(timestamp / 30_000));
  const message = Buffer.alloc(8);
  message.writeBigUInt64BE(counter);
  const digest = createHmac("sha1", base32Bytes(secret)).update(message).digest();
  const offset = digest[digest.length - 1] & 0x0f;
  const binary = digest.readUInt32BE(offset) & 0x7fffffff;
  return String(binary % 1_000_000).padStart(6, "0");
}

function validTotp(secret: string): string {
  return totpAt(secret, Date.now());
}

function invalidTotp(secret: string): string {
  const currentStep = Math.floor(Date.now() / 30_000);
  const accepted = new Set([-1, 0, 1].map((step) => totpAt(secret, (currentStep + step) * 30_000)));
  for (let step = 10; step < 100; step += 1) {
    const candidate = totpAt(secret, (currentStep - step) * 30_000);
    if (!accepted.has(candidate)) return candidate;
  }
  throw new Error("could not construct an out-of-window synthetic TOTP");
}

async function enableMfa(page: Page, password: string): Promise<{
  secret: string;
  recoveryCode: string;
  enrollmentStep: number;
}> {
  await page.goto(`${webUrl}/settings/security`);
  await expect(page.getByRole("heading", { name: "Security settings" })).toBeVisible();
  const mfaSection = page.locator("section").filter({
    has: page.getByRole("heading", { name: "Two-factor authentication" }),
  });
  await mfaSection.getByLabel("Current password").fill(password);
  await mfaSection.getByRole("button", { name: "Start setup" }).click();
  await expect(mfaSection.locator("code")).toBeVisible({ timeout: 10_000 });
  const secret = (await mfaSection.locator("code").innerText()).trim();
  const enrollmentStep = Math.floor(Date.now() / 30_000);
  await mfaSection.getByLabel("Six-digit code").fill(validTotp(secret));
  await mfaSection.getByRole("button", { name: "Confirm setup" }).click();
  await expect(page.getByText(/Enabled · 10 unused recovery codes/)).toBeVisible();
  const codes = await mfaSection.locator("ul li").allTextContents();
  if (codes.length !== 10 || !codes[0]) throw new Error("expected one-time recovery codes were unavailable");
  return { secret, recoveryCode: codes[0], enrollmentStep };
}

async function startMfaChallenge(page: Page, email: string, password: string): Promise<void> {
  await signIn(page, email, password);
  await expect(page).toHaveURL(/\/login\/mfa$/);
  await expect(page.getByRole("heading", { name: "Verify your sign-in" })).toBeVisible();
}

async function freshTotp(secret: string, usedStep: number): Promise<{ code: string; step: number }> {
  const targetStep = Math.max(Math.floor(Date.now() / 30_000), usedStep + 1);
  await expect
    .poll(() => Math.floor(Date.now() / 30_000), {
      timeout: 35_000,
      intervals: [100, 250, 500],
      message: "wait for a TOTP step not consumed during enrollment",
    })
    .toBeGreaterThanOrEqual(targetStep);
  return { code: totpAt(secret, targetStep * 30_000), step: targetStep };
}

async function returnToSignIn(page: Page): Promise<void> {
  await page.getByRole("link", { name: "Back to profiles" }).click();
  await expect(page.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
}

function assertValidationDatabaseIdentity(): void {
  const result = execFileSync(
    "docker",
    [
      "exec",
      postgresContainer,
      "psql",
      "-U",
      "security_validation",
      "-d",
      databaseName,
      "-Atc",
      "SELECT current_database() || '|' || current_user",
    ],
    { encoding: "utf8" },
  ).trim();
  if (result !== `${databaseName}|security_validation`) {
    throw new Error("refusing database precondition outside the isolated validation database");
  }
}

function expireVerificationToken(email: string): number {
  assertValidationDatabaseIdentity();
  const safeEmail = email.replace(/'/g, "''");
  const sql = `WITH expired AS (UPDATE account_action_tokens t SET expires_at = now() - interval '1 minute' FROM users u WHERE u.id=t.user_id AND u.email='${safeEmail}' AND t.purpose='email_verification' AND t.consumed_at IS NULL AND t.revoked_at IS NULL RETURNING t.id) SELECT count(*) FROM expired`;
  const output = execFileSync(
    "docker",
    ["exec", postgresContainer, "psql", "-q", "-U", "security_validation", "-d", databaseName, "-Atc", sql],
    { encoding: "utf8" },
  ).trim();
  return output ? output.split(/\r?\n/).length : 0;
}

test("E2E-02 invalid verification token is rejected in the browser", async ({ page }) => {
  await page.goto(`${webUrl}/verify-email#token=invalid-synthetic-token`);
  await page.getByLabel("Password", { exact: true }).fill(testPassword);
  await page.getByLabel("Confirm password").fill(testPassword);
  await page.getByRole("button", { name: /confirm email and set password/i }).click();
  await expect(page.locator("p[role=alert]")).toBeVisible();
  expect((await page.context().cookies()).some((cookie) => cookie.name === "vaganexo_session")).toBe(false);
});

test("E2E-03 expired verification token is rejected in the browser", async ({ page }) => {
  const email = uniqueEmail("expired-verification");
  await registerFromUi(page, email);
  const { link } = await latestMessage(email);
  expect(expireVerificationToken(email)).toBe(1);
  await submitVerification(page, link);
  await expect(page.locator("p[role=alert]")).toBeVisible();
  expect((await page.context().cookies()).some((cookie) => cookie.name === "vaganexo_session")).toBe(false);
});

test("E2E-04 verification token replay is rejected", async ({ page }) => {
  const email = uniqueEmail("verification-replay");
  await registerFromUi(page, email);
  const { link } = await latestMessage(email);
  await verifyFromUi(page, link);
  const replayPage = await page.context().newPage();
  await submitVerification(replayPage, link, "Synthetic-Replay-Password-2048!");
  await expect(replayPage.locator("p[role=alert]")).toBeVisible();
});

test("E2E-05 duplicate registration remains generic and does not enqueue another email", async ({ page }) => {
  const email = uniqueEmail("duplicate-registration");
  await registerFromUi(page, email);
  await latestMessage(email);
  await registerFromUi(page, email);
  const { count } = await latestMessage(email);
  expect(count).toBe(1);
});

test("E2E-06 invalid login does not establish a session", async ({ page }) => {
  await signIn(page, uniqueEmail("invalid-login"), "Wrong-Synthetic-Password-2048!");
  await expect(page.locator("p[role=alert]")).toBeVisible();
  expect((await page.context().cookies()).some((cookie) => cookie.name === "vaganexo_session")).toBe(false);
});

test("E2E-07 browser login rate limit returns a controlled denial", async ({ page }) => {
  const email = uniqueEmail("rate-limited-login");
  for (let attempt = 0; attempt < 6; attempt += 1) {
    await signIn(page, email, "Wrong-Synthetic-Password-2048!");
    await expect(page.locator("p[role=alert]")).toBeVisible();
  }
  await expect(page.locator("p[role=alert]")).toBeVisible();
  expect((await page.context().cookies()).some((cookie) => cookie.name === "vaganexo_session")).toBe(false);
});

test("E2E-08 MFA enrollment is completed through security settings", async ({ page }) => {
  const { email, password } = await createAndVerify(page, "mfa-enrollment");
  await signIn(page, email, password);
  await expect(page.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
  await page.getByRole("link", { name: "Security settings" }).click();
  await enableMfa(page, password);
  await expect(page.getByText(/Enabled · 10 unused recovery codes/)).toBeVisible();
});

test("E2E-09 MFA challenge grants a session only after a valid TOTP", async ({ page }) => {
  const { email, password } = await createAndVerify(page, "mfa-challenge");
  await signIn(page, email, password);
  await expect(page.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
  await page.getByRole("link", { name: "Security settings" }).click();
  const { secret, enrollmentStep } = await enableMfa(page, password);
  await returnToSignIn(page);
  await startMfaChallenge(page, email, password);
  const challengeTotp = await freshTotp(secret, enrollmentStep);
  await page.getByLabel("Six-digit code").fill(challengeTotp.code);
  await page.getByRole("button", { name: "Verify code" }).click();
  await expect(page.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
  expect((await page.context().cookies()).some((cookie) => cookie.name === "vaganexo_session")).toBe(true);
});

test("E2E-10 invalid MFA code does not establish a session", async ({ page }) => {
  const { email, password } = await createAndVerify(page, "mfa-invalid-code");
  await signIn(page, email, password);
  await page.getByRole("link", { name: "Security settings" }).click();
  const { secret } = await enableMfa(page, password);
  await returnToSignIn(page);
  await startMfaChallenge(page, email, password);
  await page.getByLabel("Six-digit code").fill(invalidTotp(secret));
  await page.getByRole("button", { name: "Verify code" }).click();
  await expect(page.locator("p[role=alert]")).toContainText(/verification failed/i);
  expect((await page.context().cookies()).some((cookie) => cookie.name === "vaganexo_session")).toBe(false);
});

test("E2E-11 a recovery code is one-use across browser sign-ins", async ({ page }) => {
  const { email, password } = await createAndVerify(page, "mfa-recovery-replay");
  await signIn(page, email, password);
  await page.getByRole("link", { name: "Security settings" }).click();
  const { recoveryCode } = await enableMfa(page, password);
  await returnToSignIn(page);
  await startMfaChallenge(page, email, password);
  await page.getByLabel("Verification method").selectOption("recovery_code");
  await page.getByRole("textbox", { name: "Recovery code" }).fill(recoveryCode);
  await page.getByRole("button", { name: "Verify code" }).click();
  await expect(page.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await startMfaChallenge(page, email, password);
  await page.getByLabel("Verification method").selectOption("recovery_code");
  await page.getByRole("textbox", { name: "Recovery code" }).fill(recoveryCode);
  await page.getByRole("button", { name: "Verify code" }).click();
  await expect(page.locator("p[role=alert]")).toContainText(/verification failed/i);
  expect((await page.context().cookies()).some((cookie) => cookie.name === "vaganexo_session")).toBe(false);
});

test("E2E-12 logout revokes the session and clears its cookie", async ({ page }) => {
  const { email, password } = await createAndVerify(page, "logout-revocation");
  await signIn(page, email, password);
  await expect(page.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  expect((await page.context().cookies()).some((cookie) => cookie.name === "vaganexo_session")).toBe(false);
  await page.goto(`${webUrl}/`);
  await expect(page).toHaveURL(/\/login$/);
});

test("E2E-13 password reset changes the credential through the browser", async ({ page }) => {
  const { email, password } = await createAndVerify(page, "password-reset");
  await page.goto(`${webUrl}/forgot-password`);
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: /send reset instructions/i }).click();
  await expect(page.getByRole("status")).toContainText(/if the account is eligible/i);
  const { link } = await latestMessage(email, "reset-password");
  await page.goto(link);
  const nextPassword = "Synthetic-Reset-Password-2048!";
  await page.getByLabel("New password").fill(nextPassword);
  await page.getByLabel("Confirm password").fill(nextPassword);
  await page.getByRole("button", { name: "Reset password" }).click();
  await expect(page.getByRole("status")).toContainText(/password reset/i);
  await signIn(page, email, password);
  await expect(page.locator("p[role=alert]")).toContainText(/invalid email or password/i);
  await signIn(page, email, nextPassword);
  await expect(page.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
});

test("E2E-14 authenticated session survives in-memory browser context restoration", async ({
  browser,
}: {
  browser: Browser;
}) => {
  const setupContext = await browser.newContext();
  const setupPage = await setupContext.newPage();
  const { email, password } = await createAndVerify(setupPage, "context-restore");
  await setupContext.close();
  const original = await browser.newContext();
  const originalPage = await original.newPage();
  await signIn(originalPage, email, password);
  await expect(originalPage.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
  const state = await original.storageState();
  expect(state.cookies.some((cookie) => cookie.name === "vaganexo_session" && cookie.httpOnly)).toBe(true);
  await original.close();
  const restartedBrowser = await chromium.launch({ headless: true });
  try {
    const restored = await restartedBrowser.newContext({ storageState: state });
    const restoredPage = await restored.newPage();
    await restoredPage.goto(`${webUrl}/`);
    await expect(restoredPage.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
    expect((await restored.cookies()).some((cookie) => cookie.name === "vaganexo_session")).toBe(true);
    await restored.close();
  } finally {
    await restartedBrowser.close();
  }
});

test("E2E-EXT-01 authenticated password change rotates the current session", async ({ page }) => {
  const { email, password } = await createAndVerify(page, "password-change");
  await signIn(page, email, password);
  await expect(page.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
  const before = (await page.context().cookies()).find((cookie) => cookie.name === "vaganexo_session");
  expect(before).toBeDefined();

  await page.getByRole("link", { name: "Security settings" }).click();
  const changeSection = page.locator("section").filter({
    has: page.getByRole("heading", { name: "Change password" }),
  });
  const nextPassword = "Synthetic-Changed-Password-2048!";
  await changeSection.getByLabel("Current password").fill(password);
  await changeSection.getByRole("textbox", { name: "New password", exact: true }).fill(nextPassword);
  await changeSection.getByLabel("Confirm new password").fill(nextPassword);
  await changeSection.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByRole("status")).toContainText(/password changed/i);
  const after = (await page.context().cookies()).find((cookie) => cookie.name === "vaganexo_session");
  expect(after?.value).toBeTruthy();
  expect(after?.value).not.toBe(before?.value);

  await page.getByRole("link", { name: "Back to profiles" }).click();
  await expect(page.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await signIn(page, email, password);
  await expect(page.locator("p[role=alert]")).toBeVisible();
  expect((await page.context().cookies()).some((cookie) => cookie.name === "vaganexo_session")).toBe(false);
  await signIn(page, email, nextPassword);
  await expect(page.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
});

test("E2E-EXT-02 recovery-code regeneration and MFA disable use a fresh factor", async ({ page }) => {
  const { email, password } = await createAndVerify(page, "mfa-management");
  await signIn(page, email, password);
  await page.getByRole("link", { name: "Security settings" }).click();
  const { secret, recoveryCode, enrollmentStep } = await enableMfa(page, password);
  const mfaSection = page.locator("section").filter({
    has: page.getByRole("heading", { name: "Two-factor authentication" }),
  });
  await mfaSection.getByRole("button", { name: "Done" }).click();
  await mfaSection.getByLabel("Current password").fill(password);
  const regenerateTotp = await freshTotp(secret, enrollmentStep);
  await mfaSection.getByLabel("Six-digit code").fill(regenerateTotp.code);
  await mfaSection.getByRole("button", { name: "Replace codes" }).click();
  await expect(page.getByText(/Enabled · 10 unused recovery codes/)).toBeVisible();
  await expect(mfaSection.locator("ul li")).toHaveCount(10);
  const replacementCodes = await mfaSection.locator("ul li").allTextContents();
  expect(replacementCodes).toHaveLength(10);
  expect(replacementCodes).not.toContain(recoveryCode);

  await mfaSection.getByRole("button", { name: "Done" }).click();
  await mfaSection.getByLabel("Action").selectOption("disable");
  await mfaSection.getByLabel("Verification method").selectOption("recovery_code");
  await mfaSection.getByLabel("Current password").fill(password);
  await mfaSection.getByRole("textbox", { name: "Recovery code" }).fill(replacementCodes[0]);
  await mfaSection.getByRole("button", { name: "Disable" }).click();
  await expect(mfaSection.getByText("Disabled", { exact: true })).toBeVisible();

  await page.getByRole("link", { name: "Back to profiles" }).click();
  await expect(page.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await signIn(page, email, password);
  await expect(page.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
});
