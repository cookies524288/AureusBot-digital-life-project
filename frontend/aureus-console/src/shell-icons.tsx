const paths = {
  close: 'M3 2h1v1h1v1h1v1h1v1h2V5h1V4h1V3h1V2h2v2h-1v1h-1v1h-1v1h-1v2h1v1h1v1h1v1h1v2h-2v-1h-1v-1h-1v-1H9v-1H7v1H6v1H5v1H4v1H2v-2h1v-1h1v-1h1V9h1V7H5V6H4V5H3V4H2V2z',
  plus: 'M7 2h2v5h5v2H9v5H7V9H2V7h5z',
  zap: 'M9 1h3v2h-1v2h-1v2h4v2h-2v2h-2v2H8v2H5v-2h1v-2h1V9H2V7h2V5h2V3h3z',
  callDetail: 'M1 2h14v12H1zm2 2v8h10V4zm1 1h2v1h1v1H6v1H4V7h1V6H4zm4 4h4v1H8z',
  power: 'M7 1h2v7H7zM4 3h2v2H4v2H3v4h1v2h2v1h4v-1h2v-2h1V7h-1V5h-2V3h2v1h2v2h1v6h-1v2h-2v1H4v-1H2v-2H1V6h1V4h2z',
  refresh: 'M5 2h6v1h2V1h2v6H9V5h2V4H5v1H4v1H3v2H1V5h1V4h1V3h2zM1 9h6v2H5v1h6v-1h1v-1h1V8h2v3h-1v1h-1v1h-2v1H5v-1H3v2H1z',
  terminal: 'M2 3h2v1h1v1h1v1h1v1h1v2H7v1H6v1H5v1H4v1H2v-2h1v-1h1V9h1V7H4V6H3V5H2zm7 8h5v2H9z',
  home: 'M7 1h2v1h1v1h1v1h1v1h1v1h1v1h1v2h-2v5h-3v-4H6v4H3V9H1V7h1V6h1V5h1V4h1V3h1V2h1z',
  chat: 'M3 2h10v1h1v8h-1v1H8v1H7v1H6v1H4v-3H3v-1H2V3h1zm1 2v6h2v2h1v-1h1v-1h4V4zm1 1h6v1H5zm0 2h4v1H5z',
  pulse: 'M1 8h3V6h1V4h1V2h2v3h1v3h1v3h1V9h1V7h3v2h-2v2h-1v3h-2v-2H9v-3H8V6H7V5H6v3H5v2H1z',
  timeline: 'M2 1h3v3H4v2h1v4H4v2h1v3H2v-3h1v-2H2V6h1V4H2zm5 1h7v1H7zm0 5h5v2H7zm0 6h7v1H7z',
  inbox: 'M3 1h10v1h1v6h-2V5h-1v1h-2v1H7V6H5V5H4v3H2V2h1zm1 2v1h2v1h4V4h2V3zM1 8h5v2h4V8h5v6h-1v1H2v-1H1zm2 2v3h10v-3h-1v2H4v-2z',
  people: 'M2 2h4v4H2zm7 1h4v4H9zM1 8h6v6H1zm7 1h6v5H8z',
  learning: 'M1 2h5v1h2v1h1V3h2V2h4v11h-4v1H9v1H7v-1H5v-1H1zm2 2v7h3v1h1V6H6V5H4V4zm10 0h-1v1h-2v1H9v6h1v-1h3z',
  memory: 'M3 1h10v1h1v12h-1v1H3v-1H2V2h1zm1 2v4h8V3zm0 6v4h8V9zm2-5h4v2H6zm0 6h4v2H6z',
  prompt: 'M3 1h7v1h1v1h1v1h1v1h1v9h-1v1H3v-1H2V2h1zm1 2v10h8V6H9V3zm7 0v1h1v1h-1zM5 6h2v1h1v1h1v1H8v1H7v1H5V9h1V8H5zm4 4h2v1H9z',
  persona: 'M6 1h4v1h1v1h1v4h-1v1h-1v1H6V8H5V7H4V3h1V2h1zm0 3v2h1v1h2V6h1V4H9V3H7v1zm-1 6h6v1h2v2h1v2H2v-2h1v-2h2zm1 2v1H4v1h8v-1h-2v-1z',
  model: 'M7 1h2v1h2v1h2v1h1v8h-1v1h-2v1H9v1H7v-1H5v-1H3v-1H2V4h1V3h2V2h2zm0 2v1H5v1h2v1h2V5h2V4H9V3zM4 7v4h1v1h2V8H5V7zm7 0v1H9v4h2v-1h1V7z',
  organ: 'M1 1h4v1h1v4h1v1h2V6h1V2h1V1h4v1h1v4h-4v1h-1v1h-1v3h1v4H5v-4h2V9H6V8H5V7H4V6H0V2h1zm1 2v1h2V3zm10 0v1h2V3zM7 12v1h2v-1z',
  sliders: 'M8 2h4v1h1v1h2v2h-2v1h-1v1H8V7H7V6H1V4h6V3h1zm1 2v2h2V4zM4 9h4v1h1v1h6v2H9v1H8v1H4v-1H3v-1H1v-2h2v-1h1zm1 2v2h2v-2z',
  key: 'M9 1h4v1h1v1h1v5h-1v1H9v1H8v2H6v2H4v1H1v-4h1v-1h1V9h1V8h1V7h1V4h1V2h2zm1 2v1H8v3h1v1h3V7h1V4h-1V3zm0 1h2v2h-2z',
  theme: 'M5 1h6v1h2v1h1v2h1v6h-1v2h-1v1h-2v1H5v-1H3v-1H2v-2H1V5h1V3h1V2h2zm0 2v1H4v1H3v6h1v1h1v1h3V3z',
  logout: 'M2 1h6v2H3v10h5v2H2v-1H1V2h1zm8 3h2v1h1v1h1v1h1v2h-1v1h-1v1h-1v1h-2v-2h1V9H6V7h5V6h-1z',
  more: 'M1 7h3v3H1zm5 0h3v3H6zm5 0h3v3h-3z',
  plugin: 'M6 1h4v2h1v1h2v3h-2v1h1v2h-2v2H8v2H6v-2H4v-2H2V8h2V7H2V4h2V3h2zm0 4H4v3h2v2h4V8h2V5h-2V3H6z',
  password: 'M5 2h6v1h1v3h2v8H2V6h2V3h1zm1 2v2h4V4zm-2 4v4h8V8zm3 1h2v2H7z',
  arrowRight: 'M2 7h7V5h2v2h2v2h-2v2H9V9H2z',
}

