// Where the system tests (and the screenshot and demo scripts) point, and the check that
// it is the throwaway e2e stack (compose.e2e.yml), never the dev stack or a deployment:
// every run here signs up accounts and posts events, and the dev database once collected
// hundreds of them, which the crowd's tastes and "Popular on campus" read as real students.

export const FRONTEND_URL = process.env.FRONTEND_URL ?? 'http://localhost:5273'
export const API_URL = process.env.API_URL ?? 'http://localhost:8100'

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]'])
// The dev stack's ports (docker-compose.yml): the website and the API you develop against.
const DEV_PORTS = new Set(['5173', '8000'])

/** Why `url` may not be written to, or null when it is a local, non-dev address. */
export function refusal(url) {
  let parsed
  try {
    parsed = new URL(url)
  } catch {
    return `${url} is not a URL`
  }
  if (!LOCAL_HOSTS.has(parsed.hostname)) return `${url} is not on this machine (a deployment?)`
  if (DEV_PORTS.has(parsed.port)) return `${url} is the dev stack, whose database you develop against`
  return null
}

/** Throws unless both addresses are the throwaway stack. E2E_STACK_IS_DISPOSABLE=1 skips the
 *  check, for a stack you know holds nothing worth keeping (a CI runner on other ports). */
export function assertDisposable(frontend = FRONTEND_URL, api = API_URL) {
  if (process.env.E2E_STACK_IS_DISPOSABLE === '1') return
  const problems = [frontend, api].map(refusal).filter(Boolean)
  if (problems.length) {
    throw new Error(
      `Refusing to run: these scripts make accounts and events.\n  ${problems.join('\n  ')}\n` +
        'Start the throwaway stack with `npm run stack:up` (http://localhost:5273, http://localhost:8100),\n' +
        'or set E2E_STACK_IS_DISPOSABLE=1 for a stack you are sure holds nothing worth keeping.',
    )
  }
}
