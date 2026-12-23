/** `npm run docs:screenshots`: the E2E configuration, but only the README screenshot script (Phase 9d). */
import { defineConfig } from "@playwright/test";
import base from "../playwright.config";

export default defineConfig({ ...base, testDir: ".", testMatch: "screenshots.spec.ts", testIgnore: [], reporter: "list" });
