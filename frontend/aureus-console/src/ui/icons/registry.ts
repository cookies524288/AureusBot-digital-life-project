const shellPaths = {
  close: 'M3 2h2v1h-2zM11 2h2v1h-2zM3 3h3v1h-3zM10 3h3v1h-3zM3 4h4v1h-4zM9 4h3v1h-3zM4 5h7v1h-7zM5 6h5v1h-5zM6 7h5v1h-5zM7 8h5v1h-5zM6 9h3v1h-3zM10 9h3v1h-3zM5 10h3v1h-3zM11 10h3v1h-3zM4 11h3v1h-3zM12 11h2v1h-2zM4 12h2v1h-2z',
  plus: 'M7 1h2v1h-2zM7 2h2v1h-2zM7 3h2v1h-2zM7 4h2v1h-2zM7 5h2v1h-2zM2 6h12v1h-12zM2 7h12v1h-12zM2 8h12v1h-12zM7 9h2v1h-2zM7 10h2v1h-2zM7 11h2v1h-2zM7 12h2v1h-2zM7 13h2v1h-2z',
  zap: 'M9 1h3v1h-3zM8 2h3v1h-3zM7 3h3v1h-3zM6 4h4v1h-4zM6 5h3v1h-3zM5 6h3v1h-3zM4 7h9v1h-9zM3 8h9v1h-9zM8 9h3v1h-3zM8 10h2v1h-2zM8 11h2v1h-2zM7 12h2v1h-2zM7 13h1v1h-1z',
  callDetail: 'M2 2h12v1h-12zM2 3h12v1h-12zM2 4h2v1h-2zM12 4h2v1h-2zM2 5h2v1h-2zM6 5h4v1h-4zM12 5h2v1h-2zM2 6h2v1h-2zM6 6h4v1h-4zM12 6h2v1h-2zM2 7h2v1h-2zM12 7h2v1h-2zM2 8h2v1h-2zM6 8h2v1h-2zM12 8h2v1h-2zM2 9h2v1h-2zM6 9h2v1h-2zM12 9h2v1h-2zM2 10h2v1h-2zM12 10h2v1h-2zM2 11h2v1h-2zM12 11h2v1h-2zM2 12h12v1h-12zM2 13h12v1h-12z',
  power: 'M7 1h2v1h-2zM7 2h2v1h-2zM3 3h3v1h-3zM7 3h2v1h-2zM11 3h2v1h-2zM3 4h3v1h-3zM7 4h2v1h-2zM11 4h3v1h-3zM3 5h2v1h-2zM7 5h2v1h-2zM12 5h2v1h-2zM3 6h2v1h-2zM7 6h2v1h-2zM12 6h2v1h-2zM3 7h2v1h-2zM7 7h2v1h-2zM12 7h2v1h-2zM3 8h2v1h-2zM12 8h2v1h-2zM3 9h2v1h-2zM12 9h2v1h-2zM3 10h2v1h-2zM11 10h3v1h-3zM3 11h3v1h-3zM10 11h3v1h-3zM4 12h8v1h-8zM5 13h6v1h-6z',
  refresh: 'M4 1h6v1h-6zM3 2h8v1h-8zM12 2h2v1h-2zM2 3h3v1h-3zM9 3h5v1h-5zM2 4h2v1h-2zM10 4h4v1h-4zM2 5h2v1h-2zM9 5h5v1h-5zM9 6h5v1h-5zM2 9h5v1h-5zM2 10h5v1h-5zM12 10h2v1h-2zM2 11h3v1h-3zM11 11h3v1h-3zM2 12h4v1h-4zM10 12h3v1h-3zM2 13h10v1h-10zM5 14h6v1h-6z',
  terminal: 'M2 3h2v1h-2zM2 4h3v1h-3zM3 5h3v1h-3zM4 6h3v1h-3zM5 7h3v1h-3zM6 8h2v1h-2zM5 9h2v1h-2zM4 10h2v1h-2zM2 11h3v1h-3zM9 11h5v1h-5zM2 12h2v1h-2zM9 12h5v1h-5z',
  home: 'M7 2h2v1h-2zM7 3h4v1h-4zM5 4h7v1h-7zM4 5h9v1h-9zM2 6h12v1h-12zM2 7h12v1h-12zM4 8h8v1h-8zM4 9h8v1h-8zM4 10h8v1h-8zM4 11h8v1h-8zM4 12h8v1h-8z',
  chat: 'M3 2h10v1h-10zM2 3h12v1h-12zM2 4h12v1h-12zM2 5h3v1h-3zM11 5h3v1h-3zM2 6h12v1h-12zM2 7h12v1h-12zM2 8h3v1h-3zM9 8h5v1h-5zM2 9h12v1h-12zM2 10h12v1h-12zM3 11h10v1h-10zM5 12h2v1h-2zM5 13h1v1h-1z',
  pulse: 'M6 4h2v1h-2zM5 5h3v1h-3zM5 6h4v1h-4zM4 7h2v1h-2zM7 7h2v1h-2zM12 7h3v1h-3zM1 8h5v1h-5zM8 8h1v1h-1zM11 8h4v1h-4zM1 9h4v1h-4zM8 9h2v1h-2zM11 9h2v1h-2zM8 10h4v1h-4zM9 11h3v1h-3zM9 12h2v1h-2z',
  timeline: 'M2 1h3v1h-3zM2 2h3v1h-3zM7 2h7v1h-7zM2 3h3v1h-3zM7 3h7v1h-7zM3 4h1v1h-1zM3 5h1v1h-1zM2 6h3v1h-3zM2 7h3v1h-3zM7 7h7v1h-7zM2 8h3v1h-3zM7 8h7v1h-7zM2 9h3v1h-3zM3 10h1v1h-1zM3 11h1v1h-1zM2 12h3v1h-3zM7 12h7v1h-7zM2 13h3v1h-3zM7 13h7v1h-7zM2 14h3v1h-3z',
  inbox: 'M3 2h10v1h-10zM2 3h12v1h-12zM2 4h2v1h-2zM12 4h2v1h-2zM2 5h2v1h-2zM12 5h2v1h-2zM2 6h2v1h-2zM12 6h2v1h-2zM2 7h2v1h-2zM12 7h2v1h-2zM2 8h5v1h-5zM9 8h5v1h-5zM2 9h12v1h-12zM2 10h2v1h-2zM5 10h3v1h-3zM12 10h2v1h-2zM2 11h2v1h-2zM6 11h1v1h-1zM12 11h2v1h-2zM2 12h12v1h-12zM2 13h12v1h-12z',
  people: 'M3 2h3v1h-3zM2 3h5v1h-5zM10 3h3v1h-3zM2 4h5v1h-5zM9 4h5v1h-5zM2 5h5v1h-5zM9 5h5v1h-5zM3 6h3v1h-3zM9 6h5v1h-5zM10 7h3v1h-3zM1 9h6v1h-6zM1 10h7v1h-7zM9 10h6v1h-6zM1 11h7v1h-7zM9 11h6v1h-6zM1 12h7v1h-7zM9 12h6v1h-6zM1 13h7v1h-7zM9 13h6v1h-6z',
  learning: 'M1 3h5v1h-5zM10 3h5v1h-5zM1 4h6v1h-6zM9 4h6v1h-6zM1 5h2v1h-2zM4 5h7v1h-7zM13 5h2v1h-2zM1 6h2v1h-2zM5 6h6v1h-6zM13 6h2v1h-2zM1 7h2v1h-2zM5 7h6v1h-6zM13 7h2v1h-2zM1 8h2v1h-2zM5 8h6v1h-6zM13 8h2v1h-2zM1 9h2v1h-2zM5 9h6v1h-6zM13 9h2v1h-2zM1 10h2v1h-2zM5 10h6v1h-6zM13 10h2v1h-2zM1 11h14v1h-14zM1 12h14v1h-14zM6 13h4v1h-4zM7 14h2v1h-2z',
  memory: 'M3 2h10v1h-10zM2 3h12v1h-12zM2 4h2v1h-2zM12 4h2v1h-2zM2 5h2v1h-2zM5 5h6v1h-6zM12 5h2v1h-2zM2 6h2v1h-2zM5 6h6v1h-6zM12 6h2v1h-2zM2 7h2v1h-2zM12 7h2v1h-2zM2 8h2v1h-2zM5 8h6v1h-6zM12 8h2v1h-2zM2 9h2v1h-2zM5 9h6v1h-6zM12 9h2v1h-2zM2 10h2v1h-2zM12 10h2v1h-2zM2 11h2v1h-2zM12 11h2v1h-2zM2 12h12v1h-12zM3 13h10v1h-10z',
  prompt: 'M3 1h8v1h-8zM2 2h11v1h-11zM2 3h2v1h-2zM10 3h4v1h-4zM2 4h2v1h-2zM10 4h4v1h-4zM2 5h2v1h-2zM6 5h4v1h-4zM12 5h2v1h-2zM2 6h2v1h-2zM12 6h2v1h-2zM2 7h2v1h-2zM6 7h4v1h-4zM12 7h2v1h-2zM2 8h2v1h-2zM12 8h2v1h-2zM2 9h2v1h-2zM6 9h4v1h-4zM12 9h2v1h-2zM2 10h2v1h-2zM12 10h2v1h-2zM2 11h2v1h-2zM12 11h2v1h-2zM2 12h2v1h-2zM12 12h2v1h-2zM2 13h12v1h-12zM2 14h12v1h-12z',
  persona: 'M6 1h4v1h-4zM4 2h8v1h-8zM3 3h4v1h-4zM9 3h4v1h-4zM3 4h3v1h-3zM10 4h3v1h-3zM3 5h3v1h-3zM10 5h3v1h-3zM3 6h3v1h-3zM10 6h3v1h-3zM3 7h4v1h-4zM9 7h4v1h-4zM4 8h8v1h-8zM6 9h4v1h-4zM4 10h8v1h-8zM2 11h12v1h-12zM2 12h12v1h-12zM2 13h12v1h-12zM2 14h12v1h-12z',
  model: 'M6 2h4v1h-4zM4 3h8v1h-8zM4 4h8v1h-8zM2 5h5v1h-5zM9 5h5v1h-5zM2 6h3v1h-3zM11 6h3v1h-3zM2 7h3v1h-3zM11 7h3v1h-3zM2 8h3v1h-3zM11 8h3v1h-3zM2 9h5v1h-5zM9 9h5v1h-5zM2 10h12v1h-12zM4 11h8v1h-8zM4 12h8v1h-8zM6 13h4v1h-4z',
  organ: 'M1 2h4v1h-4zM11 2h4v1h-4zM1 3h5v1h-5zM10 3h5v1h-5zM1 4h2v1h-2zM4 4h2v1h-2zM10 4h2v1h-2zM13 4h2v1h-2zM1 5h5v1h-5zM10 5h5v1h-5zM1 6h5v1h-5zM10 6h5v1h-5zM5 7h6v1h-6zM7 8h2v1h-2zM7 9h2v1h-2zM6 10h4v1h-4zM6 11h4v1h-4zM6 12h4v1h-4zM6 13h4v1h-4z',
  sliders: 'M6 2h2v1h-2zM2 3h4v1h-4zM7 3h1v1h-1zM9 3h5v1h-5zM2 4h4v1h-4zM7 4h1v1h-1zM9 4h5v1h-5zM6 5h2v1h-2zM6 7h2v1h-2zM2 8h4v1h-4zM7 8h1v1h-1zM9 8h5v1h-5zM2 9h4v1h-4zM7 9h1v1h-1zM9 9h5v1h-5zM6 10h2v1h-2z',
  key: 'M9 2h5v1h-5zM9 3h5v1h-5zM4 4h5v1h-5zM13 4h2v1h-2zM2 5h7v1h-7zM13 5h2v1h-2zM2 6h13v1h-13zM2 7h12v1h-12zM2 8h7v1h-7zM2 9h7v1h-7zM3 10h5v1h-5zM3 11h5v1h-5zM2 12h4v1h-4zM2 13h4v1h-4z',
  theme: 'M5 1h6v1h-6zM5 2h8v1h-8zM3 3h4v1h-4zM9 3h4v1h-4zM3 4h4v1h-4zM9 4h5v1h-5zM2 5h3v1h-3zM9 5h5v1h-5zM2 6h2v1h-2zM9 6h5v1h-5zM2 7h2v1h-2zM9 7h5v1h-5zM2 8h2v1h-2zM9 8h5v1h-5zM2 9h2v1h-2zM9 9h5v1h-5zM2 10h3v1h-3zM9 10h5v1h-5zM3 11h4v1h-4zM9 11h4v1h-4zM3 12h10v1h-10zM5 13h6v1h-6z',
  logout: 'M2 2h6v1h-6zM2 3h6v1h-6zM2 4h2v1h-2zM10 4h2v1h-2zM2 5h2v1h-2zM10 5h2v1h-2zM2 6h2v1h-2zM5 6h9v1h-9zM2 7h2v1h-2zM5 7h9v1h-9zM2 8h2v1h-2zM10 8h2v1h-2zM2 9h2v1h-2zM10 9h2v1h-2zM2 10h2v1h-2zM2 11h2v1h-2zM2 12h6v1h-6zM2 13h6v1h-6z',
  more: 'M2 6h3v1h-3zM7 6h3v1h-3zM12 6h3v1h-3zM2 7h3v1h-3zM7 7h3v1h-3zM12 7h3v1h-3zM2 8h3v1h-3zM7 8h3v1h-3zM12 8h3v1h-3z',
  plugin: 'M5 1h2v1h-2zM9 1h2v1h-2zM5 2h2v1h-2zM9 2h2v1h-2zM3 3h10v1h-10zM3 4h10v1h-10zM3 5h2v1h-2zM6 5h4v1h-4zM11 5h2v1h-2zM3 6h10v1h-10zM5 7h6v1h-6zM5 8h6v1h-6zM3 9h10v1h-10zM3 10h10v1h-10zM3 11h4v1h-4zM9 11h4v1h-4zM3 12h4v1h-4zM9 12h4v1h-4z',
  password: 'M5 1h6v1h-6zM3 2h10v1h-10zM3 3h3v1h-3zM10 3h3v1h-3zM2 4h4v1h-4zM10 4h4v1h-4zM2 5h12v1h-12zM2 6h12v1h-12zM2 7h12v1h-12zM2 8h3v1h-3zM7 8h2v1h-2zM11 8h3v1h-3zM2 9h3v1h-3zM7 9h2v1h-2zM11 9h3v1h-3zM2 10h3v1h-3zM11 10h3v1h-3zM2 11h3v1h-3zM7 11h2v1h-2zM11 11h3v1h-3zM2 12h12v1h-12zM2 13h12v1h-12z',
  arrowRight: 'M9 3h2v1h-2zM9 4h2v1h-2zM10 5h3v1h-3zM10 6h3v1h-3zM2 7h13v1h-13zM2 8h13v1h-13zM10 9h3v1h-3zM10 10h3v1h-3zM9 11h2v1h-2zM9 12h2v1h-2z',
} as const

