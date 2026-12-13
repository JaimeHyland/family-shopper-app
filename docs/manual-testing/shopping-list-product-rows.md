# Shopping-list product rows

## Preconditions

- Use a development family with two members and an open list containing
  three required units of Milk. Open the list as each member separately.

## Checks

1. Both pages show `Milk x 3`, a very pale green basket-and-down-arrow
   button and an empty status slot. A product with one required unit has
   no suffix. Hover and keyboard-focus the controls to check their tooltips.
2. The first member puts one unit in their basket. Both pages update without
   reloading: the button is darker pastel green, with no icon. The
   information icon announces "Show item details" and opens a modal titled
   Milk. Its table shows Total on list 3, Outstanding 2, In baskets 1 and
   Bought 0; shopper names and secondary controls appear below it. A basket
   containing an item appears to the right of those controls.
3. The first member puts the remaining units in their basket. The button
   becomes full green with a labelled basket icon. It remains enabled. In
   the modal, the basket indicator looks full; it also looks full if bought
   and basketed units together cover the required quantity.
4. The second member presses the button. The confirmation explains that
   all 3 required units are covered and that adding one will increase the
   requirement from 3 to 4, with "Increase to 4 and add" and "Cancel".
   Cancel and verify nothing changes. Repeat and confirm: exactly one unit
   appears in their basket and the row reads `Milk x 4`. Return that unit
   using Details: the row still reads `Milk x 4`, the button returns to the
   darker pastel green without an icon, and Details shows Outstanding 1.
5. Choose Buy all items in my basket. Check the tooltip, then cancel the
   confirmation: all basket contents remain unchanged. Open it again and
   confirm; only the current member's basket is bought. Repeat for the
   other member. The row stays visible with a full-green button and a
   labelled tick. Increase the quantity via confirmation: the row count
   rises by one and the basket icon returns. Buy that unit; the tick
   returns when no baskets contain Milk.
6. With one required unit outstanding, press the button concurrently as
   both members. One succeeds and the other must confirm before the
   requirement increases. Confirm and cancel on separate attempts.
7. Leave the modal open for more than six seconds. Use a secondary control,
   then change Milk from the other member's page: the modal stays open and
   shows each updated breakdown and shopper. Test the final-unit confirmation
   and a basket purchase notification while it is open.
8. Close the modal using its Close button, then reopen it and press Escape.
   In both cases focus returns to the information button at the same place
   in the list. The underlying row does not change height while it is open.
9. Check keyboard operation, narrow screens, all grouping modes, filters,
   modal controls, and English, German and Spanish. On a phone the four
   quantities form label/count rows; on a wide screen they sit side by side.
   The information button is to the left of the product name. Check that the action
   icon differs from the filled-basket status icon and that the status slot
   keeps controls aligned. Confirm that cancelled products have no basket
   action and that the bought visibility toggle works.
10. At phone and desktop widths in each language, check Group by and Filter
    are subdued, Add items is green and Close & clear list stands out in amber, with
    aligned control heights.
    With a filter active, its state remains obvious. Hover and keyboard-focus the controls; check
    labels fit, the two buttons wrap together, and basket greens stay distinct.
    Open Close & clear list and check that it explains the list will close
    and unpurchased items can optionally be carried over; cancel without closing.

## Product and main-page controls

Use a test product with two bought units, two ordinary units and one
historical extra in baskets, and one cancelled unit. Shopping List details
and Products both show Total on list 5, Outstanding 0, In baskets 3 and
Bought 2; no cancelled count or attribution is shown in details. Confirm
the figures in EN/DE/ES, after reload, and in two open tabs. Buy a basket:
the total stays 5 while the basket and bought counts update. Close and
clear the list and check that both tabs show only the replacement list.

1. With two required units of a product, select it on Products to open
   the duplicate dialog. Leave that page open in one tab. In another tab,
   add one required unit using Shopping List details. The open Products
   row and duplicate dialog update to three; returning to Products from
   Shopping List also shows three.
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
   details and one using the Products minus control. Both pages update live
   and each action reduces the total by exactly one. With one outstanding
   unit left, cancel and then confirm the removal dialog.
6. With all remaining units in baskets or bought, check removal is
   unavailable and the disabled control explains why. Return a basket
   unit to the list: removal becomes available again on both pages. Check
   EN/DE/ES labels and race a confirmed last-unit removal against another
   shopper's basket action; only one action may succeed.
7. Create a product with "No default shop", then clear the shop on an
   existing product that is not on the current list. Add each to Shopping
   List and group by shop: both appear under "No shop set". Check the blank
   option in EN/DE/ES.
