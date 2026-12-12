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
   Milk. Its table shows Total on list 3, Outstanding 2, In a basket 1 and
   Bought 0; shopper names and secondary controls appear below it. A basket
   containing an item appears to the right of those controls.
3. The first member puts the remaining units in their basket. The button
   becomes full green with a labelled basket icon. It remains enabled. In
   the modal, the basket indicator looks full; it also looks full if bought
   and basketed units together cover the required quantity.
4. The second member presses the button, cancels the confirmation and
   verifies nothing changes. Repeat and confirm; exactly one extra appears
   in their basket and the row still reads `Milk x 3`. Return the extra
   using Details: it remains unassigned, and the button stays full green
   with the basket icon. The modal still shows Total on list 3 and
   Outstanding 0; In a basket changes from 4 to 3.
5. Buy both baskets. The row stays visible with a full-green button and a
   labelled tick. Add an extra via confirmation: the basket icon returns.
   Buy or return it; the tick returns when no baskets contain Milk.
6. With one required unit outstanding, press the button concurrently as
   both members. One succeeds and the other must confirm before adding an
   extra. Confirm and cancel on separate attempts.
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
    are subdued, Add items is green and Close list stands out in amber, with
    aligned control heights.
    With a filter active, its state remains obvious. Hover and keyboard-focus the controls; check
    labels fit, the two buttons wrap together, and basket greens stay distinct.
