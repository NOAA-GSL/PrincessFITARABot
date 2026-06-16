import js from '@eslint/js';
import globals from 'globals';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import tseslint from 'typescript-eslint';

export default tseslint.config(
  // Build artifacts and generated output — never lint these.
  {
    ignores: ['dist', 'coverage', 'playwright-report', 'test-results'],
  },

  // Application + test source.
  {
    files: ['**/*.{ts,tsx}'],
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'module',
      globals: globals.browser,
    },
    plugins: {
      'react-hooks': reactHooks,
      'react-refresh': reactRefresh,
    },
    rules: {
      // Classic react-hooks rules only. The React-Compiler advisory rules in
      // recommended-latest (set-state-in-effect, incompatible-library) flag
      // intentional patterns (e.g. react-hook-form's watch()) and we don't use
      // the React Compiler, so they are intentionally left off.
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn',
      'react-refresh/only-export-components': [
        'warn',
        { allowConstantExport: true },
      ],
      // Allow intentionally-unused identifiers prefixed with an underscore.
      '@typescript-eslint/no-unused-vars': [
        'error',
        {
          argsIgnorePattern: '^_',
          varsIgnorePattern: '^_',
          caughtErrorsIgnorePattern: '^_',
        },
      ],
    },
  },

  // Vitest test files rely on injected globals (vitest config sets globals: true)
  // and use `any` freely for fixtures/mocks.
  {
    files: ['tests/**/*.{ts,tsx}'],
    languageOptions: {
      globals: { ...globals.node, ...globals.vitest },
    },
    rules: {
      '@typescript-eslint/no-explicit-any': 'off',
    },
  },

  // Config files run in Node (ESM and CommonJS variants).
  {
    files: ['*.config.{js,ts}', 'playwright.config.ts'],
    languageOptions: {
      globals: globals.node,
    },
  },
);
