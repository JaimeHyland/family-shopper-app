# Mobile session API

## Preconditions

- Use the development server and a disposable cookie jar, never production.
- Have an active email account and a no-email member's family slug, display
  name, and password. Include a member awaiting the first-login password change.
- Use an HTTP client that retains cookies and displays JSON, headers, and status.

## Actions and expected results

1. With no cookies, GET `/api/v1/auth/session/`. Expect `200`, both flags false,
   a `csrf_token`, a `csrftoken` cookie, and no new session cookie.
2. POST `/api/v1/auth/login/` with JSON `email` and `password`, retaining the
   CSRF cookie and sending `X-CSRFToken` from step 1. Expect `200`,
   `authenticated:true`, a session cookie, and a rotated CSRF cookie/token.
3. Copy **only** the session cookie into a fresh client. GET session status:
   expect signed-in status and a CSRF cookie/token. GET
   `/api/v1/families/<family_slug>/shopping-list/`: expect the family's items.
   Repeat status checks; the session cookie and server-side expiry must not renew.
4. POST `/api/v1/auth/logout/` with `{}` and the current CSRF cookie/header.
   Expect `200` and both flags false. Replay the saved old session cookie:
   status is signed out and shopping-list access returns JSON `403`.
5. Repeat login using JSON `family_slug`, `display_name`, and `password`
   (no `email`). Check case-insensitive display names. An unknown name, unknown
   family, another family's member, or wrong password must return the same
   generic JSON `400` without signing in.
6. For both POSTs, before and after signing in, omit the CSRF cookie, omit the
   header, and submit an incorrect token. Each must return JSON `403`, leaving
   authentication unchanged. The pre-login CSRF token must fail after login.
7. Sign in as the member awaiting a password change. Login and session status
   must report both flags true; shopping-list access must return JSON `403`
   with `code:"password_change_required"`, without redirecting. The browser
   shopping list must still require the existing password-change page.
   CSRF-protected logout must work without clearing the password-change flag.
