import { expect, it } from "vitest";
import config from "../../vite.config.ts";
it("proxies only API namespaces to distinct services, leaving browser deep links local", () => {
  const proxy = config.server?.proxy as Record<string, { target: string; rewrite?: (path: string) => string }>;
  expect(proxy["/research"]).toBeUndefined();
  expect(proxy["/api/v1/research"].target).not.toBe(proxy["/api/v1/system"].target);
  expect(proxy["/api/v1/research"].target).not.toBe(proxy["/api/v1"].target);
  expect(proxy["/api/v1/research"].rewrite?.("/api/v1/research/datasets?limit=10")).toBe("/research/datasets?limit=10");
  expect(Object.keys(proxy).indexOf("/api/v1/research")).toBeLessThan(Object.keys(proxy).indexOf("/api/v1"));
});
