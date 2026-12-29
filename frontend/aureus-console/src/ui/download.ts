/** Dispatch a browser download without mounting navigation in the page. */
export function downloadLink(filename: string, href: string) {
  const link = document.createElement('a')
  link.href = href
  link.download = filename
  link.click()
}

export function downloadBlob(filename: string, data: Blob) {
  const href = URL.createObjectURL(data)
  try {
    downloadLink(filename, href)
  } finally {
    // Let Chromium consume the download before releasing its object URL.
    window.setTimeout(() => URL.revokeObjectURL(href), 1000)
  }
}
