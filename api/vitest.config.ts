import { defineConfig } from "vitest/config";
import { BaseSequencer, type TestSpecification } from "vitest/node";

/**
 * All API test files share one seeded database, so they run one at a time and in a fixed order: the read-only
 * catalog tests (api.test.ts) first, the workflow tests -- which change governed definitions -- last.
 */
class AlphabeticalSequencer extends BaseSequencer {
  override async sort(files: TestSpecification[]): Promise<TestSpecification[]> {
    return [...files].sort((a, b) => a.moduleId.localeCompare(b.moduleId));
  }
}

export default defineConfig({
  test: {
    include: ["test/**/*.test.ts"],
    globalSetup: ["test/global-setup.ts"],
    testTimeout: 15_000,
    hookTimeout: 180_000,
    fileParallelism: false,
    sequence: { sequencer: AlphabeticalSequencer },
  },
});
