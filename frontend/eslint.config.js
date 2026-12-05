// ESLint for the frontend: `npm run lint` (CI runs it on every push, see
// .github/workflows/frontend.yml). JavaScript's recommended rules plus React's rules of
// hooks; no style rules, since the code has no formatter to agree with.
import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'

export default [
  { ignores: ['dist/', 'coverage/', 'node_modules/'] },
  js.configs.recommended,
  {
    files: ['**/*.{js,jsx}'],
    languageOptions: {
      ecmaVersion: 'latest',
      sourceType: 'module',
      parserOptions: { ecmaFeatures: { jsx: true } },
      globals: { ...globals.browser },
    },
    plugins: { 'react-hooks': reactHooks },
    rules: {
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn',
      'no-unused-vars': ['error', { argsIgnorePattern: '^_', varsIgnorePattern: '^_', caughtErrors: 'none' }],
    },
  },
  {
    files: ['**/*.test.{js,jsx}', 'vite.config.js', 'eslint.config.js'],
    languageOptions: { globals: { ...globals.node } },
  },
  {
    // Expected strings in tests hold the narrow no-break spaces Intl puts in times.
    files: ['**/*.test.{js,jsx}'],
    rules: { 'no-irregular-whitespace': ['error', { skipTemplates: true, skipRegExps: true }] },
  },
]
