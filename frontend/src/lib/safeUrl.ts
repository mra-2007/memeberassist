/** Returns the URL only if it is a plain http(s) link without credentials. */
export function getSafeUrl(value: string | null): string | null {
  if (!value) return null

  try {
    const url = new URL(value)

    if ((url.protocol === 'https:' || url.protocol === 'http:') && !url.username && !url.password) {
      return url.href
    }

    return null
  } catch {
    return null
  }
}
