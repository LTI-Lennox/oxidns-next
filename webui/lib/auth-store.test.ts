/*
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

import { afterEach, expect, it, vi } from "vitest";

afterEach(() => vi.unstubAllGlobals());

it("opens the console with the default backend when saved settings contain malformed JSON", async () => {
  vi.resetModules();
  vi.stubGlobal("window", {
    localStorage: {
      getItem: () => "{invalid",
      setItem: () => {},
      removeItem: () => {},
      length: 0,
    },
  });

  const { useAuthStore } = await import("./auth-store");
  expect(useAuthStore.getState().serverConfig.url).toBe("/api");
  expect(useAuthStore.getState().isHydrated).toBe(true);
});
