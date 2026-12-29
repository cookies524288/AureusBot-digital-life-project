const shellPaths = {
  folder: 'M1 3h6v1h1v1h7v9H1zM3 6h10v1H3z',
  minimize: 'M2 8h12v2H2z',
  maximize: 'M2 2h12v12H2zM4 4v8h8V4z',
  restore: 'M5 2h9v9h-2V4H5zM2 5h9v9H2zM4 7v5h5V7z',
  close: 'M2 3h2v1h-2zM12 3h2v1h-2zM3 4h2v1h-2zM11 4h2v1h-2zM4 5h2v1h-2zM10 5h2v1h-2zM5 6h2v1h-2zM9 6h2v1h-2zM6 7h4v2h-4zM5 9h2v1h-2zM9 9h2v1h-2zM4 10h2v1h-2zM10 10h2v1h-2zM3 11h2v1h-2zM11 11h2v1h-2zM2 12h2v1h-2zM12 12h2v1h-2z',
  plus: 'M7 2h2v12h-2zM2 7h5v2h-5zM9 7h5v2h-5z',
  zap: 'M9 2h4v1h-4zM8 3h4v1h-4zM7 4h4v1h-4zM6 5h4v1h-4zM5 6h4v1h-4zM4 7h4v2h-4zM3 8h1v1h-1zM8 8h5v1h-5zM9 9h4v1h-4zM8 10h4v1h-4zM7 11h4v1h-4zM6 12h4v1h-4zM5 13h4v1h-4z',
  callDetail: 'M3 3h2v2h-2zM7 3h6v2h-6zM3 7h2v2h-2zM7 7h6v2h-6zM3 11h2v2h-2zM7 11h6v2h-6z',
  power: 'M7 1h2v8h-2zM3 3h2v1h-2zM11 3h2v1h-2zM2 4h3v1h-3zM11 4h3v1h-3zM2 5h2v1h-2zM12 5h2v1h-2zM1 6h3v4h-3zM12 6h3v4h-3zM2 10h2v1h-2zM12 10h2v1h-2zM2 11h3v1h-3zM11 11h3v1h-3zM3 12h10v1h-10zM4 13h8v1h-8zM6 14h4v1h-4z',
  refresh: 'M5 1h5v1h-5zM3 2h9v1h-9zM2 3h4v1h-4zM10 3h3v1h-3zM2 4h3v1h-3zM9 4h5v1h-5zM1 5h3v1h-3zM10 5h3v1h-3zM1 6h2v4h-2zM11 6h1v1h-1zM13 9h2v1h-2zM1 10h3v1h-3zM12 10h3v1h-3zM2 11h3v1h-3zM11 11h3v1h-3zM2 12h4v1h-4zM10 12h4v1h-4zM3 13h10v1h-10zM5 14h6v1h-6z',
  restart: 'M6 1h4v1h-4zM4 2h8v1h-8zM3 3h10v1h-10zM2 4h3v1h-3zM11 4h3v1h-3zM2 5h2v1h-2zM10 5h5v1h-5zM1 6h3v4h-3zM11 6h3v1h-3zM12 7h1v1h-1zM2 10h2v1h-2zM12 10h2v1h-2zM2 11h3v1h-3zM11 11h3v1h-3zM3 12h10v1h-10zM4 13h8v1h-8zM6 14h4v1h-4z',
  terminal: 'M2 2h12v1h-12zM1 3h14v2h-14zM1 5h2v1h-2zM5 5h10v1h-10zM1 6h3v1h-3zM6 6h9v1h-9zM1 7h4v1h-4zM7 7h8v1h-8zM1 8h3v1h-3zM6 8h9v1h-9zM1 9h2v1h-2zM5 9h3v1h-3zM13 9h2v2h-2zM1 10h7v1h-7zM1 11h14v2h-14zM2 13h12v1h-12z',
  home: 'M7 2h2v8h-2zM6 3h1v7h-1zM9 3h1v7h-1zM5 4h1v10h-1zM10 4h1v10h-1zM4 5h1v9h-1zM11 5h1v9h-1zM3 6h1v8h-1zM12 6h1v8h-1zM2 7h1v1h-1zM13 7h1v1h-1z',
  chat: 'M3 3h10v3h-10zM2 4h1v6h-1zM13 4h1v6h-1zM3 6h1v5h-1zM6 6h1v6h-1zM9 6h1v5h-1zM12 6h1v5h-1zM4 8h2v5h-2zM7 8h2v3h-2zM10 8h2v3h-2z',
  pulse: 'M6 4h2v3h-2zM5 5h1v4h-1zM8 6h1v5h-1zM4 7h1v3h-1zM7 7h1v1h-1zM12 7h3v2h-3zM1 8h3v2h-3zM11 8h1v4h-1zM9 9h1v4h-1zM12 9h1v1h-1zM10 10h1v3h-1z',
  timeline: 'M6 1h4v3h-4zM4 2h2v2h-2zM10 2h2v2h-2zM3 3h1v10h-1zM12 3h1v10h-1zM2 4h1v8h-1zM4 4h1v1h-1zM11 4h1v1h-1zM13 4h1v8h-1zM7 5h2v3h-2zM1 6h1v4h-1zM14 6h1v4h-1zM9 7h2v2h-2zM8 8h1v1h-1zM4 11h1v3h-1zM11 11h1v3h-1zM5 12h6v2h-6zM6 14h4v1h-4z',
  inbox: 'M2 2h2v12h-2zM12 2h2v12h-2zM4 6h8v2h-8zM4 12h8v2h-8z',
  people: 'M3 2h2v1h-2zM11 2h2v1h-2zM2 3h4v2h-4zM10 3h4v2h-4zM3 5h2v1h-2zM11 5h2v1h-2zM2 7h4v1h-4zM10 7h4v1h-4zM1 8h6v6h-6zM9 8h6v6h-6z',
  learning: 'M3 1h10v1h-10zM2 2h12v8h-12zM2 10h2v2h-2zM2 12h12v2h-12zM3 14h10v1h-10z',
  autoLearn: 'M1 1h5v1h-5zM10 1h5v1h-5zM0 2h2v10h-2zM4 2h3v1h-3zM9 2h3v1h-3zM14 2h2v10h-2zM6 3h4v1h-4zM6 5h2v1h-2zM6 6h4v1h-4zM6 7h6v1h-6zM6 8h4v1h-4zM6 9h2v1h-2zM7 11h2v2h-2zM0 12h6v1h-6zM10 12h6v1h-6zM1 13h14v1h-14zM6 14h4v1h-4z',
  memory: 'M5 2h6v3h-6zM3 3h2v2h-2zM11 3h2v2h-2zM2 4h1v1h-1zM13 4h1v1h-1zM2 6h12v3h-12zM2 10h12v2h-12zM3 12h10v1h-10zM5 13h6v1h-6z',
  prompt: 'M3 2h10v2h-10zM3 4h2v10h-2zM11 4h2v10h-2zM6 5h4v2h-4zM6 9h4v2h-4zM5 12h6v2h-6z',
  persona: 'M6 2h4v6h-4zM5 3h1v4h-1zM10 3h1v4h-1zM7 8h2v6h-2zM4 9h3v5h-3zM9 9h3v5h-3zM3 10h1v4h-1zM12 10h1v4h-1zM2 11h1v3h-1zM13 11h1v3h-1z',
  model: 'M7 2h2v8h-2zM3 4h4v3h-4zM9 4h4v3h-4zM2 5h1v8h-1zM13 5h1v8h-1zM3 7h1v7h-1zM6 7h1v3h-1zM9 7h1v3h-1zM12 7h1v7h-1zM4 9h2v5h-2zM10 9h2v5h-2zM6 12h4v2h-4z',
  organ: 'M6 1h4v4h-4zM7 5h2v5h-2zM3 8h4v2h-4zM9 8h4v2h-4zM3 10h2v5h-2zM11 10h2v5h-2zM2 11h1v4h-1zM5 11h1v4h-1zM10 11h1v4h-1zM13 11h1v4h-1z',
  sliders: 'M4 2h2v4h-2zM2 3h2v2h-2zM6 3h8v2h-8zM8 6h2v4h-2zM2 7h6v2h-6zM10 7h4v2h-4zM6 10h2v4h-2zM2 11h4v2h-4zM8 11h6v2h-6z',
  key: 'M2 5h4v2h-4zM1 6h1v4h-1zM6 6h1v4h-1zM2 7h1v2h-1zM5 7h1v2h-1zM7 7h8v2h-8zM2 9h4v2h-4zM10 9h2v2h-2zM13 9h2v2h-2z',
  theme: 'M6 1h4v3h-4zM4 2h2v12h-2zM10 2h2v2h-2zM3 3h1v10h-1zM12 3h1v10h-1zM2 4h1v8h-1zM6 4h2v11h-2zM11 4h1v1h-1zM13 4h1v8h-1zM1 6h1v4h-1zM14 6h1v4h-1zM11 11h1v3h-1zM8 12h3v2h-3zM8 14h2v1h-2z',
  logout: 'M2 2h7v1h-7zM1 3h8v3h-8zM10 4h2v1h-2zM10 5h3v1h-3zM1 6h5v4h-5zM10 6h4v1h-4zM7 7h8v2h-8zM10 9h4v1h-4zM1 10h8v3h-8zM10 10h3v1h-3zM10 11h2v1h-2zM2 13h7v1h-7z',
  more: 'M3 7h2v2h-2zM7 7h2v2h-2zM11 7h2v2h-2z',
  plugin: 'M6 2h4v12h-4zM3 4h3v10h-3zM10 4h3v3h-3zM10 9h3v5h-3z',
  password: 'M5 2h6v2h-6zM5 4h2v10h-2zM9 4h2v10h-2zM4 7h1v7h-1zM7 7h2v2h-2zM11 7h1v7h-1zM3 8h1v5h-1zM12 8h1v5h-1zM7 12h2v2h-2z',
  arrowRight: 'M9 3h2v10h-2zM11 4h1v8h-1zM12 5h1v6h-1zM13 6h1v4h-1zM2 7h7v2h-7zM14 7h1v2h-1z',
} as const

