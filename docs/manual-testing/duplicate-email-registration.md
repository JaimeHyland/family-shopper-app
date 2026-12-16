# Duplicate-email registration

Use an isolated test environment with two registered email addresses. Repeat
the following for both solo and family registration in English, German and
Spanish:

1. Enter a name, family name where applicable, and a registered email. Submit.
   The details remain, the duplicate message appears, and Log in is the primary
   action alongside Reset password and Use a different email address.
2. Activate Use a different email address with the keyboard. Only the email is
   cleared and receives focus; the form does not submit or navigate.
3. Type a different non-empty address. The message and duplicate actions
   disappear and the registration button returns. Enter the rejected address
   with different casing or surrounding spaces; the duplicate state returns.
4. Enter the second registered address and submit. The same duplicate state
   appears for that address and all other details remain. Enter an unregistered
   address and submit; the verification-email flow continues.
