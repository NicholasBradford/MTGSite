/** Private Sites may answer an expired/blocked request with an HTML gate page. */
export class SiteResponseError extends Error {
  constructor(message: string, public readonly reopen = false) { super(message); }
}
export async function readSiteJson<T>(response: Response): Promise<T> {
  const text = await response.text();
  const contentType = response.headers.get('Content-Type') || '';
  const html = /^\s*</.test(text) || contentType.includes('text/html');
  const signIn = response.status === 401 || (html && /signin-with-chatgpt|log in to access|sign in required/i.test(text)) ||
    (response.redirected && /signin|login/i.test(response.url));
  if (signIn) throw new SiteResponseError('Your sign-in session needs to be refreshed. Reopen the private tracker, sign in, and try again. Your saved data is unchanged.', true);
  if (html) throw new SiteResponseError('The hosting service returned a page instead of deck data. Reopen the tracker and try again. Your saved data is unchanged.', true);
  if (!contentType.includes('json')) throw new SiteResponseError('The server returned an unreadable response. Please retry. Your saved data is unchanged.');
  let data: any;
  try { data = JSON.parse(text); } catch { throw new SiteResponseError('The server returned incomplete deck data. Please retry. Your saved data is unchanged.'); }
  if (!response.ok) throw new SiteResponseError(typeof data?.error === 'string' ? data.error : 'The request could not be completed. Please retry.');
  return data as T;
}
