import { api, apiData, jsonPost } from './api'
import type { ApiEndpoints } from './generated/api-types'

type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
type EndpointKey = keyof ApiEndpoints
export type EndpointResponse<Key extends EndpointKey> = ApiEndpoints[Key]['response']
export type EndpointBody<Key extends EndpointKey> = ApiEndpoints[Key] extends { body?: infer Body } ? Body : never

type EndpointPath<Verb extends Method, Content extends string = 'application/json'> = {
  [Key in EndpointKey]: Key extends `${Verb} ${infer Path}`
    ? unknown extends EndpointResponse<Key> ? never
      : [EndpointResponse<Key>] extends [never] ? never
      : ApiEndpoints[Key] extends { responseContent: 'application/json' } | { response: void; responseContent?: never }
        ? ApiEndpoints[Key] extends { bodyContent: infer BodyContent }
          ? BodyContent extends Content ? Path : never
          : Content extends 'application/json' ? Path : never
        : never
    : never
}[EndpointKey]
type KeyFor<Verb extends Method, Path extends string> = Extract<`${Verb} ${Path}`, EndpointKey>
type TransportOptions = Omit<NonNullable<Parameters<typeof apiData>[1]>, 'method' | 'body'>
type RouteOptions = TransportOptions & { path?: object; query?: object }
type ParametersFor<Key extends EndpointKey, Name extends 'path' | 'query'> = Name extends keyof ApiEndpoints[Key]
  ? Pick<ApiEndpoints[Key], Name>
  : { [Parameter in Name]?: never }
type EndpointOptions<Key extends EndpointKey> = TransportOptions & ParametersFor<Key, 'path'> & ParametersFor<Key, 'query'>
type OptionsArg<Key extends EndpointKey> = ApiEndpoints[Key] extends { path: object } | { query: object }
  ? [options: EndpointOptions<Key>]
  : [options?: EndpointOptions<Key>]
type BodyArg<Key extends EndpointKey> = [EndpointBody<Key>] extends [never] ? undefined : EndpointBody<Key>

function route(path: string, { path: parameters, query, ...options }: RouteOptions = {}) {
  if (parameters) {
    path = path.replace(/\{([^}]+)\}/g, (_match, name: string) => {
      return encodeURIComponent(String((parameters as Record<string, unknown>)[name]))
    })
  }
  if (query) {
    const search = new URLSearchParams()
    for (const [name, value] of Object.entries(query)) {
      if (value === undefined || value === null) continue
      for (const item of Array.isArray(value) ? value : [value]) search.append(name, String(item))
    }
    if (search.size) path += `?${search}`
  }
  return { path, options }
}

function requestOptions(method: Method, path: string, options?: RouteOptions, body?: unknown) {
  const target = route(path, options)
  const json = body === undefined ? undefined : jsonPost(body as object)
  const headers = json && target.options.headers ? new Headers(target.options.headers) : target.options.headers ?? json?.headers
  if (headers instanceof Headers && json && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  return [target.path, { ...json, ...target.options, method, headers }] as const
}

function request<Reply>(method: Method, path: string, options?: RouteOptions, body?: unknown) {
  // 204/205 由传输层识别，生成契约为对应端点声明 void。
  return apiData<Reply>(...requestOptions(method, path, options, body), true) as Promise<Reply>
}

export function typedGet<Path extends EndpointPath<'GET'>>(path: Path, ...[options]: OptionsArg<KeyFor<'GET', NoInfer<Path>>>) {
  return request<EndpointResponse<KeyFor<'GET', Path>>>('GET', path, options)
}

export function typedPost<Path extends EndpointPath<'POST'>>(path: Path, body: BodyArg<KeyFor<'POST', NoInfer<Path>>>,
  ...[options]: OptionsArg<KeyFor<'POST', NoInfer<Path>>>) {
  return request<EndpointResponse<KeyFor<'POST', Path>>>('POST', path, options, body)
}

export function typedPut<Path extends EndpointPath<'PUT'>>(path: Path, body: BodyArg<KeyFor<'PUT', NoInfer<Path>>>,
  ...[options]: OptionsArg<KeyFor<'PUT', NoInfer<Path>>>) {
  return request<EndpointResponse<KeyFor<'PUT', Path>>>('PUT', path, options, body)
}

export function typedPatch<Path extends EndpointPath<'PATCH'>>(path: Path, body: BodyArg<KeyFor<'PATCH', NoInfer<Path>>>,
  ...[options]: OptionsArg<KeyFor<'PATCH', NoInfer<Path>>>) {
  return request<EndpointResponse<KeyFor<'PATCH', Path>>>('PATCH', path, options, body)
}

export function typedDelete<Path extends EndpointPath<'DELETE'>>(path: Path, ...[options]: OptionsArg<KeyFor<'DELETE', NoInfer<Path>>>) {
  return request<EndpointResponse<KeyFor<'DELETE', Path>>>('DELETE', path, options)
}

export function typedGetResponse<Path extends EndpointPath<'GET'>>(path: Path, ...[options]: OptionsArg<KeyFor<'GET', NoInfer<Path>>>) {
  return api<EndpointResponse<KeyFor<'GET', Path>>>(...requestOptions('GET', path, options))
}

export function typedPostResponse<Path extends EndpointPath<'POST'>>(path: Path, body: BodyArg<KeyFor<'POST', NoInfer<Path>>>,
  ...[options]: OptionsArg<KeyFor<'POST', NoInfer<Path>>>) {
  return api<EndpointResponse<KeyFor<'POST', Path>>>(...requestOptions('POST', path, options, body))
}

export function typedPostForm<Path extends EndpointPath<'POST', 'multipart/form-data'>>(path: Path,
  values: EndpointBody<KeyFor<'POST', NoInfer<Path>>>, ...[options]: OptionsArg<KeyFor<'POST', NoInfer<Path>>>) {
  const body = new FormData()
  for (const [name, value] of Object.entries(values as object)) {
    if (value !== undefined) body.set(name, value instanceof Blob ? value : String(value))
  }
  const target = route(path, options)
  return api<EndpointResponse<KeyFor<'POST', Path>>>(target.path, { ...target.options, method: 'POST', body })
}