const actionPaths = {
  save: 'M2 1h3v7h-3zM11 1h1v7h-1zM8 2h2v3h-2zM12 2h1v13h-1zM13 3h1v12h-1zM5 6h6v2h-6zM2 8h2v7h-2zM4 13h8v2h-8z',
  undo: 'M5 2h1v10h-1zM4 3h1v8h-1zM3 4h1v6h-1zM2 5h1v4h-1zM6 5h6v3h-6zM1 6h1v2h-1zM12 6h1v4h-1zM13 7h1v6h-1zM14 9h1v5h-1z',
  reset: 'M5 1h6v2h-6zM1 2h4v2h-4zM11 2h2v2h-2zM5 3h1v1h-1zM10 3h1v1h-1zM13 3h1v10h-1zM1 4h3v3h-3zM12 4h1v2h-1zM4 5h3v2h-3zM14 5h1v6h-1zM7 7h2v2h-2zM12 10h1v4h-1zM2 11h2v2h-2zM4 12h2v2h-2zM10 12h2v2h-2zM3 13h1v1h-1zM6 13h4v2h-4zM5 14h1v1h-1zM10 14h1v1h-1z',
  chevronLeft: 'M10 2h1v2h-1zM9 3h1v2h-1zM8 4h1v2h-1zM7 5h1v2h-1zM6 6h1v4h-1zM5 7h1v2h-1zM7 9h1v2h-1zM8 10h1v2h-1zM9 11h1v2h-1zM10 12h1v2h-1z',
  chevronUp: 'M7 5h2v2h-2zM6 6h1v2h-1zM9 6h1v2h-1zM5 7h1v2h-1zM10 7h1v2h-1zM4 8h1v2h-1zM11 8h1v2h-1zM3 9h1v2h-1zM12 9h1v2h-1zM2 10h1v1h-1zM13 10h1v1h-1z',
  arrowUp: 'M7 1h2v13h-2zM6 2h1v4h-1zM9 2h1v4h-1zM5 3h1v3h-1zM10 3h1v3h-1zM4 4h1v2h-1zM11 4h1v2h-1zM3 5h1v1h-1zM12 5h1v1h-1z',
  arrowDown: 'M7 2h2v13h-2zM3 10h4v1h-4zM9 10h4v1h-4zM4 11h3v1h-3zM9 11h3v1h-3zM5 12h2v1h-2zM9 12h2v1h-2zM6 13h1v1h-1zM9 13h1v1h-1z',
  play: 'M4 2h2v12h-2zM6 3h2v10h-2zM8 4h2v8h-2zM10 5h2v6h-2zM12 6h1v4h-1zM13 7h1v2h-1z',
  pause: 'M3 2h4v12h-4zM9 2h4v12h-4z',
  stop: 'M3 3h10v10h-10z',
  selectAll: 'M1 1h11v2h-11zM1 3h2v9h-2zM10 3h2v1h-2zM5 5h10v2h-10zM5 7h2v8h-2zM13 7h2v8h-2zM8 8h4v4h-4zM3 10h1v2h-1zM7 13h6v2h-6z',
  deselect: 'M1 1h11v2h-11zM1 3h2v9h-2zM10 3h2v1h-2zM5 5h10v2h-10zM5 7h2v8h-2zM13 7h2v8h-2zM3 10h1v2h-1zM7 13h6v2h-6z',
  batch: 'M3 1h10v2h-10zM1 4h14v2h-14zM1 7h14v2h-14zM1 9h2v6h-2zM13 9h2v6h-2zM5 10h6v2h-6zM3 13h10v2h-10z',
  archive: 'M1 2h14v2h-14zM1 4h2v3h-2zM13 4h2v3h-2zM3 5h10v2h-10zM2 7h2v7h-2zM12 7h2v7h-2zM6 8h4v2h-4zM4 12h8v2h-8z',
  history: 'M5 1h6v2h-6zM1 2h4v2h-4zM11 2h2v2h-2zM5 3h1v1h-1zM10 3h1v1h-1zM13 3h1v10h-1zM1 4h3v3h-3zM12 4h1v2h-1zM4 5h2v2h-2zM7 5h2v4h-2zM14 5h1v6h-1zM9 8h2v2h-2zM12 10h1v4h-1zM2 11h2v2h-2zM4 12h2v2h-2zM10 12h2v2h-2zM3 13h1v1h-1zM6 13h4v2h-4zM5 14h1v1h-1zM10 14h1v1h-1z',
  merge: 'M7 1h2v10h-2zM6 2h1v3h-1zM9 2h1v3h-1zM5 3h1v2h-1zM10 3h1v2h-1zM4 4h1v1h-1zM11 4h1v1h-1zM6 8h1v4h-1zM9 8h1v4h-1zM5 9h1v4h-1zM10 9h1v4h-1zM4 10h1v5h-1zM11 10h1v5h-1zM3 11h1v4h-1zM12 11h1v4h-1zM2 12h1v3h-1zM13 12h1v3h-1z',
  star: 'M7 1h2v11h-2zM6 3h1v10h-1zM9 3h1v10h-1zM1 5h5v2h-5zM10 5h5v2h-5zM2 7h4v1h-4zM10 7h4v1h-4zM3 8h3v1h-3zM10 8h3v1h-3zM4 9h2v5h-2zM10 9h2v5h-2zM3 11h1v4h-1zM12 11h1v4h-1zM4 14h1v1h-1zM11 14h1v1h-1z',
  starOff: 'M1 1h1v2h-1zM7 1h2v3h-2zM2 2h1v2h-1zM3 3h1v2h-1zM9 3h1v3h-1zM4 4h1v2h-1zM8 4h1v1h-1zM1 5h1v2h-1zM5 5h1v2h-1zM10 5h5v2h-5zM2 6h1v2h-1zM6 6h1v2h-1zM3 7h1v2h-1zM7 7h1v2h-1zM11 7h3v1h-3zM4 8h1v7h-1zM8 8h1v2h-1zM12 8h1v1h-1zM5 9h1v5h-1zM9 9h1v2h-1zM6 10h1v3h-1zM10 10h1v2h-1zM3 11h1v4h-1zM7 11h1v1h-1zM11 11h1v2h-1zM12 12h1v2h-1zM13 13h2v2h-2z',
  lock: 'M5 1h6v2h-6zM4 2h1v13h-1zM11 2h1v13h-1zM5 3h1v12h-1zM10 3h1v12h-1zM2 6h2v9h-2zM6 6h4v3h-4zM12 6h2v9h-2zM6 9h1v6h-1zM9 9h1v6h-1zM7 12h2v3h-2z',
  unlock: 'M5 1h6v2h-6zM4 2h1v13h-1zM11 2h1v2h-1zM5 3h1v12h-1zM10 3h1v1h-1zM2 6h2v9h-2zM6 6h8v3h-8zM6 9h1v6h-1zM9 9h5v6h-5zM7 12h2v3h-2z',
  link: 'M1 5h5v2h-5zM10 5h5v2h-5zM1 7h2v4h-2zM5 7h6v2h-6zM13 7h2v4h-2zM3 9h3v2h-3zM10 9h3v2h-3z',
  unlink: 'M7 1h2v3h-2zM3 2h2v1h-2zM11 2h2v1h-2zM4 3h2v1h-2zM10 3h2v1h-2zM1 5h5v2h-5zM10 5h5v2h-5zM1 7h2v4h-2zM13 7h2v4h-2zM3 9h3v2h-3zM10 9h3v2h-3zM4 12h2v1h-2zM7 12h2v3h-2zM10 12h2v1h-2zM3 13h2v1h-2zM11 13h2v1h-2z',
  ban: 'M5 1h6v2h-6zM3 2h2v4h-2zM11 2h2v2h-2zM2 3h1v10h-1zM5 3h1v4h-1zM10 3h1v1h-1zM13 3h1v10h-1zM12 4h1v2h-1zM1 5h1v6h-1zM6 5h1v3h-1zM14 5h1v6h-1zM7 6h1v3h-1zM8 7h1v3h-1zM9 8h1v3h-1zM10 9h1v6h-1zM3 10h1v4h-1zM11 10h2v4h-2zM4 12h2v2h-2zM6 13h4v2h-4zM5 14h1v1h-1z',
  graph: 'M6 1h4v5h-4zM7 6h2v4h-2zM2 8h5v2h-5zM9 8h5v2h-5zM2 10h2v5h-2zM12 10h2v5h-2zM1 11h1v4h-1zM4 11h1v4h-1zM11 11h1v4h-1zM14 11h1v4h-1z',
  image: 'M1 2h14v2h-14zM1 4h2v10h-2zM13 4h2v10h-2zM4 5h2v2h-2zM9 7h2v7h-2zM8 8h1v6h-1zM11 8h1v6h-1zM4 9h2v5h-2zM7 9h1v5h-1zM12 9h1v5h-1zM3 10h1v4h-1zM6 10h1v4h-1z',
  zoomOut: 'M4 1h5v2h-5zM3 2h1v2h-1zM9 2h1v2h-1zM2 3h1v7h-1zM10 3h1v9h-1zM1 4h1v5h-1zM11 4h1v5h-1zM4 6h5v1h-5zM3 9h1v2h-1zM9 9h1v2h-1zM4 10h5v2h-5zM11 10h1v3h-1zM12 11h1v3h-1zM13 12h1v3h-1zM14 13h1v2h-1z',
  zoomIn: 'M4 1h5v2h-5zM3 2h1v2h-1zM9 2h1v2h-1zM2 3h1v7h-1zM10 3h1v9h-1zM1 4h1v5h-1zM6 4h1v5h-1zM11 4h1v5h-1zM4 6h2v1h-2zM7 6h2v1h-2zM3 9h1v2h-1zM9 9h1v2h-1zM4 10h5v2h-5zM11 10h1v3h-1zM12 11h1v3h-1zM13 12h1v3h-1zM14 13h1v2h-1z',
  compare: 'M7 1h2v1h-2zM1 3h6v2h-6zM9 3h6v2h-6zM1 5h2v8h-2zM5 5h2v8h-2zM9 5h2v8h-2zM13 5h2v8h-2zM11 8h2v5h-2zM3 11h2v2h-2zM7 14h2v1h-2z',
  swap: 'M11 1h1v8h-1zM12 2h1v6h-1zM13 3h1v4h-1zM2 4h9v2h-9zM14 4h1v2h-1zM4 7h1v8h-1zM3 8h1v6h-1zM2 9h1v4h-1zM1 10h1v2h-1zM5 10h9v2h-9z',
  code: 'M8 2h2v3h-2zM4 4h2v2h-2zM10 4h2v2h-2zM3 5h1v6h-1zM7 5h2v6h-2zM12 5h1v6h-1zM2 6h1v4h-1zM4 6h1v1h-1zM11 6h1v1h-1zM13 6h1v4h-1zM1 7h1v2h-1zM14 7h1v2h-1zM4 9h1v3h-1zM11 9h1v3h-1zM5 10h1v2h-1zM10 10h1v2h-1zM6 11h2v3h-2z',
  broom: 'M13 1h2v2h-2zM12 2h1v3h-1zM11 3h1v3h-1zM13 3h1v1h-1zM10 4h1v3h-1zM9 5h1v10h-1zM8 6h1v9h-1zM5 7h3v6h-3zM4 8h1v7h-1zM3 9h1v4h-1zM10 9h1v3h-1zM1 12h2v3h-2zM5 13h1v2h-1zM7 13h1v2h-1z',
  package: 'M3 2h10v1h-10zM2 3h2v4h-2zM7 3h2v7h-2zM12 3h2v4h-2zM1 5h1v10h-1zM4 5h3v2h-3zM9 5h3v2h-3zM14 5h1v10h-1zM2 7h1v8h-1zM13 7h1v8h-1zM3 13h10v2h-10z',
  globe: 'M5 1h6v2h-6zM3 2h2v2h-2zM11 2h2v2h-2zM2 3h1v10h-1zM5 3h2v2h-2zM9 3h2v2h-2zM13 3h1v10h-1zM3 4h1v2h-1zM12 4h1v2h-1zM1 5h1v6h-1zM5 5h1v10h-1zM10 5h1v10h-1zM14 5h1v6h-1zM3 7h2v2h-2zM6 7h4v2h-4zM11 7h2v2h-2zM3 10h1v4h-1zM12 10h1v4h-1zM6 11h1v4h-1zM9 11h1v4h-1zM4 12h1v2h-1zM11 12h1v2h-1zM7 13h2v2h-2z',
  update: 'M7 1h2v10h-2zM6 2h1v4h-1zM9 2h1v4h-1zM5 3h1v3h-1zM10 3h1v3h-1zM4 4h1v2h-1zM11 4h1v2h-1zM3 5h1v1h-1zM12 5h1v1h-1zM3 13h10v2h-10z',
  robot: 'M6 1h4v2h-4zM7 3h2v8h-2zM2 5h5v2h-5zM9 5h5v2h-5zM1 7h3v5h-3zM6 7h1v4h-1zM9 7h1v4h-1zM12 7h3v5h-3zM4 10h2v4h-2zM10 10h2v4h-2zM2 12h2v2h-2zM6 12h4v2h-4zM12 12h2v2h-2z',
  robotOff: 'M1 1h1v2h-1zM6 1h4v2h-4zM2 2h1v2h-1zM3 3h1v2h-1zM7 3h2v1h-2zM4 4h1v2h-1zM8 4h1v1h-1zM5 5h1v2h-1zM9 5h5v1h-5zM2 6h1v8h-1zM6 6h1v2h-1zM10 6h4v1h-4zM1 7h1v5h-1zM3 7h1v7h-1zM7 7h1v2h-1zM12 7h3v2h-3zM8 8h1v2h-1zM9 9h1v2h-1zM13 9h2v1h-2zM4 10h3v1h-3zM10 10h1v2h-1zM14 10h1v1h-1zM4 11h2v3h-2zM11 11h1v2h-1zM6 12h3v2h-3zM12 12h1v2h-1zM9 13h1v1h-1zM13 13h2v2h-2z',
  folderPlus: 'M1 2h6v4h-6zM7 4h8v2h-8zM1 6h2v8h-2zM13 6h2v1h-2zM10 7h2v8h-2zM7 10h3v2h-3zM12 10h3v2h-3zM3 12h4v2h-4z',
  list: 'M1 2h3v2h-3zM6 2h9v2h-9zM1 7h3v2h-3zM6 7h9v2h-9zM1 12h3v2h-3zM6 12h9v2h-9z',
  login: 'M7 2h8v2h-8zM10 4h5v10h-5zM9 5h1v6h-1zM1 7h8v2h-8zM7 12h3v2h-3z',
  rename: 'M3 2h8v2H5v3h6v2H9v1h1v1h1v1h1v1h1v1h-3v-1H9v-1H8v-1H7v-1H6V9H5v5H3zM11 3h2v5h-2z',
  send: 'M12 1h3v3h-1v3h-1v3h-1v3h-1v2H9v-2H8v-2H7v-1H5V9H3V8H1V6h3V5h3V4h2V3h3zm0 3h-1v1h-2v1H6v1H4v1h3v1h1V8h1V7h1V6h1V5h1zm-2 5H9v2h1v-1h1V8h-1z',
  settings: 'M7 1h2v4h-2zM3 3h4v2h-4zM9 3h4v2h-4zM3 5h2v8h-2zM11 5h2v8h-2zM1 7h2v2h-2zM13 7h2v2h-2zM5 11h6v2h-6zM7 13h2v2h-2z',
  search: 'M4 1h5v2h-5zM3 2h1v3h-1zM9 2h1v3h-1zM2 3h1v7h-1zM4 3h1v1h-1zM8 3h1v1h-1zM10 3h1v8h-1zM1 4h1v5h-1zM11 4h1v5h-1zM3 8h1v3h-1zM9 8h1v3h-1zM4 9h1v3h-1zM8 9h1v3h-1zM5 10h3v2h-3zM11 10h1v2h-1zM12 11h1v2h-1zM13 12h1v2h-1zM14 13h1v2h-1z',
  upload: 'M7 2h2v12h-2zM6 3h1v4h-1zM9 3h1v4h-1zM5 4h1v3h-1zM10 4h1v3h-1zM4 5h1v2h-1zM11 5h1v2h-1zM3 6h1v1h-1zM12 6h1v1h-1zM2 10h2v4h-2zM12 10h2v4h-2zM4 12h3v2h-3zM9 12h3v2h-3z',
  download: 'M7 2h2v12h-2zM3 7h4v1h-4zM9 7h4v1h-4zM4 8h3v1h-3zM9 8h3v1h-3zM5 9h2v1h-2zM9 9h2v1h-2zM2 10h2v4h-2zM6 10h1v1h-1zM9 10h1v1h-1zM12 10h2v4h-2zM4 12h3v2h-3zM9 12h3v2h-3z',
  check: 'M11 4h2v1h-2zM10 5h2v1h-2zM9 6h2v1h-2zM8 7h2v2h-2zM2 8h2v1h-2zM3 9h2v1h-2zM7 9h2v1h-2zM4 10h4v1h-4zM5 11h2v1h-2z',
  warning: 'M7 1h2v4h-2zM6 3h1v12h-1zM9 3h1v12h-1zM5 5h1v10h-1zM10 5h1v10h-1zM4 7h1v8h-1zM11 7h1v8h-1zM3 9h1v6h-1zM12 9h1v6h-1zM7 10h2v1h-2zM2 11h1v4h-1zM13 11h1v4h-1zM1 13h1v2h-1zM7 13h2v2h-2zM14 13h1v2h-1z',
  error: 'M6 1h4v4h-4zM4 2h2v2h-2zM10 2h2v2h-2zM3 3h1v10h-1zM12 3h1v10h-1zM2 4h1v8h-1zM13 4h1v8h-1zM4 5h1v6h-1zM7 5h2v1h-2zM11 5h1v6h-1zM1 6h1v4h-1zM5 6h1v4h-1zM10 6h1v4h-1zM14 6h1v4h-1zM6 7h1v2h-1zM9 7h1v2h-1zM7 10h2v5h-2zM6 11h1v4h-1zM9 11h1v4h-1zM4 12h2v2h-2zM10 12h2v2h-2z',
  info: 'M6 1h4v3h-4zM4 2h2v12h-2zM10 2h2v12h-2zM3 3h1v10h-1zM12 3h1v10h-1zM2 4h1v8h-1zM6 4h1v11h-1zM9 4h1v11h-1zM13 4h1v8h-1zM1 6h1v4h-1zM7 6h2v1h-2zM14 6h1v4h-1zM7 12h2v3h-2z',
  chevronDown: 'M2 5h2v1h-2zM12 5h2v1h-2zM3 6h2v1h-2zM11 6h2v1h-2zM4 7h2v1h-2zM10 7h2v1h-2zM5 8h2v1h-2zM9 8h2v1h-2zM6 9h4v1h-4zM7 10h2v1h-2z',
  chevronRight: 'M5 2h1v2h-1zM6 3h1v2h-1zM7 4h1v2h-1zM8 5h1v2h-1zM9 6h1v4h-1zM10 7h1v2h-1zM8 9h1v2h-1zM7 10h1v2h-1zM6 11h1v2h-1zM5 12h1v2h-1z',
  trash: 'M6 2h4v4h-4zM2 4h4v2h-4zM10 4h4v2h-4zM2 6h2v8h-2zM12 6h2v8h-2zM5 7h2v7h-2zM9 7h2v7h-2zM4 12h1v2h-1zM7 12h2v2h-2zM11 12h1v2h-1z',
  copy: 'M6 2h8v2h-8zM6 4h2v4h-2zM12 4h2v2h-2zM2 6h4v2h-4zM8 6h2v8h-2zM2 8h2v6h-2zM12 8h2v3h-2zM10 9h2v2h-2zM4 12h4v2h-4z',
  eye: 'M4 4h8v3h-8zM2 5h2v6h-2zM12 5h2v6h-2zM1 6h1v4h-1zM14 6h1v4h-1zM4 7h3v5h-3zM9 7h3v5h-3zM7 9h2v3h-2z',
  edit: 'M11 1h2v1h1v1h1v2h-1v1h-1v-1h-1v-1h-1v-1h-1v-1h1zM8 3h1v1h1v1h1v1h1v1h1v1h-1v1h-1v1h-1v1h-1v1h-1v1h-1v1h-3v1h-3v-2h1v-4h1v-1h1v-1h1v-1h1v-1h1v-1h1zM9 6h-1v1h-1v1h-1v1h-1v1h1v1h1v-1h1v-1h1v-1h1v-1h-1zM5 11h-1v2h2v-1h-1z',
  filter: 'M2 2h12v2h-12zM3 4h10v1h-10zM4 5h8v1h-8zM5 6h6v1h-6zM6 7h4v1h-4zM7 8h2v6h-2z',
  sparkle: 'M7 1h1v14h-1zM6 2h1v12h-1zM8 2h1v11h-1zM5 3h1v9h-1zM9 3h1v9h-1zM4 4h1v7h-1zM3 5h1v5h-1zM10 5h2v5h-2zM2 6h1v3h-1zM12 6h1v3h-1zM1 7h1v1h-1zM13 7h2v1h-2z',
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
