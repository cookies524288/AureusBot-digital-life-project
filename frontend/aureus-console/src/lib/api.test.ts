import { afterEach, describe, expect, test, vi } from 'vitest'

import { advanceApiSession, api, apiData, apiFile, setUnauthorizedHandler } from './api'

afterEach(() => {
  setUnauthorizedHandler(() => {})
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('现有同源 JSON API 合同', () => {
  test('返回状态与 JSON，保留 cookie，只允许 /api/ 相对地址', async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ online: true }))
    vi.stubGlobal('fetch', fetch)
    const signal = new AbortController().signal
    await expect(api('/api/status', { signal, credentials: 'omit' })).resolves.toEqual({
      ok: true, status: 200, data: { online: true }, retryAfter: null,
    })
    expect(fetch).toHaveBeenCalledWith('/api/status', expect.objectContaining({ signal, credentials: 'same-origin', mode: 'same-origin' }))
    await expect(api('//example.invalid/api/status')).rejects.toThrow('仅允许同源')
    expect(fetch).toHaveBeenCalledTimes(1)
  })

  test('仅当前会话的 401 通知认证；403 和改密的凭据错误不登出', async () => {
    const unauthorized = vi.fn()
    setUnauthorizedHandler(unauthorized)
    let settle!: (response: Response) => void
    vi.stubGlobal('fetch', vi.fn()
      .mockImplementationOnce(() => new Promise(resolve => { settle = resolve }))
      .mockResolvedValueOnce(Response.json({ detail: '拒绝访问' }, { status: 403 }))
      .mockResolvedValueOnce(Response.json({ detail: '旧密码错误' }, { status: 401 }))
      .mockResolvedValueOnce(Response.json({ detail: '登录失效' }, { status: 401 })))
    const old = api('/api/timeline')
    advanceApiSession()
    settle(Response.json({}, { status: 401 }))
    await old
    await expect(apiData('/api/timeline')).rejects.toMatchObject({ status: 403, message: '拒绝访问' })
    await api('/api/password', { ignoreUnauthorized: true })
    expect(unauthorized).not.toHaveBeenCalled()
    await expect(apiData('/api/timeline')).rejects.toMatchObject({ status: 401, message: '登录失效' })
    expect(unauthorized).toHaveBeenCalledTimes(1)
  })

  test('保留 5xx 原因、429 Retry-After，并单独报告网络错误', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(Response.json({ detail: '核心未开始执行' }, { status: 503 }))
      .mockResolvedValueOnce(Response.json({ detail: '尝试过多' }, { status: 429, headers: { 'Retry-After': '15' } }))
      .mockRejectedValueOnce(new TypeError('Failed to fetch')))
    await expect(apiData('/api/status')).rejects.toMatchObject({ status: 503, message: '核心未开始执行' })
    await expect(apiData('/api/login')).rejects.toMatchObject({ status: 429, retryAfter: '15', message: '尝试过多 请在 15 秒后重试。' })
    await expect(apiData('/api/status')).rejects.toMatchObject({ status: 0, message: expect.stringContaining('连不上 Aureus') })
  })

  test('主动请求超过旧 10 秒硬超时仍认同真实回执，调用方取消不改写', async () => {
    vi.useFakeTimers()
    let settle!: (response: Response) => void
    const fetch = vi.fn().mockImplementationOnce(() => new Promise(resolve => { settle = resolve }))
    vi.stubGlobal('fetch', fetch)
    const request = apiData('/api/timeline')
    await vi.advanceTimersByTimeAsync(61_000)
    expect(fetch.mock.calls[0][1].signal).toBeUndefined()
    settle(Response.json({ records: [] }))
    await expect(request).resolves.toEqual({ records: [] })

    const controller = new AbortController()
    controller.abort()
    fetch.mockRejectedValueOnce(controller.signal.reason)
    await expect(apiData('/api/timeline', { signal: controller.signal })).rejects.toBe(controller.signal.reason)
  })

  test('下载保留二进制响应，只有当前会话 401 触发认证回跳', async () => {
    const unauthorized = vi.fn()
    setUnauthorizedHandler(unauthorized)
    let settle!: (response: Response) => void
    const bytes = new Uint8Array([80, 75, 3, 4])
    vi.stubGlobal('fetch', vi.fn()
      .mockImplementationOnce(() => new Promise(resolve => { settle = resolve }))
      .mockResolvedValueOnce(new Response(bytes, { headers: { 'Content-Type': 'application/zip' } }))
      .mockResolvedValueOnce(Response.json({ detail: '范围已变更' }, { status: 409 }))
      .mockResolvedValueOnce(Response.json({ detail: '登录失效' }, { status: 401 })))
    const previous = apiFile('/api/resources/memory/bundles/export')
    const rejected = expect(previous).rejects.toMatchObject({ status: 401 })
    advanceApiSession()
    settle(Response.json({ detail: '旧会话失效' }, { status: 401 }))
    await rejected
    expect(unauthorized).not.toHaveBeenCalled()
    const bundle = await apiFile('/api/resources/memory/bundles/export')
    expect(bundle.type).toBe('application/zip')
    expect(new Uint8Array(await bundle.arrayBuffer())).toEqual(bytes)
    await expect(apiFile('/api/resources/memory/bundles/export')).rejects.toMatchObject({ status: 409, message: '范围已变更' })
    await expect(apiFile('/api/resources/memory/bundles/export')).rejects.toMatchObject({ status: 401, message: '登录失效' })
    expect(unauthorized).toHaveBeenCalledOnce()
  })
})
