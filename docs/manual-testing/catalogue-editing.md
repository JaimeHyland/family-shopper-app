# Catalogue forms

Use a development family containing at least two products, shops and categories,
with an administrator and an ordinary member. Check at 320px and 1440px widths.

## Shared appearance and Notes

1. As an administrator, open Add and Edit for Product, Shop and Category.
   All six use a labelled plain-text Notes area, initially 240px high, with
   matching borders, padding, label gap and field spacing. Notes stays within
   the form width. There is no formatting toolbar or rich-text iframe.
2. Paste two lines containing `<and>` and literal HTML such as `<strong>text</strong>`.
   Save and reopen: the same characters and line breaks remain, without
   interpreting them as formatting. Existing stored notes are not converted.
3. Check all three Add dialogs at 844x390 and 320x320. Cancel then Add share
   the footer; X and the actions stay visible while the body scrolls. Scroll
   to every field and any validation errors. The background stays locked.
4. Enter unsaved text, dismiss with Cancel, then reopen. Repeat with X.
   Each Add form returns to its normal defaults with empty Notes. Product
   defaults to Groceries when present (otherwise the first category), quantity
   1, blank unit and no shop; Shop defaults to Supermarket.
5. Submit a duplicate Shop/Category name with distinctive Notes. The bound
   form reopens with values and errors retained until dismissal. Cancel and X
   clear those errors and values; correcting without dismissal saves normally.
   Product Add retains its existing server rejection-and-redirect behaviour;
   this layout change does not add bound-error reopening to that workflow.
6. Submit a valid new record through each Add form. Reopen it and confirm
   all fields and Notes saved. Check Cancel on each Edit without saving.

## Editing and record links

1. As an administrator, open Shops and Categories. Each row has an info icon
   before the name, matching Products. Click different icons and confirm the
   correct record's name and fields appear. Tab to an icon and press Enter;
   the same record opens and the focused link has a visible outline.
2. Compare with Edit product: the content is centred, the fields fill the
   content column, and Save, Cancel and Delete share a wrapping action row.
   Shop keeps its name, type and notes; Category keeps its name and notes.
   Scroll to Notes and actions on a phone: nothing is horizontally clipped.
   All three action buttons should be 40px high with centred, aligned labels.
   Check every field's right border and confirm the form has no horizontal
   scroll. Paste a long note: Notes stays 240px high and scrolls vertically,
   with all borders visible while reading and editing the end of the note.
3. Change the name and notes (and Shop's type), then Cancel. The relevant list
   opens without saving. Reopen using the info icon and confirm stored values
   are unchanged.
4. Submit another existing name with different letter case and distinctive
   notes. The duplicate error appears beside the name, entries remain, and
   nothing is saved. Also submit a blank name, bypassing browser validation
   for this check only; the required-field error replaces duplicate wording.
5. Correct the name to an unused value and Save. The relevant list returns;
   reopen the record and confirm the name, notes and shop type were saved.
   Delete must still lead to the existing confirmation screen, not delete
   immediately.
6. As the ordinary member, use the same info icons, including keyboard
   activation. Details are readable, but edit fields, Save and Delete are
   absent, as on Product details.

## Product-category permissions

1. As an administrator, create and rename a category. Delete an unused
   category, then one containing products: check reassignment to another
   category and leaving products uncategorised. Deleted categories become
   inactive; products are not deleted.
2. As an ordinary member, browse Categories and category details. New category,
   seed-category import, rename and Delete controls are absent. Direct create,
   edit and delete requests are refused without changing any category or product.
   Repeat after granting both catalogue permissions: the restrictions remain.
3. With delegated catalogue-add permission, import starter products into an
   existing category or without a category. The product picker offers existing
   destinations and an uncategorised choice, but no
   category adoption or creation controls. Existing-category selection for
   ordinary permitted product operations remains available.
4. Try a legacy product seed import containing one product whose category exists
   and another whose category is missing. An explanation says only admins can
   create categories and nothing was imported. Neither product is added, the
   missing category is not created, and selected products remain selected.
   As an administrator, the same import can create the missing category.