export type ShellIconName = keyof typeof paths

export function ShellIcon({ name }: { name: ShellIconName }) {
  return <svg className="shell-icon" aria-hidden="true" viewBox="0 0 16 16" fill="currentColor" fillRule="evenodd" shapeRendering="crispEdges"><path d={paths[name]} /></svg>
}

const brandImage = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAADAAAAAwCAYAAABXAvmHAAAAAXNSR0IArs4c6QAAAARnQU1BAACxjwv8YQUAAAAJcEhZcwAADsMAAA7DAcdvqGQAAAE+SURBVGhD7ZDLbgMxDAPz/z/dXopAmUh+iUxz8AA87C49NPbxuFwuF/AzydfAi3XzMTh8egGeP/Us4x5y+0sxh3dDqvctKOUlVKFfRhRyVB3uSYgyDqqTbbbIxM5wpw1FHFSHO20o4qA63GlDEQfV4U4bijioDndaUMIxV+Jei0w4ywz2s7B7BA9zJBvchZ7MyecleIhyfu9CL/18nhIPULol2oQ7vMMSLFO4LDqAO9k9hrBEWZaK014WdktigRIe5nPGSYd78Tu7L/AjBVVG7HRmYf+N+IGHmRns8bmCO0zsvMFylRlVr3pPuFclhaUsbriXZcioXL1XULlH9zlCKvvD4RyiHFS6llGOKl1LuMZc3hecf8vpfuIesPqt8oBtxyYGlh2LdIB8Ty6cIN2TyjaQ7cpEm/zX7uVy+SS/J8BgvLpp8jwAAAAASUVORK5CYII='

export function BrandMark() {
  return <svg aria-hidden="true" className="shell-mark" viewBox="0 0 64 64"><circle cx="32" cy="32" r="30" /><image x="3" y="3" width="58" height="58" style={{ imageRendering: 'pixelated' }} href={brandImage} /></svg>
}

export function LoginMark() {
  return <svg aria-hidden="true" className="shell-mark" viewBox="0 0 64 64">
    <circle cx="32" cy="32" r="30" />
    <path fill="#000" fillRule="evenodd" d="M32 9.5C24.5 9.5 18.1 10.7 15.2 13.7C13.3 15.7 13.1 19.1 13 21.9C12.92 24.14 12.47 24.91 11.2 26.6L7 32.1C4.7 35.2 5.3 38.2 7.8 39.7C10.2 41.2 13.3 40.2 15.5 38.2C16.4 40.4 18.6 42.2 21 43.35L22 41.45C17.3 39.1 16 36.8 17.6 32.6C20.8914 23.96 43.1086 23.96 46.4 32.6C48 36.8 46.7 39.1 42 41.45L43 43.35C45.4 42.2 47.6 40.4 48.5 38.2C50.7 40.2 53.8 41.2 56.2 39.7C58.7 38.2 59.3 35.2 57 32.1L52.8 26.6C51.53 24.91 51.08 24.14 51 21.9C50.9 19.1 50.7 15.7 48.8 13.7C45.9 10.7 39.5 9.5 32 9.5ZM32 11.5C38.7 11.5 44.7 12.6 47.1 15C48.7 16.6 48.8 19.4 48.95 22.3C49.08 24.8 49.54 25.68 51 27.65L55.5 33.8Q56.8 35.7 56 36.5Q55.5 36.9 55 35.9L47.4 25.5C47 25 46.9 24.5 46.9 23.9C46.7 19.9 46.8 17.6 45.6 16.3C43.7 14.4 38.6 13.4 32 13.4S20.3 14.4 18.4 16.3C17.2 17.6 17.3 19.9 17.1 23.9Q17.1 24.8 16.6 25.5L9 35.9Q8.5 36.9 8 36.5Q7.2 35.7 8.5 33.8L13 27.65C14.46 25.68 14.92 24.8 15.05 22.3C15.2 19.4 15.3 16.6 16.9 15C19.3 12.6 25.3 11.5 32 11.5Z" />
    <g fill="none" stroke="#000" strokeLinecap="round" strokeLinejoin="round"><path strokeWidth="2.2" d="M21.5 42.4C18.1 44.8 15.7 48.8 14 54.4M42.5 42.4C45.9 44.8 48.3 48.8 50 54.4" /><path strokeWidth="1.5" d="M16.7 33.3Q19.3 32.6 21.8 33M16.8 36Q19.2 34.9 21.8 34.8M47.3 33.3Q44.7 32.6 42.2 33M47.2 36Q44.8 34.9 42.2 34.8M32 33.6Q31.7 36 27.8 37.1M32 33.6Q32.3 36 36.2 37.1" /></g>
    <path fill="#000" d="M29.8 32.1C29.8 31.3 34.2 31.3 34.2 32.1C34.2 32.9 32.8 34.3 32 34.3S29.8 32.9 29.8 32.1Z" />
  </svg>
}
