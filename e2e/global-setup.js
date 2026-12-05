// Runs once before any test: stop unless the tests point at the throwaway stack (stack.js).
import { assertDisposable } from './stack.js'

export default function globalSetup() {
  assertDisposable()
}
