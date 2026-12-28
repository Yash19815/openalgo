/** A failed NIFTY Algo request, in words a trader can act on. */
export interface NiftyApiError {
  code: string | null
  message: string
  reasons: string[]
  /** Settings the backend refused, by their stored name. */
  fields: string[]
}

/** What an HTTP client says when it has nothing better: no use to a trader. */
const TECHNICAL = /^(request failed with status code|network error|timeout of|http \d|\d{3}$)/i

export function describeError(
  error: unknown,
  fallback = 'OpenAlgo did not answer. Check that it is running, then try again.'
): NiftyApiError {
  const response =
    error && typeof error === 'object' && 'response' in error
      ? (error as { response?: { data?: unknown } }).response
      : undefined
  const data =
    response?.data && typeof response.data === 'object'
      ? (response.data as {
          code?: unknown
          reasons?: unknown
          fields?: unknown
          message?: unknown
        })
      : {}
  const message =
    typeof data.message === 'string' ? data.message : error instanceof Error ? error.message : ''
  return {
    code: typeof data.code === 'string' ? data.code : null,
    message: message && !TECHNICAL.test(message) ? message : fallback,
    reasons: Array.isArray(data.reasons)
      ? data.reasons.filter((item): item is string => typeof item === 'string')
      : [],
    fields: Array.isArray(data.fields)
      ? data.fields.flat().filter((item): item is string => typeof item === 'string')
      : [],
  }
}
