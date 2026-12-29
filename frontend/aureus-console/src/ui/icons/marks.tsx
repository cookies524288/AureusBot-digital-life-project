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

export function QQMark() {
  return <svg aria-hidden="true" viewBox="0 0 16 16" fill="currentColor" shapeRendering="crispEdges">
    <path d="M5 1h6v1h2v2h1v5h1v3h-2v2h1v1H9v-1H7v1H2v-1h1v-2H1V9h1V4h1V2h2z"/>
    <path fill="var(--surface,#fff)" d="M5 5h2v2H5zm4 0h2v2H9zm-4 5h6v3H5z"/>
    <path fill="#d17b33" d="M6 8h4v1H6z"/>
  </svg>
}
