# Registration and catalogue form feedback

## Preconditions

- Use the confirmed development database, never production.
- Sign in as a family admin for Shop editing and Shop creation. Keep the
  existing Category permissions unchanged.
- Have an existing shop and category, plus a second name to duplicate.
- Use a narrow phone viewport and repeat the modal checks at desktop width.
- Actual translations are deferred. New text uses English catalog entries
  and the existing fallback; German and Spanish may show English.

## Registration

### Verification email and link

1. With a development-only console/file email backend, request both family
   and individual registration. Inspect each message: the plain-text part
   contains the full URL; the HTML part links "Verify your email" to that
   same URL. New links use `/register/verify/` and a 32-character token.
   Both versions greet the entered name. Solo copy refers to signing up
   for an account; family copy names the family and refers to a family
   account. The inbox page shows the submitted name and email and suggests
   checking spam/junk. Neither value appears in the redirect URL.
2. Open a link without submitting, then open it again: the completion form
   remains available. Complete registration successfully, then reopen the
   link: it is rejected. Automated tests also check the 30-minute lifetime,
   expired links and completion using an older 64-character token.
   Use an email not already associated with a development account when
   checking the password-setting form. If the address belongs to an
   existing account, a new submission stays on the form, politely explains
   the address is registered, and offers Log in and Reset password. No
   verification email is sent. Previously issued links for existing
   accounts still require login before confirming a new family/account.
3. After successful solo and family setup, confirm the new family's own
   Shopping List opens, with no shops or starter products created.
4. Open Products, then "Use a seed list". All three product starters should
   be available, with the appropriate solo/family default. Import Milk:
   it appears in Products, not the Shopping List, and no shops are created.
   Product datasets live in `shopping_list/seed_data/products/`; the Cork
   and Berlin shop JSON files remain separately in `shopping_list/seed_data/`.
   Missing or invalid product datasets may stop this explicit picker, but
   must not stop registration.
5. Password-reset/account emails should greet an existing recipient by
   their stored name. Invitations do likewise for known recipients; new
   email-only invitees and accounts without a known name use "Hello".

### Email delivery failure

The automated `RegistrationEmailFailureTests` mock email delivery to fail:
they never contact STRATO. For an interactive check, start a separate local
development server with the same mock:

```python
# Run through manage.py shell with confirmed development settings.
from smtplib import SMTPException
from unittest.mock import patch
from django.core.management import call_command

with patch(
    "shopping_list.registration_views.send_registration_verification_email",
    side_effect=SMTPException("Simulated email delivery failure"),
):
    call_command("runserver", "127.0.0.1:8001", use_reloader=False)
```

1. Submit valid details on both family and solo registration.
2. One plain-language error appears in a dismissible notification modal.
   Names and email remain filled in. No SMTP diagnostic appears on the
   page; the server logs it.
3. Open the registration URL afresh from the address bar (a GET request):
   the queued message is not repeated. Do not refresh/resubmit the failed
   POST, which would legitimately trigger another send attempt and error.
4. Stop the mocked server. With a development-only console/locmem email
   backend, retry the same details: the normal check-email redirect works.
   Do not use real SMTP for this check.

## Shops and Categories

### Catalogue layout

At desktop and narrow phone widths, open Products, Categories and Shops.
Each page has its existing Add button directly below its title, with matching
button styling and spacing. Open and cancel each Add dialog to check its form.
Products keeps its grouping and filter controls alongside the title, wrapping
onto another line when necessary, as on Shopping List.
On both pages, the compact Group by and Filter controls stay together on one
line at phone widths; verify the active-filter state and its removal link too.
The controls wrap together below the title when necessary, never separately.
Two-level grouping uses "Category → shop" and "Shop → category"; the grouping
behaviour is unchanged. Overlong Filter labels truncate visually with an
ellipsis while retaining the complete accessible label.
At Galaxy-sized widths (360–412 CSS pixels), check the whole grouping dropdown,
Filter button and hamburger menu remain on-screen, including with long category
and product names. Check the hamburger opens and closes.
For the 360 × 800 emulator check, start without pinch zoom and hard-reload after
stylesheet changes. A zoomed visual viewport can be smaller than the dimensions
shown in the device toolbar, clipping otherwise correctly positioned controls.
When a filter is active, its removal link sits beneath Filter so the grouping
dropdown and Filter button can stay on the same line.
On Products, "Use a seed list" is fixed at the bottom, aligned like the Shopping
List action footer; follow it to the existing picker. Scroll a long Products
list to the end and check the whole last row is visible above the footer.
Also scroll to the very bottom: the ordinary page footer must be fully visible
above the fixed action bar. Repeat after rotating the viewport and after the
footer button's label wraps, to check that the reserved space follows its height.
Repeat with German and Spanish, including wrapped footer text at a narrow width.
The Shops starter picker remains deferred; no new shop-import action is added.

