/// <reference types="@testing-library/jest-dom/vitest" />
import * as matchers from "@testing-library/jest-dom/matchers";
import { cleanup } from "@testing-library/react";
import { afterEach, expect, vi } from "vitest";
import { resetTracking } from "../tracking";

// Register the DOM matchers on the `expect` this setup file imports (the same instance as the test files), instead of
// importing "@testing-library/jest-dom/vitest": that file is loaded as an external package and its `expect.extend`
// intermittently reached another instance ("Invalid Chai property: toBeInTheDocument", 37 failures, Phase 9a).
expect.extend(matchers);

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  resetTracking();
});
