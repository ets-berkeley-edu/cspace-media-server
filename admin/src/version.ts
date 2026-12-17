/**
 * Whether Serena serves another admin app than the one this page is running (D334): usually a newer one, but mid-deploy
 * or after a rollback it may be older, so the page says only that the app has changed. The page loads its script once,
 * so a tab open since before a deploy keeps the old one, even through a sign-in, and may misread what the new API
 * answers.
 *
 * Every admin API answer names the script Serena's page loads now (X-Serena-App), so it takes no request of its own.
 * Its name has a hash of its contents: a deploy that doesn't change the app says nothing here.
 */
import {ref} from 'vue'

export const APP_HEADER = 'X-Serena-App'

/** Serena serves another version of the app than this page's. */
export const newVersion = ref(false)

/** The script this page runs; none on Vite's dev server, which replaces a changed module by itself. */
function running(): string | null {
  return document.querySelector('script[type="module"][src^="/admin/assets/"]')?.getAttribute('src') || null
}

/**
 * The latest answer decides, either way: while a deploy replaces the web tasks, old and new ones both answer. An
 * answer without the header (a load balancer's error page, say) says nothing.
 */
export function noteVersion(response: Response): void {
  const served = response.headers.get(APP_HEADER)
  const mine = running()
  if (served && mine) {
    newVersion.value = served !== mine
  }
}
