# Resetting signup-wizard testing accounts

This is a management-only testing utility, not a complete privacy-erasure feature.
It deletes only families with an explicitly recorded original creator.
Unattributed legacy families are preserved with a warning; their ownership is
never inferred from administrators, membership order or timestamps.

## Preconditions

- Use a disposable, isolated database with the creator-tracking migration applied.
  Do not perform these checks against development or production data.
- Create the testing account through solo/family registration. Both registration
  paths record the creator; Django admin also records its actor when adding a family.
- Give the account several created families, including one with another member,
  and membership in a family created by a different account. Add catalogue/list
  data and bought/basket/cancellation references in both kinds of family.

## Preview and cancellation

```powershell
python manage.py delete_account_and_created_families tester@example.com --dry-run
python manage.py delete_account_and_created_families tester@example.com
```

Check the database identity, uniquely matched account, every recorded-created
family, affected members and per-model deletion counts. Other members' accounts
must be marked as preserved. Enter anything other than the requested
`DELETE tester@example.com`; confirm that no records or references changed.

## Confirmed reset

Run again and enter the requested confirmation. All recorded-created families
and their dependent data disappear, including families the founder has left.
Other accounts survive. In joined/unattributed families, shared catalogue and
list records survive: basket ownership clears, bought/cancelled history remains,
and nullable account attributions clear. The input email can immediately be
used for another signup-wizard attempt.

Missing/ambiguous emails are refused. A preserved family that would lose its
only administrator blocks cleanup until another administrator is promoted.
Automated isolated tests inject a deletion failure and a changed deletion plan
to verify that all deletions and attribution updates roll back together.

Existing families are not automatically backfilled. Attribute them only using
independently verified ownership evidence, as a separately authorised task.
