import createMiddleware from "next-intl/middleware";
import { NextResponse, type NextRequest } from "next/server";
import { isPublicPage } from "./config/public-pages";
import { routing } from "./i18n/routing";

const intl = createMiddleware(routing);
const SESSION_COOKIE = process.env.SESSION_COOKIE_NAME ?? "nida_session";

/**
 * 1) Adds the locale prefix (/ar, /en).
 * 2) Visitors without a session who open the site root (/ar, /en) see the public landing page;
 *    signed-in users get their dashboard at the same address.
 * 3) Sends visitors without a session cookie to the login page for every other private page.
 *    (The API still checks every request; this is only for a smooth UX.)
 */
export default function proxy(req: NextRequest) {
  const [, maybeLocale, page] = req.nextUrl.pathname.split("/");
  const isLocale = (routing.locales as readonly string[]).includes(maybeLocale);
  const signedIn = Boolean(req.cookies.get(SESSION_COOKIE));
  if (isLocale && !page && !signedIn) {
    const url = req.nextUrl.clone();
    url.pathname = `/${maybeLocale}/welcome`;
    return NextResponse.rewrite(url);
  }
  if (isLocale && !isPublicPage(page) && !signedIn) {
    const url = req.nextUrl.clone();
    url.pathname = `/${maybeLocale}/login`;
    url.search = "";
    return NextResponse.redirect(url);
  }
  return intl(req);
}

export const config = {
  // Everything except API proxy, Next internals and static files (robots.txt, sitemap.xml included).
  matcher: ["/((?!api|_next|_vercel|.*\\..*).*)"],
};
