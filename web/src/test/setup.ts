import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import { resetTracking } from "../tracking";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  resetTracking();
});
