/** Pages anyone can open without signing in (the proxy sends everyone else to the login page). */
export const PUBLIC_PAGES = [
  "login",
  "setup",
  "health",
  "signup",
  "verify-email",
  "welcome",
  "pricing",
  "sectors",
  "go", // the "Open Nida" launcher: picks the PC copy or the online copy
  "unsubscribe", // the link in every marketing email: the customer has no account
];

export const isPublicPage = (page: string | undefined) => PUBLIC_PAGES.includes(page ?? "");
