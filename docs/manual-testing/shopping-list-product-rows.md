# Shopping-list product rows

## Preconditions

- Use a development family with two members and an open list containing
  three required units of Milk. Open the list as each member separately.

## Checks

1. Both pages show `Milk x 3`, a very pale green basket-and-down-arrow
   button and a plus/minus adjustment button on the right. A product with one required unit has
   no suffix. Hover and keyboard-focus both controls: the basket tooltip
   says "3 items outstanding; add 1 to basket." and the adjustment tooltip
   says "Adjust quantity on list". Check that both tabs update live.
2. The first member puts one unit in their basket. Both pages update without
   reloading: the button is darker pastel green, with the active plus/minus icon. The
   right-hand button opens a modal titled
   Milk. Its table shows Total on list 3, Outstanding 2, In a basket 1 and
   Bought 0; shopper names and secondary controls appear below it. A basket
   containing an item appears to the right of those controls.
3. With one unit outstanding, the basket tooltip says "1 item outstanding;
   add 1 to basket." The first member puts the remaining unit in their basket.
   Both tabs now show a disabled basket button with the tooltip "All items
   collected" and "All bought or in a basket. Add another to list?" on the
   adjustment button. The disabled button shows a labelled full basket; the
   adjustment button remains enabled with a greyed-out minus. In
   the modal, the basket indicator looks full; it also looks full if bought
   and basketed units together cover the required quantity. Its tooltip reports
   the number of units and whether they are in one basket or several; check
   one unit, three units in one basket and three across two baskets. Check the
   table says "In a basket" for one basket and "In baskets" for none or several,
   on both Shopping List and Products, including live changes with dialogs open.
4. The second member opens the adjustment dialog and adds one to the list.
   Both tabs show `Milk x 4`, Outstanding 1 and an enabled basket button.
   Put the new unit in their basket, then return it using Details: the list
   still requires four, and the basket button is enabled again.
5. Choose Buy all items in my basket. Check the tooltip, then cancel the
   confirmation: all basket contents remain unchanged. Open it again and
   confirm; only the current member's basket is bought. Repeat for the
   other member. The row stays visible with a full-green button and a
   labelled tick on the disabled basket button. Its tooltip changes to "All
   done" without the button becoming enabled. Both tabs show "Purchase
   complete. Add another to list?" on the adjustment button. Add another
   unit through the dialog and check that the basket button is enabled.
6. With one required unit outstanding, press the button concurrently as
   both members. One succeeds; the other is told that the list changed
   and their row refreshes with the basket button disabled.
7. Leave the modal open for more than six seconds. Use a secondary control,
   then change Milk from the other member's page: the modal stays open and
   shows each updated breakdown and shopper. Test the final-unit confirmation
   and a basket purchase notification while it is open.
8. Close the modal using its Close button, then reopen it and press Escape.
   In both cases focus returns to the adjustment button at the same place
   in the list. On phone and desktop, hover the full-basket icon: its entire
   tooltip is readable, including after scrolling the dialog. The X has no
   tooltip. Close the dialog and check that the tooltip disappears. The underlying row
   does not change height while it is open.
9. Check keyboard operation, narrow screens, all grouping modes, filters,
   modal controls, and English, German and Spanish. On a phone the four
   quantities form label/count rows; on a wide screen they sit side by side.
   The adjustment button is to the right of the basket action. Check that the action
   icon differs from the filled-basket status icon. At phone width, check that
   both signs are legible and tapping either side opens the same dialog.
   Confirm that cancelled products have no basket
   action and that the bought visibility toggle works.
10. As a family administrator, at phone and desktop widths in each language,
    check Group by and Filter
    are subdued and Add items is green. With a long list, check the fixed
    bottom bar stays aligned with the list: Buy all items is above the amber
    Close & clear list button. Scroll the last row fully above the bar,
    including when button labels wrap. Check the header, side margins and
    phone safe area. With an empty basket, Buy is disabled but Close remains
    available. With a non-empty basket, open and cancel both confirmations;
    each dialog appears above the bar. Check that the close dialog explains
    unpurchased items can optionally be carried over.
11. As an ordinary member, Close & clear list and its confirmation form are
    absent, but Buy all items in my basket remains available. Check that the
    quantity dialog still increases and reduces an outstanding quantity,
    including an item added by another member. A direct close-list submission
    is refused and leaves the list unchanged.

## Product and main-page controls

Use a test product with two bought units, two ordinary units and one
historical extra in baskets, and one cancelled unit. Shopping List details
and the Products quantity dialog both show Total on list 5, Outstanding 0, In baskets 3 and
Bought 2; no cancelled count or attribution is shown in details. Confirm
the figures in EN/DE/ES, after reload, and in two open tabs. Buy a basket:
the total stays 5 while the basket and bought counts update. Close and
clear the list and check that both tabs show only the replacement list.

1. Select an absent product on Products: one unit is added immediately.
   Its name becomes bold and its tooltip offers to view or adjust the quantity.
   Select it again to open the duplicate dialog; its table and +/- controls
   match Shopping List details. Only Products offers variant creation; only
   Shopping List offers basket actions.
   With two required units of a product, select it on Products to open
   the duplicate dialog. Leave that page open in one tab. In another tab,
   add one required unit using Shopping List details. The open Products
   dialog updates to three. Products rows show no inline counts or minus
   button; the information icon remains available to the left of the name.
2. Select a product already on the list from Products, then dismiss the
   duplicate dialog with Close. Open Shopping List and return to Products:
   the dialog does not reopen and the product's quantity is unchanged.
   Repeat using the X button and the Escape key.
3. As an administrator, open a product at phone and desktop widths. Check
   its name is the heading, all existing fields and notes are readable, and
   Save, Cancel and Delete work as before. As a non-administrator, check the
   product details remain readable and editing controls are absent.
4. On Shopping List, Products, Categories, Shops and Family members,
   including their dialogs and navigation, hover and keyboard-focus the
   buttons. Check each description is readable, icon-only controls have
   accessible names, and a single tap still activates enabled controls.
5. With at least two outstanding units, remove one using Shopping List
   details and one using the Products dialog's minus control. Both pages update live
   and each action reduces the total by exactly one. With one outstanding
   unit left, cancel and then confirm the removal dialog. When basketed or
   bought units remain, the minus control is disabled after the last
   outstanding unit is removed. Remove the final unit of another product
   and verify its name and tooltip return to the ordinary add state.
6. With all remaining units in baskets or bought, check removal is
   unavailable and the disabled control explains why. Return a basket
   unit to the list: removal becomes available again on both pages. Check
   EN/DE/ES labels and race a confirmed last-unit removal against another
   shopper's basket action; only one action may succeed.
7. Create a product with "No default shop", then clear the shop on an
   existing product that is not on the current list. Add each to Shopping
   List and group by shop: both appear under "No shop set". Check the blank
   option in EN/DE/ES.
