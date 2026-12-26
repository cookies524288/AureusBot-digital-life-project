export interface ApiResponse<Data> {
  ok: boolean
  status: number
  data: Data | null
  retryAfter: string | null
}

interface ApiOptions extends RequestInit {
  ignoreUnauthorized?: boolean
  readHeaders?: (headers: Headers) => void
}

let sessionGeneration = 0
let onUnauthorized: () => void = () => {}

export function advanceApiSession() {
  sessionGeneration += 1
}

export function setUnauthorizedHandler(handler: () => void) {
  onUnauthorized = handler
}

interface ApiErrorDetail extends Record<string, unknown> {
  code: string
  message: string
}

function isApiErrorDetail(value: unknown): value is ApiErrorDetail {
  return typeof value === 'object' && value !== null && 'code' in value && typeof value.code === 'string'
    && 'message' in value && typeof value.message === 'string'
}

export class ApiError extends Error {
  readonly detail?: ApiErrorDetail

  constructor(readonly status: number, message: string, readonly retryAfter: string | null = null,
    options?: ErrorOptions & { detail?: ApiErrorDetail }) {
    super(message, options)
    this.name = 'ApiError'
    this.detail = options?.detail
  }
}

async function requestApi(path: string, options: ApiOptions) {
  if (!path.startsWith('/api/')) throw new TypeError('仅允许同源 /api/ 请求。')
  const { ignoreUnauthorized, readHeaders, ...init } = options
  const generation = sessionGeneration
  let response: Response
  try {
    response = await fetch(path, { ...init, credentials: 'same-origin', mode: 'same-origin', cache: 'no-store' })
  } catch (error) {
    if (init.signal?.aborted || (error instanceof DOMException && error.name === 'AbortError')) throw error
    return null
  }
  if (response.status === 401 && generation === sessionGeneration && !ignoreUnauthorized && !init.signal?.aborted) {
    onUnauthorized()
  }
  readHeaders?.(response.headers)
  return response
}

export async function api<Data>(path: string, options: ApiOptions = {}): Promise<ApiResponse<Data>> {
  const response = await requestApi(path, options)
  if (!response) return { ok: false, status: 0, data: null, retryAfter: null }
  const { ok, status } = response
  const retryAfter = response.headers.get('Retry-After')
  let data: Data | null = null
  if (status !== 204 && status !== 205 && options.method?.toUpperCase() !== 'HEAD') {
    try {
      data = await response.json() as Data
    } catch (error) {
      if (options.signal?.aborted || (error instanceof DOMException && error.name === 'AbortError')) throw error
      if (ok || !(error instanceof SyntaxError)) {
        throw new ApiError(status, '服务返回的内容无法读取。', retryAfter, { cause: error })
      }
    }
  }
  return { ok, status, data, retryAfter }
}

export async function apiFile(path: string, options: RequestInit = {}) {
  const response = await requestApi(path, options)
  if (!response) throw apiFailure({ ok: false, status: 0, data: null, retryAfter: null })
  if (!response.ok) {
    const retryAfter = response.headers.get('Retry-After')
    let data: unknown
    try {
      data = await response.json()
    } catch (error) {
      if (options.signal?.aborted || (error instanceof DOMException && error.name === 'AbortError')) throw error
    }
    throw apiFailure({ ok: false, status: response.status, data, retryAfter })
  }
  return response.blob()
}

export function apiFailure(response: ApiResponse<unknown>): ApiError {
  const { data, status, retryAfter } = response
  const detail = typeof data === 'object' && data !== null && 'detail' in data ? data.detail : null
  if (isApiErrorDetail(detail)) return new ApiError(status, detail.message, retryAfter, { detail })
  let message = typeof detail === 'string' && detail ? detail : status === 0
    ? '连不上 Aureus，请确认程序仍在运行。'
    : `请求失败（HTTP ${status}）。`
  if (status === 429 && retryAfter && /^\d+$/.test(retryAfter)) message += ` 请在 ${retryAfter} 秒后重试。`
  return new ApiError(status, message, retryAfter)
}

export function apiData<Data>(path: string, options?: ApiOptions): Promise<Data>
export function apiData<Data>(path: string, options: ApiOptions, allowNoContent: true): Promise<Data | undefined>
export async function apiData<Data>(path: string, options?: ApiOptions, allowNoContent = false): Promise<Data | undefined> {
  const response = await api<Data>(path, options)
  if (!response.ok) throw apiFailure(response)
  if (allowNoContent && (response.status === 204 || response.status === 205)) return undefined
  if (response.data === null) throw new ApiError(response.status, '服务未返回预期的数据。')
  return response.data
}

export function jsonPost(body: object): RequestInit {
  return { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}
