import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";
export default defineConfig([
  ...nextVitals,
  ...nextTs,
  globalIgnores([
    ".next/**",
    ".next-e2e/**",
    ".next-check/**",
    "src/shared/api/generated.ts",
    "playwright-report/**",
    "test-results/**",
  ]),
  { rules: { "@typescript-eslint/no-explicit-any": "error" } },
]);
