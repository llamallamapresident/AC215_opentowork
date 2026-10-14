// The one error type the UI handles. Thrown by api.js (real backend) and mock.js alike,
// so pages treat both the same way.
//
// It lives in its own file because both import it. If mock.js imported it from api.js,
// the two files would import each other, and the `await import('./mock.js')` in api.js
// would wait forever: api.js waits for mock.js to load, mock.js waits for api.js to
// finish. The symptom is a blank page with no error.

function describe(status, detail) {
  if (typeof detail === 'string') return detail
  // FastAPI's 422 body: a list of {loc, msg, type}. Show the messages.
  if (Array.isArray(detail)) return detail.map((d) => d.msg ?? JSON.stringify(d)).join(' ')
  return `Request failed (${status})`
}

export class ApiError extends Error {
  /** @param {number} status HTTP status. @param {unknown} detail The backend's `detail` field. */
  constructor(status, detail) {
    super(describe(status, detail))
    this.status = status
    this.detail = detail
  }
}
