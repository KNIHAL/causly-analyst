/**
 * Page navigation for the desktop app.
 *
 * Next's client-side navigation (next/link, router.push) does nothing in the packaged app: the
 * click is swallowed and the page only changes minutes later, if at all, while a plain page load
 * is instant (the pages are local files). So the app navigates with real links and full loads.
 */
export function navigate(href: string): void {
  window.location.assign(href);
}

/** Drop-in for next/navigation's useRouter, limited to what the app uses. */
export function useRouter(): { push: (href: string) => void } {
  return { push: navigate };
}
