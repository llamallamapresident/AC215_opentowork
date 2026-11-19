// Catalog's state in the URL, so Back and shared links keep it: the filters (filters.js
// lists the parameters), the sort (?sort=match is "For you"; Date is the default) and the
// view (?view=map). A parameter at its default is left out, so a bare /catalog is always
// the defaults.
//
// Every change is one URL update. react-router builds each update from the URL as it was
// when the page last rendered, so two updates in the same click (say, clearing the search
// and then a type) would undo each other; `update` takes them all at once, and `reset` is
// one update too.
//
// The nav link is a bare /catalog, so the page remembers where the user left it: the
// query is saved per account in sessionStorage on every change, and put back (replacing
// the bare address) when the page opens with no parameters at all.
import { useEffect, useLayoutEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { getEmail, getToken } from './auth.js'
import { DEFAULT_FILTERS, readParams, writeParams } from './filters.js'

// Not part of what is remembered: an open event, the daily picks.
const TRANSIENT = ['event', 'picks']

const storageKey = () => `yardbird.catalog.${getEmail() ?? getToken() ?? ''}`

function readSaved() {
  try {
    return sessionStorage.getItem(storageKey()) ?? ''
  } catch {
    return ''
  }
}

function save(params) {
  const kept = new URLSearchParams(params)
  for (const key of TRANSIENT) kept.delete(key)
  try {
    sessionStorage.setItem(storageKey(), kept.toString())
  } catch {
    // Storage refused (a private window): the page just starts from the defaults.
  }
}

/**
 * { filters, sort, view, update, reset }.
 * update({ when: 'any', types: ['arts'], sort: 'match', view: 'map' }): any filter fields
 * plus sort and view, written together. `animate`: glide the tiles into place (a view
 * transition); off for changes that should land instantly.
 * reset(): every filter back to its default, keeping the sort, the view and an open event.
 */
export function useFilters() {
  const [params, setParams] = useSearchParams()
  // The saved query, while it is being put back: read from the first render on, so the
  // defaults never flash before it lands.
  const [restoring, setRestoring] = useState(() => (params.toString() === '' ? readSaved() : ''))
  const shown = restoring && params.toString() === '' ? new URLSearchParams(restoring) : params

  useLayoutEffect(() => {
    if (restoring) setParams(new URLSearchParams(restoring), { replace: true })
    // Once, on arriving.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (restoring && params.toString() !== '') setRestoring('')
  }, [params, restoring])

  const query = shown.toString()
  useEffect(() => {
    save(new URLSearchParams(query))
  }, [query])

  const state = useMemo(() => readParams(new URLSearchParams(query)), [query])

  function update(changes, { animate = true } = {}) {
    const { sort, view, ...filters } = changes
    setRestoring('')
    setParams((next) => writeParams(next, { filters, sort, view }), { replace: true, viewTransition: animate })
  }

  const reset = (options) => update({ ...DEFAULT_FILTERS }, options)

  return { ...state, update, reset }
}
