# Starter-data wizard

Use an isolated development test family and apply the pending migration only
after confirming the database. Test in English, German and Spanish.

1. Complete solo and family signup via the email link. Each opens the starter
   welcome page; ordinary sign-in still opens the usual destination. Choose
   “Skip setup” and confirm that the new family's shopping list opens without
   imported categories, products or shops.
2. Reopen setup and start it. Select products, categories and destinations,
   then choose “Skip this step” and cancel. Confirm all selections remain.
   Confirm the skip next time, go back from Shops, and verify that the
   selections remain and nothing was imported. Use Next to return to Shops.
   Select branches, cancel the shop skip and verify the selections remain.
   Confirm the skip and verify that no starter data was imported. Reopen the
   Products and Shops seed pickers from their catalogue pages.
3. With a fresh family, choose each product collection; all products start
   unchecked. Adopt a category without products, then assign products to an
   adopted, existing and new category. Confirm only the choices are added.
4. Review the new products, edit a name and notes, return to review, then
   continue. Reimport the same seed: the edited product is preserved but its
   original generic name may be imported again.
5. Choose a shop collection and select a branch; verify category, chain and
   address, and check that only the selected branch is added. Reopen the picker
   from Shops and check that the imported branch is marked as already added.
6. On usual shops, apply an added shop to selected categories, then replace and
   clear it. From Categories, edit an individual usual shop. A newly added item
   uses its explicit shop, then product default, then category usual shop.
   Existing list items must not change when the category is updated.
7. Retire a usual shop: its category preference clears and old list items retain
   their historical shop. Cross-family and retired shops cannot be selected.
   A member with manual shop-add permission but no admin role cannot import shops.
