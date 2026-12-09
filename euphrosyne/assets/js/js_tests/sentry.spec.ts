import type { BrowserOptions } from "@sentry/browser";
import { beforeAll, describe, expect, it, vi } from "vitest";

const { init } = vi.hoisted(() => ({ init: vi.fn() }));

vi.mock("@sentry/browser", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@sentry/browser")>()),
  init,
}));

vi.mock("../../../../shared/js/jwt", () => ({ jwtFetch: vi.fn() }));

describe("Sentry.init", () => {
  let options: BrowserOptions;

  beforeAll(async () => {
    window.gettext = (text: string) => text;
    await import("../sentry");
    expect(init).toHaveBeenCalledOnce();
    options = init.mock.calls[0][0];
  });

  it("does not collect personal data", () => {
    expect(options.dataCollection).toEqual({
      userInfo: false,
      cookies: false,
      httpHeaders: {
        request: { allow: ["User-Agent", "Referer"] },
        response: false,
      },
      httpBodies: [],
      graphQL: { document: false, variables: false },
    });
  });

  it("keeps tracing, replay and feedback", () => {
    expect(options.tracesSampleRate).toBe(0.1);
    expect(options.integrations).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ name: "BrowserTracing" }),
        expect.objectContaining({ name: "Replay" }),
        expect.objectContaining({ name: "Feedback" }),
      ]),
    );
  });
});
