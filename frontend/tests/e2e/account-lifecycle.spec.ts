import { randomUUID } from "node:crypto";
import { expect, test, type Browser, type Page } from "@playwright/test";

const webUrl = process.env.E2E_WEB_URL ?? "http://127.0.0.1:18030";
const mailpitUrl = process.env.E2E_MAILPIT_URL ?? "http://127.0.0.1:18025";

type MailSummary = {
  ID?: string;
  Id?: string;
  id?: string;
  To?: unknown;
};

async function waitForVerificationMessage(email: string): Promise<string> {
  let messageId: string | undefined;
  await expect
    .poll(
      async () => {
        const response = await fetch(`${mailpitUrl}/api/v1/messages`);
        if (!response.ok) return false;
        const body = (await response.json()) as { messages?: MailSummary[] };
        const match = body.messages?.find((message) =>
          JSON.stringify(message.To ?? "").toLowerCase().includes(email.toLowerCase()),
        );
        messageId = match?.ID ?? match?.Id ?? match?.id;
        return Boolean(messageId);
      },
      { timeout: 20_000, message: "verification message not received by isolated Mailpit" },
    )
    .toBe(true);

  if (!messageId) throw new Error("E2E-01 failed: verification message is unavailable");
  const detailResponse = await fetch(`${mailpitUrl}/api/v1/message/${messageId}`);
  if (!detailResponse.ok) throw new Error("E2E-01 failed: message retrieval failed");
  const detail = (await detailResponse.json()) as { Text?: string; HTML?: string };
  const content = `${detail.Text ?? ""}\n${detail.HTML ?? ""}`;
  const link = content.match(/http:\/\/127\.0\.0\.1:18030\/verify-email#token=([^\s"&<>]+)/i)?.[0];
  if (!link) throw new Error("E2E-01 failed: expected local verification link was absent");
  return link;
}

async function assertNoPersistedAuthArtifacts(page: Page): Promise<void> {
  const hasPersistentArtifact = await page.evaluate(() => {
    const entries = [localStorage, sessionStorage].flatMap((storage) =>
      Array.from({ length: storage.length }, (_, index) => {
        const key = storage.key(index) ?? "";
        return `${key}=${storage.getItem(key) ?? ""}`.toLowerCase();
      }),
    );
    return entries.some((entry) =>
      /csrf|session|recovery.?code|totp|mfa.?secret|verification.?token|reset.?token/.test(entry),
    );
  });
  expect(hasPersistentArtifact).toBe(false);
}

test("E2E-01 registration, verification, and authenticated profile access", async ({
  browser,
}: {
  browser: Browser;
}) => {
  const email = `lifecycle-${randomUUID()}@example.test`;
  const context = await browser.newContext();
  const page = await context.newPage();
  let stage = "open registration page";
  let registrationStatus: number | undefined;
  const consoleErrorCategories = new Set<string>();
  page.on("response", (response) => {
    if (response.url().includes("/api/v1/auth/register")) {
      registrationStatus = response.status();
    }
  });
  page.on("console", (message) => {
    if (message.type() !== "error") return;
    const text = message.text().toLowerCase();
    const category = text.includes("404")
      ? "http_404"
      : text.includes("401")
        ? "http_401"
        : text.includes("failed to load resource")
          ? "failed_resource"
          : text.includes("hydration")
            ? "hydration"
            : text.includes("net::err")
              ? "network"
              : "other";
    consoleErrorCategories.add(category);
  });

  try {
    await page.goto(`${webUrl}/register`);
    stage = "fill registration form";
    await page.getByLabel("Email").fill(email);
    stage = "submit registration form";
    await page.getByRole("button", { name: /create account/i }).click();
    stage = "wait for generic verification confirmation";
    await expect(page).toHaveURL(/\/verification-sent$/);
    await expect(page.getByText(/if your email is eligible/i)).toBeVisible();

    stage = "verify no authenticated cookie before email confirmation";
    const initialCookies = await context.cookies();
    expect(initialCookies.some((cookie) => cookie.name === "vaganexo_session")).toBe(false);

    stage = "receive verification message from isolated Mailpit";
    const verificationLink = await waitForVerificationMessage(email);
    stage = "open verification link without consuming token on GET";
    await page.goto(verificationLink);
    await expect(page.getByLabel("Password", { exact: true })).toBeVisible();
    expect(await page.evaluate(() => location.hash.length === 0)).toBe(true);
    await assertNoPersistedAuthArtifacts(page);

    stage = "complete email verification and set password";
    await page.getByLabel("Password", { exact: true }).fill("Synthetic-Test-Password-2048!");
    await page.getByLabel("Confirm password").fill("Synthetic-Test-Password-2048!");
    await page.getByRole("button", { name: /confirm email and set password/i }).click();
    await expect(page.getByText(/email address has been verified/i)).toBeVisible();
    await assertNoPersistedAuthArtifacts(page);

    stage = "log in and access authenticated profile page";
    await page.getByRole("link", { name: /continue to sign in/i }).click();
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password", { exact: true }).fill("Synthetic-Test-Password-2048!");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("heading", { name: "Your Profiles" })).toBeVisible();
    await expect(page.getByText(`Signed in as ${email}`)).toBeVisible();

    const sessionCookie = (await context.cookies()).find(
      (cookie) => cookie.name === "vaganexo_session",
    );
    expect(sessionCookie?.httpOnly).toBe(true);
    expect(sessionCookie?.sameSite).toBe("Lax");
    await assertNoPersistedAuthArtifacts(page);
    console.log(`browser_console_error_categories=${[...consoleErrorCategories].join(",") || "none"}`);
  } catch {
    throw new Error(
      `E2E-01 failed during ${stage} (registration HTTP ${registrationStatus ?? "not observed"}); diagnostics omit tokens and message contents`,
    );
  } finally {
    await context.clearCookies();
    await context.close();
  }
});