const actionPaths = {
  settings: 'M6 1h4v2h2V2h2v4h1v4h-2v2h1v2h-4v1H6v-2H4v1H2v-4H1V6h2V4H2V2h4zm0 4v1H5v4h1v1h4v-1h1V6h-1V5zm1 2h2v2H7z',
  search: 'M4 2h5v1h-5zM2 3h9v1h-9zM2 4h2v1h-2zM9 4h2v1h-2zM1 5h2v1h-2zM10 5h1v1h-1zM1 6h2v1h-2zM10 6h1v1h-1zM1 7h2v1h-2zM10 7h1v1h-1zM1 8h2v1h-2zM2 9h2v1h-2zM9 9h1v1h-1zM2 10h9v1h-9zM4 11h5v1h-5zM10 11h2v1h-2zM10 12h3v1h-3zM11 13h3v1h-3zM12 14h2v1h-2z',
  upload: 'M7 1h2v1h-2zM6 2h4v1h-4zM5 3h6v1h-6zM4 4h8v1h-8zM4 5h2v1h-2zM7 5h2v1h-2zM10 5h2v1h-2zM7 6h2v1h-2zM7 7h2v1h-2zM7 8h2v1h-2zM2 9h2v1h-2zM7 9h2v1h-2zM12 9h2v1h-2zM2 10h2v1h-2zM7 10h2v1h-2zM12 10h2v1h-2zM2 11h2v1h-2zM12 11h2v1h-2zM2 12h2v1h-2zM12 12h2v1h-2zM2 13h12v1h-12zM2 14h12v1h-12z',
  download: 'M7 2h2v1h-2zM7 3h2v1h-2zM7 4h2v1h-2zM7 5h2v1h-2zM7 6h2v1h-2zM4 7h2v1h-2zM7 7h2v1h-2zM10 7h2v1h-2zM4 8h8v1h-8zM5 9h6v1h-6zM6 10h4v1h-4zM2 11h2v1h-2zM7 11h2v1h-2zM12 11h2v1h-2zM2 12h2v1h-2zM12 12h2v1h-2zM2 13h12v1h-12zM2 14h12v1h-12z',
  check: 'M12 5h2v1h-2zM11 6h3v1h-3zM10 7h3v1h-3zM3 8h2v1h-2zM9 8h3v1h-3zM4 9h2v1h-2zM8 9h3v1h-3zM5 10h5v1h-5zM7 11h2v1h-2z',
  warning: 'M7 1h2v1h-2zM7 2h2v1h-2zM6 3h4v1h-4zM6 4h4v1h-4zM5 5h2v1h-2zM9 5h2v1h-2zM5 6h2v1h-2zM9 6h2v1h-2zM4 7h3v1h-3zM9 7h3v1h-3zM4 8h3v1h-3zM9 8h3v1h-3zM3 9h10v1h-10zM3 10h10v1h-10zM2 11h5v1h-5zM9 11h5v1h-5zM2 12h5v1h-5zM9 12h5v1h-5zM2 13h12v1h-12z',
  error: 'M5 1h6v1h-6zM3 2h10v1h-10zM2 3h12v1h-12zM2 4h4v1h-4zM7 4h2v1h-2zM10 4h4v1h-4zM1 5h5v1h-5zM10 5h5v1h-5zM1 6h6v1h-6zM9 6h6v1h-6zM1 7h6v1h-6zM9 7h6v1h-6zM1 8h6v1h-6zM9 8h6v1h-6zM1 9h14v1h-14zM2 10h4v1h-4zM10 10h5v1h-5zM2 11h4v1h-4zM10 11h4v1h-4zM3 12h11v1h-11zM5 13h7v1h-7z',
  info: 'M5 1h6v1h-6zM3 2h10v1h-10zM2 3h12v1h-12zM2 4h5v1h-5zM9 4h5v1h-5zM1 5h6v1h-6zM9 5h6v1h-6zM1 6h14v1h-14zM1 7h14v1h-14zM1 8h6v1h-6zM9 8h6v1h-6zM1 9h6v1h-6zM9 9h6v1h-6zM2 10h5v1h-5zM9 10h6v1h-6zM2 11h5v1h-5zM9 11h5v1h-5zM3 12h11v1h-11zM5 13h7v1h-7z',
  chevronDown: 'M2 5h2v1h-2zM2 6h3v1h-3zM12 6h2v1h-2zM2 7h4v1h-4zM11 7h3v1h-3zM3 8h4v1h-4zM10 8h3v1h-3zM5 9h7v1h-7zM6 10h5v1h-5zM7 11h3v1h-3z',
  chevronRight: 'M4 2h2v1h-2zM4 3h3v1h-3zM4 4h4v1h-4zM4 5h5v1h-5zM5 6h5v1h-5zM6 7h5v1h-5zM7 8h4v1h-4zM7 9h3v1h-3zM6 10h3v1h-3zM5 11h3v1h-3zM4 12h3v1h-3zM4 13h2v1h-2z',
  trash: 'M5 2h6v1h-6zM1 3h14v1h-14zM1 4h14v1h-14zM3 6h2v1h-2zM6 6h1v1h-1zM9 6h1v1h-1zM11 6h2v1h-2zM3 7h2v1h-2zM6 7h1v1h-1zM9 7h1v1h-1zM11 7h2v1h-2zM3 8h2v1h-2zM6 8h1v1h-1zM9 8h1v1h-1zM11 8h2v1h-2zM3 9h2v1h-2zM6 9h1v1h-1zM9 9h1v1h-1zM11 9h2v1h-2zM3 10h2v1h-2zM6 10h1v1h-1zM9 10h1v1h-1zM11 10h2v1h-2zM3 11h2v1h-2zM11 11h2v1h-2zM3 12h10v1h-10zM4 13h9v1h-9z',
  copy: 'M5 1h10v1h-10zM5 2h10v1h-10zM13 3h2v1h-2zM13 4h2v1h-2zM1 5h10v1h-10zM13 5h2v1h-2zM1 6h10v1h-10zM13 6h2v1h-2zM1 7h2v1h-2zM9 7h2v1h-2zM13 7h2v1h-2zM1 8h2v1h-2zM9 8h2v1h-2zM13 8h2v1h-2zM1 9h2v1h-2zM9 9h2v1h-2zM13 9h2v1h-2zM1 10h2v1h-2zM9 10h2v1h-2zM13 10h2v1h-2zM1 11h2v1h-2zM9 11h2v1h-2zM1 12h2v1h-2zM9 12h2v1h-2zM1 13h10v1h-10zM1 14h10v1h-10z',
  eye: 'M5 3h6v1h-6zM4 4h9v1h-9zM2 5h7v1h-7zM10 5h4v1h-4zM1 6h4v1h-4zM7 6h2v1h-2zM11 6h4v1h-4zM1 7h3v1h-3zM7 7h2v1h-2zM11 7h4v1h-4zM1 8h3v1h-3zM7 8h2v1h-2zM11 8h4v1h-4zM1 9h4v1h-4zM10 9h5v1h-5zM2 10h12v1h-12zM3 11h9v1h-9zM5 12h5v1h-5z',
  edit: 'M12 1h2v1h-2zM12 2h3v1h-3zM11 3h4v1h-4zM10 4h4v1h-4zM9 5h1v1h-1zM11 5h2v1h-2zM8 6h4v1h-4zM7 7h4v1h-4zM6 8h4v1h-4zM4 9h5v1h-5zM3 10h5v1h-5zM2 11h2v1h-2zM6 11h1v1h-1zM2 12h2v1h-2zM2 13h3v1h-3z',
  filter: 'M1 2h14v1h-14zM1 3h14v1h-14zM3 4h11v1h-11zM4 5h9v1h-9zM5 6h7v1h-7zM6 7h5v1h-5zM7 8h3v1h-3zM7 9h3v1h-3zM7 10h3v1h-3zM7 11h3v1h-3zM7 12h3v1h-3z',
  sparkle: 'M7 1h2v1h-2zM7 2h2v1h-2zM7 3h2v1h-2zM6 4h4v1h-4zM6 5h4v1h-4zM4 6h8v1h-8zM1 7h14v1h-14zM1 8h14v1h-14zM4 9h8v1h-8zM6 10h4v1h-4zM6 11h4v1h-4zM7 12h2v1h-2zM7 13h2v1h-2zM7 14h2v1h-2z',
} as const

export type ShellIconName = keyof typeof shellPaths
export const ICON_PATHS = { ...shellPaths, ...actionPaths }
export type IconName = keyof typeof ICON_PATHS
export const ICON_NAMES = Object.keys(ICON_PATHS) as IconName[]

export interface IconOverride {
  src: string
  mode?: 'mask' | 'image'
}

type IconOverrides = Partial<Record<IconName, IconOverride>>
const listeners = new Set<() => void>()
let activeOverrides: IconOverrides = {}

/** 用一整份图标映射替换当前材质包的覆写。 */
export function setIconOverrides(overrides: IconOverrides): void {
  activeOverrides = {}
  for (const name of ICON_NAMES) {
    const override = overrides[name]
    if (override) activeOverrides[name] = { ...override }
  }
  for (const listener of listeners) listener()
}

export function getIconOverride(name: IconName): IconOverride | undefined {
  return activeOverrides[name]
}

export function subscribeIcons(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}