### Categories seed-list picker

1. As a family administrator or a member allowed to add catalogue entries, open
   Categories at desktop width and at 360 × 800 without emulator pinch zoom.
   Add a category stays below the title. Use a seed list stays at the viewport
   bottom; scroll a long list until its last category is fully above the button.
2. Open Use a seed list. Check that the dialog offers the same three readable
   collection titles as Products. Cancel the dialog without changing anything.
3. Open each collection. Its page lists each category once with a labelled,
   initially unchecked checkbox, and no products. Existing current categories in
   this family say Already added and cannot be selected.
4. Check two available categories and choose Cancel. No records are added.
   Reopen, select them and choose Add selected categories. Categories reopens
   with only those additions; no products are created. Repeating the submission
   creates no duplicates and leaves existing notes and other families unchanged.
5. Repeat in German and Spanish, including a wrapping footer label. A member
   without catalogue-add permission cannot open or submit the import page.

Repeat these checks for both entities:

1. Open Add. Shops still defaults to Supermarket; no errors appear initially.
2. Submit an existing name (also try different letter case), with distinctive
   notes. The same modal reopens, with the name, notes and shop type retained.
   One duplicate error appears beside the name. The existing list remains.
3. Submit an empty name or a name longer than 50 characters. If browser
   validation prevents submission, remove `required`/`maxlength` in developer
   tools for this check only. The actual field error appears, not duplicate
   wording, and the notes remain.
4. On Shop Add, submit an invalid shop-type value using developer tools.
   The type error appears beside the selector, with other values retained.
5. Correct the data and save. The modal is closed on the returned list and
   exactly one new entry appears.
6. Edit an existing entry. Repeat duplicate-name and empty/too-long-name
   failures. Errors and submitted values remain; the stored entry is unchanged.
7. Correct the edit and save. The list shows the saved change.
8. For notes, include `<and>` to check that retained text is not interpreted
   as markup. Confirm Cancel and modal dismissal remain usable.

Automated coverage additionally injects form-wide validation errors on add
and edit to verify that they appear before the fields.

## Add shop dismissal

1. Note the number of shops. Open Add shop, enter an unused name and notes,
   and change the type away from Supermarket. Click the footer Cancel.
2. Reopen Add shop. Name and notes are empty, Supermarket is selected and
   there are no errors. No shop was added.
3. Repeat with the top-right X instead of Cancel.
4. Submit a duplicate name with notes and a changed type. The modal reopens
   with those entries and the duplicate error intact.
5. Click Cancel and reopen: the clean defaults return and the error is gone.
   The number of shops is unchanged.
6. Repeat the duplicate-error dismissal using X.
7. After reopening a clean dialog, submit a unique name. It saves normally.
   Also check that an invalid submission can still be corrected and saved
   without first dismissing the modal.

Repeat at phone and desktop widths. Dismissal resets from a separate unbound
form, rather than resetting to the values Django received in an invalid POST.

## Add category dismissal

Repeat the Add shop dismissal checks on Add category, using a category name
and notes. Both fields should be empty after Cancel or X, including after a
duplicate-name error; no category is created by dismissal. Correcting an
invalid submission without dismissal and submitting a fresh form after
dismissal must both save normally.

Shop and Category use the same dismissal controller, with separate unbound
forms defining their own defaults and validation. Repeat Add shop's checks
when changing this controller; its Supermarket default must remain intact.
