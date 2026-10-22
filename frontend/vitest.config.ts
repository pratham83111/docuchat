import type { ViteUserConfig } from "vitest/config";

// A plain object with a type-only import: this package is CommonJS, and vitest/config's
// CommonJS entry cannot be required on Node 20.
const config: ViteUserConfig = {
  test: {
    environment: "node",
    include: ["lib/**/*.test.ts"],
  },
};

export default config;
