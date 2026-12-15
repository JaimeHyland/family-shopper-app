# Mobile navigation menu

## Preconditions

- Sign in as a family member with products on the Products page.
- Use a narrow viewport where the hamburger button is visible.

## Checks

1. On Products, open and close the hamburger menu. It responds on the first
   click, overlays the page without moving its content, and remains usable
   when the page contains many products.
2. Repeat on Shopping list and another family page. Follow a menu link and
   check that it opens the correct family page.
3. Open User account within the menu and verify its links remain usable.
4. On Switch family, Log out and Change password, check the signed-in menu
   remains available and the current item is bold. Cancel logout, then confirm
   logout separately and check the signed-out header.
5. Switch between two families and check the menu links use the chosen family.
   In a fresh session with no family selected, follow Products through the
   chooser and confirm the selected family's Products page opens.
6. On Change password, reject an incorrect current password, then change it
   successfully. Confirm the session remains signed in and the new password
   works on the next login. Repeat the required first-login change separately.
7. Check the header and account pages in English, German and Spanish.
8. At desktop width, check the normal navigation remains visible. On a
   short phone screen, check all menu items can be reached by scrolling.

## Sign-in confirmation

1. Sign in by email in EN, DE and ES. On the destination page, one modal
   confirms sign-in and names the current family and the user's name within
   that family, never the internal member identifier. With no family selected,
   the chooser confirmation lists each membership and its matching name.
   No sign-in success banner appears behind it. OK initially has focus.
2. Dismiss with OK, then repeat a fresh login and dismiss with Escape.
   Focus moves to the page heading (or main content if there is no heading).
3. Refresh: the modal does not reopen. Repeat with a user who has multiple
   families: the confirmation appears on the chooser without changing
   the destination.
4. Submit an incorrect password: the usual error remains and no success
   modal appears.
5. Trigger a page-level success, warning or error (for example a failed
   registration-email send). Feedback appears once inside the same modal,
   never as a banner. Field validation stays beside the fields. Check
   account pages as well as family pages.
