import js from "@eslint/js";
import tseslint from "typescript-eslint";
import ownership from "./architecture/eslint-plugin.mjs";

export default [
  {
    ignores: [
      "**/node_modules/**",
      "**/dist/**",
      ".ingress/**",
      ".egress/**",
      "output/**",
      "tests/output/**",
      "architecture/tests/fixtures/**",
    ],
  },
  {
    files: ["**/*.mjs"],
    ...js.configs.recommended,
    languageOptions: {
      globals: {
        process: "readonly",
        console: "readonly",
        Buffer: "readonly",
        setTimeout: "readonly",
        clearTimeout: "readonly",
        URL: "readonly",
      },
    },
  },
  ...tseslint.configs.recommendedTypeChecked.map((config) => ({
    ...config,
    files: ["apps/**/*.ts", "components/**/*.ts"],
  })),
  {
    files: ["apps/**/*.ts", "components/**/*.ts"],
    languageOptions: {
      parserOptions: {
        projectService: true,
        tsconfigRootDir: import.meta.dirname,
      },
    },
    plugins: { ownership },
    rules: { "ownership/boundaries": ["error", { root: import.meta.dirname }] },
  },
  {
    files: ["components/*/tests/**/*.ts"],
    languageOptions: {
      parserOptions: {
        projectService: false,
        project: ["./components/*/tsconfig.tests.json"],
      },
    },
  },
];
