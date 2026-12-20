// Run with: node --test shopping_list/tests_starter_choices.js
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');

const source = readFileSync(join(__dirname, '../static/shopping_list/starter_choices.js'), 'utf8');
const bootstrapHelper = readFileSync(join(__dirname, 'templates/base.html'), 'utf8')
    .match(/function getBootstrapInstance\([\s\S]+?^\}/m)[0];

function setup(step, choices, fields = {}) {
    const listeners = {};
    const confirmListeners = {};
    let refreshView;
    const categoryIds = new Set(choices.filter(input => input.category !== undefined)
        .map(input => input.category));
    const groups = step === 'products' ? [
        {group: 'adopted'}, {group: 'products'},
        ...Array.from(categoryIds, category => ({group: 'products', category})),
    ] : [];
    const buttons = groups.map(({group, category}) => {
        const label = group === 'adopted' ? 'categories' : 'products';
        const scope = category === undefined ? 'shown on this page' : 'in this category';
        return {
            category,
            type: category === undefined ? 'button' : 'checkbox',
            checked: false, indeterminate: false,
            labels: [{textContent: 'Select all products in this category'}],
            dataset: {
                wizardToggleGroup: group,
                selectLabel: `Select all ${label} ${scope}`,
                deselectLabel: `Deselect all ${label} ${scope}`,
            },
            disabled: true, textContent: '',
            closest: () => category === undefined ? null : {
                querySelectorAll: selector => form.querySelectorAll(selector)
                    .filter(input => input.category === category),
            },
            addEventListener(event, handler) { this[event] = handler; },
        };
    });
    const confirmation = {value: ''};
    const destinationButtons = Object.keys(fields)
        .filter(name => name.startsWith('destination_') && fields[name].dataset)
        .map(name => ({
            dataset: {
                wizardDestination: name.slice(12),
                productName: choices.find(input => input.name === 'products' && input.value === name.slice(12))
                    .labels[0].textContent,
            },
            textContent: '',
            focus() { this.focused = true; },
            addEventListener(event, handler) { this[event] = handler; },
        }));
    const picker = {
        value: '', options: [],
        replaceChildren(...options) { this.options = options; },
    };
    const applyDestination = {
        addEventListener(event, handler) { this[event] = handler; },
    };
    const destinationProduct = {textContent: ''};
    const destinationModal = {
        querySelector: selector => ({
            '[data-destination-picker]': picker,
            '[data-destination-apply]': applyDestination,
            '[data-destination-product]': destinationProduct,
        })[selector],
        addEventListener(event, handler) { this[event] = handler; },
    };
    const skip = step === 'usual' ? null : {disabled: false};
    const skipHelp = {hidden: true};
    const list = {
        items: [],
        replaceChildren() { this.items = []; },
        appendChild(item) { this.items.push(item.textContent); },
    };
    const confirmButton = {
        addEventListener: (event, handler) => { confirmListeners[event] = handler; },
    };
    const modalElement = {
        querySelector: selector => selector === '[data-wizard-choice-list]' ? list : confirmButton,
    };
    const modal = {
        shown: 0, hidden: 0,
        show() { this.shown++; },
        hide() { this.hidden++; },
    };
    const modalInstances = new Map();
    function Modal(element) {
        modalInstances.set(element, modal);
        return modal;
    }
    Modal.getInstance = element => modalInstances.get(element);
    const submissions = [];
    const form = {
        dataset: {
            wizardChoicesForm: step, usualShopLabel: 'Usual shop',
            noCategoryLabel: 'No category', chooseCategoryLabel: 'Choose a category',
            changeCategoryLabel: 'Change the category',
        },
        elements: {namedItem: name => name === 'confirm_choices' ? confirmation : fields[name]},
        querySelector(selector) { return this.querySelectorAll(selector)[0] || null; },
        querySelectorAll(selector) {
            if (selector === '[data-wizard-toggle-group]') return buttons;
            if (selector === '[data-wizard-destination]') return destinationButtons;
            const name = selector.match(/\[name="([^"]+)"\]/);
            const value = selector.match(/\[value="([^"]+)"\]/);
            const inputs = [...choices, ...buttons.filter(button => button.type === 'checkbox')];
            return inputs.filter(choice =>
                (!name || choice.name === name[1]) &&
                (!value || choice.value === value[1]) &&
                (!selector.includes('[name]') || choice.name !== undefined) &&
                (!selector.includes(':checked') || choice.checked) &&
                !choice.disabled && !choice.fieldsetDisabled);
        },
        addEventListener: (event, handler) => { listeners[event] = handler; },
        dispatchEvent: event => listeners[event.type]({target: form}),
        requestSubmit(submitter) {
            const event = makeEvent(submitter);
            listeners.submit(event);
            submissions.push({submitter, prevented: event.prevented, confirmation: confirmation.value});
        },
    };
    function makeEvent(submitter) {
        return {
            submitter, prevented: false,
            preventDefault() { this.prevented = true; },
        };
    }
    const document = {
        querySelector: selector => ({
            '[data-wizard-choices-form]': form,
            '[data-wizard-skip]': skip,
            '[data-wizard-skip-help]': skipHelp,
        })[selector],
        getElementById: id => id === 'starter-destination-modal' ? destinationModal : modalElement,
        createElement: () => ({textContent: ''}),
    };
    vm.runInNewContext(`${bootstrapHelper}\n${source}`, {
        document, bootstrap: {Modal},
        getComputedStyle: input => ({visibility: input.visibility || 'visible'}),
        Event: class { constructor(type) { this.type = type; } },
        MutationObserver: class {
            constructor(callback) { refreshView = callback; }
            observe() {}
        },
    });
    return {
        skip, skipHelp, list, modal, submissions, confirmation,
        picker, destinationProduct,
        destinationButton: id => destinationButtons.find(button => button.dataset.wizardDestination === id),
        openDestination(id) { this.destinationButton(id).click(); },
        applyDestination: () => applyDestination.click(),
        cancelDestination: () => destinationModal['hidden.bs.modal'](),
        button: (group, category) => buttons.find(button =>
            button.dataset.wizardToggleGroup === group && button.category === category),
        toggle(group, category) {
            const button = this.button(group, category);
            if (!button.disabled) {
                if (button.type === 'checkbox') {
                    button.checked = !button.checked;
                    button.indeterminate = false;
                }
                button.click();
            }
        },
        refreshView: () => refreshView(),
        change: () => listeners.change(),
        submit: submitter => {
            const event = makeEvent(submitter);
            listeners.submit(event);
            return event;
        },
        confirm: () => confirmListeners.click(),
    };
}

function choice(name, value, label, checked = true, disabled = false, category) {
    return {
        name, value, labels: [{textContent: label}], checked, disabled, category,
        visible: true,
        getClientRects() { return this.visible ? [{}] : []; },
    };
}

function destinationField(value = '') {
    const options = [
        ['', 'Choose a category'], ['none:', 'No category'],
        ['adopted:0', 'Dairy'], ['existing:1', 'Family category'], ['new:category', 'New category'],
    ].map(([value, textContent]) => ({
        value, textContent, cloneNode() { return {...this}; },
    }));
    return {
        value, options, dataset: {starterDestination: 'adopted:0'},
        get selectedOptions() { return options.filter(option => option.value === this.value); },
    };
}

test('destination modal defaults only for selected categories and cancels without changing choices', () => {
    const category = choice('adopted', '0', 'Select this category', false);
    const product = choice('products', '1', 'Milk', true);
    const field = destinationField();
    const ui = setup('products', [category, product], {destination_1: field});
    assert.equal(ui.destinationButton('1').textContent, 'Choose a category');
    ui.openDestination('1');
    assert.equal(ui.picker.value, '');
    assert.equal(ui.destinationProduct.textContent, 'Milk');
    ui.picker.value = 'existing:1';
    ui.cancelDestination();
    assert.equal(field.value, '');
    assert.equal(ui.destinationButton('1').focused, true);
    category.checked = true;
    ui.change();
    ui.openDestination('1');
    assert.equal(ui.picker.value, 'adopted:0');
    assert.equal(ui.destinationButton('1').textContent, 'Change the category');
    category.checked = false;
    ui.change();
    assert.equal(field.value, '');
    assert.equal(ui.destinationButton('1').textContent, 'Choose a category');
    ui.openDestination('1');
    assert.equal(ui.picker.value, '');
    ui.picker.value = 'existing:1';
    ui.applyDestination();
    assert.equal(field.value, 'existing:1');
    category.checked = true;
    ui.change();
    category.checked = false;
    ui.change();
    assert.equal(field.value, 'existing:1');
    assert.equal(ui.destinationButton('1').textContent, 'Change the category');
    assert.equal(ui.submissions.length, 0);
});

test('product confirmation reports no category unless selected or explicitly assigned', () => {
    const category = choice('adopted', '0', 'Select this category', false);
    const field = destinationField();
    const ui = setup('products', [category, choice('products', '1', 'Milk', true)], {
        destination_1: field, new_category: {value: 'Special food'},
    });
    ui.submit({value: 'next'});
    assert.deepEqual(ui.list.items, ['Milk — No category']);
    category.checked = true;
    ui.change();
    ui.submit({value: 'next'});
    assert.deepEqual(ui.list.items, ['Select this category', 'Milk — Dairy']);
    category.checked = false;
    ui.change();
    ui.openDestination('1');
    ui.picker.value = 'new:category';
    ui.applyDestination();
    ui.submit({value: 'next'});
    assert.deepEqual(ui.list.items, ['Milk — Special food']);
    assert.equal(ui.submissions.length, 0);
});

test('category product toggles isolate two categories and synchronize with footer and individual ticks', () => {
    const adopted = choice('adopted', '0', 'Adopt Dairy', false);
    const milk = choice('products', '0', 'Milk', true, false, 'dairy');
    const butter = choice('products', '1', 'Butter', false, false, 'dairy');
    const apples = choice('products', '2', 'Apples', false, false, 'fruit');
    const pears = choice('products', '3', 'Pears', false, false, 'fruit');
    const ui = setup('products', [adopted, milk, butter, apples, pears]);
    const dairyButton = ui.button('products', 'dairy');
    const fruitButton = ui.button('products', 'fruit');
    const footer = ui.button('products');
    assert.equal(dairyButton.checked, false);
    assert.equal(dairyButton.indeterminate, true);
    ui.toggle('products', 'dairy');
    assert.ok(milk.checked && butter.checked);
    assert.ok(!apples.checked && !pears.checked);
    assert.equal(dairyButton.checked, true);
    assert.equal(dairyButton.indeterminate, false);
    assert.equal(footer.textContent, footer.dataset.selectLabel);
    ui.toggle('products', 'fruit');
    assert.ok(apples.checked && pears.checked);
    assert.equal(footer.textContent, footer.dataset.deselectLabel);
    ui.toggle('products', 'dairy');
    assert.ok(!milk.checked && !butter.checked);
    assert.ok(apples.checked && pears.checked);
    assert.equal(footer.textContent, footer.dataset.selectLabel);
    ui.toggle('products');
    assert.ok(dairyButton.checked && fruitButton.checked);
    assert.ok(!dairyButton.indeterminate && !fruitButton.indeterminate);
    ui.toggle('products');
    assert.ok([milk, butter, apples, pears].every(input => !input.checked));
    assert.ok(!dairyButton.checked && !fruitButton.checked);
    assert.ok(!dairyButton.indeterminate && !fruitButton.indeterminate);
    milk.checked = true;
    ui.change();
    assert.equal(dairyButton.checked, false);
    assert.equal(dairyButton.indeterminate, true);
    butter.checked = true;
    ui.change();
    assert.equal(dairyButton.checked, true);
    assert.equal(dairyButton.indeterminate, false);
    assert.equal(footer.textContent, footer.dataset.selectLabel);
    assert.equal(adopted.checked, false);
    assert.equal(ui.modal.shown, 0);
    assert.equal(ui.submissions.length, 0);
    assert.equal(ui.confirmation.value, '');
});

test('category product toggles cover their dataset but skip disabled products and disable empty groups', () => {
    const hidden = choice('products', '0', 'Filtered Milk', false, false, 'dairy');
    hidden.visible = false;
    const disabled = choice('products', '1', 'Already added', true, true, 'dairy');
    const unavailable = choice('products', '2', 'Unavailable', false, true, 'fruit');
    const fieldsetDisabled = choice('products', '3', 'Disabled fieldset', true, false, 'fruit');
    fieldsetDisabled.fieldsetDisabled = true;
    const ui = setup('products', [hidden, disabled, unavailable, fieldsetDisabled]);
    assert.equal(ui.button('products').disabled, true);
    assert.equal(ui.button('products', 'fruit').disabled, true);
    assert.equal(ui.button('products', 'dairy').disabled, false);
    ui.toggle('products', 'dairy');
    assert.equal(hidden.checked, true);
    assert.equal(disabled.checked, true);
    assert.equal(ui.button('products', 'dairy').checked, true);
    ui.toggle('products', 'dairy');
    assert.equal(hidden.checked, false);
    ui.toggle('products', 'fruit');
    assert.deepEqual([disabled.checked, unavailable.checked, fieldsetDisabled.checked], [true, false, true]);
    hidden.disabled = true;
    ui.refreshView();
    assert.equal(ui.button('products', 'dairy').disabled, true);
});

test('category selection checkbox is excluded from saved choices and confirmation summaries', () => {
    const ui = setup('products', [
        choice('products', '1', 'Milk', false, false, 'dairy'),
    ], {
        destination_1: {value: 'existing:1', selectedOptions: [{textContent: 'Dairy'}]},
    });
    ui.toggle('products', 'dairy');
    assert.equal(ui.button('products', 'dairy').checked, true);
    assert.equal(ui.modal.shown, 0);
    assert.equal(ui.submissions.length, 0);
    assert.equal(ui.submit({value: 'next'}).prevented, true);
    assert.deepEqual(ui.list.items, ['Milk — Dairy']);
    ui.confirm();
    assert.equal(ui.submissions.length, 1);
    assert.equal(ui.submissions[0].confirmation, '1');
});

test('page toggles complete partial selections and clear only their own group', () => {
    const categories = [
        choice('adopted', '0', 'Dairy', true),
        choice('adopted', '1', 'Fruit', false),
    ];
    const products = [
        choice('products', '0', 'Milk', false),
        choice('products', '1', 'Apples', true),
    ];
    const ui = setup('products', [...categories, ...products]);
    ui.toggle('adopted');
    assert.ok(categories.every(input => input.checked));
    assert.deepEqual(products.map(input => input.checked), [false, true]);
    assert.equal(ui.button('adopted').textContent, 'Deselect all categories shown on this page');
    ui.toggle('adopted');
    assert.ok(categories.every(input => !input.checked));
    assert.equal(ui.button('adopted').textContent, 'Select all categories shown on this page');
    ui.toggle('products');
    assert.ok(products.every(input => input.checked));
    assert.ok(categories.every(input => !input.checked));
    assert.equal(ui.button('products').textContent, 'Deselect all products shown on this page');
    ui.toggle('products');
    assert.ok(products.every(input => !input.checked));
    assert.equal(ui.button('products').textContent, 'Select all products shown on this page');
    assert.equal(ui.skip.disabled, false);
});

test('page toggles preserve hidden, off-page and disabled entries in both groups', () => {
    for (const group of ['adopted', 'products']) {
        const eligible = choice(group, '0', 'Visible', false);
        const hiddenSelected = choice(group, '1', 'Filtered out', true);
        const hiddenUnselected = choice(group, '2', 'Other page', false);
        hiddenSelected.visible = hiddenUnselected.visible = false;
        const cssHidden = choice(group, '3', 'Invisible', true);
        cssHidden.visibility = 'hidden';
        const disabled = choice(group, '4', 'Already added', true, true);
        const disabledUnselected = choice(group, '5', 'Unavailable', false, true);
        const fieldsetDisabled = choice(group, '6', 'Disabled fieldset', false);
        fieldsetDisabled.fieldsetDisabled = true;
        const excluded = [
            hiddenSelected, hiddenUnselected, cssHidden,
            disabled, disabledUnselected, fieldsetDisabled,
        ];
        const before = excluded.map(input => input.checked);
        const choices = [eligible, ...excluded];
        const ui = setup('products', choices);
        ui.toggle(group);
        assert.equal(eligible.checked, true);
        assert.equal(ui.button(group).textContent, ui.button(group).dataset.deselectLabel);
        assert.deepEqual(excluded.map(input => input.checked), before);
        ui.toggle(group);
        assert.equal(eligible.checked, false);
        assert.deepEqual(excluded.map(input => input.checked), before);
        choices.shift();
        ui.refreshView();
        assert.equal(ui.button(group).disabled, true);
    }
});

test('page-toggle labels and availability track individual choices and view changes', () => {
    const selected = choice('products', '0', 'Milk', true);
    const unselected = choice('products', '1', 'Apples', false);
    unselected.visible = false;
    const choices = [selected, unselected];
    const ui = setup('products', choices);
    const button = ui.button('products');
    assert.equal(ui.button('adopted').disabled, true);
    assert.equal(button.textContent, button.dataset.deselectLabel);
    unselected.visible = true;
    ui.refreshView();
    assert.equal(button.textContent, button.dataset.selectLabel);
    unselected.checked = true;
    ui.change();
    assert.equal(button.textContent, button.dataset.deselectLabel);
    selected.checked = false;
    ui.change();
    assert.equal(button.textContent, button.dataset.selectLabel);
    selected.visible = unselected.visible = false;
    ui.refreshView();
    assert.equal(button.disabled, true);
    assert.equal(button.textContent, button.dataset.selectLabel);
    choices.push(choice('products', '2', 'New page', true));
    ui.refreshView();
    assert.equal(button.disabled, false);
    assert.equal(button.textContent, button.dataset.deselectLabel);
    choices[2].disabled = true;
    ui.refreshView();
    assert.equal(button.disabled, true);
});

test('page-wide selections update skip but save only through navigation confirmation', () => {
    const ui = setup('products', [choice('products', '1', 'Milk', false)], {
        destination_1: {value: 'existing:1', selectedOptions: [{textContent: 'Dairy'}]},
    });
    ui.toggle('products');
    assert.equal(ui.skip.disabled, true);
    assert.equal(ui.modal.shown, 0);
    assert.equal(ui.submissions.length, 0);
    assert.equal(ui.confirmation.value, '');
    assert.equal(ui.submit({value: 'next'}).prevented, true);
    assert.deepEqual(ui.list.items, ['Milk — Dairy']);
    assert.equal(ui.submissions.length, 0);
    ui.confirm();
    assert.equal(ui.submissions.length, 1);
    assert.equal(ui.submissions[0].confirmation, '1');
});

test('empty navigation proceeds and skip follows the current selections', () => {
    const product = choice('products', '1', 'Milk', false);
    const ui = setup('products', [product]);
    assert.equal(ui.skip.disabled, false);
    assert.equal(ui.submit({value: 'next'}).prevented, false);
    assert.equal(ui.modal.shown, 0);
    product.checked = true;
    ui.change();
    assert.equal(ui.skip.disabled, true);
    assert.equal(ui.skipHelp.hidden, false);
    product.checked = false;
    ui.change();
    assert.equal(ui.skip.disabled, false);
    assert.equal(ui.skipHelp.hidden, true);
});

test('product navigation lists choices and destinations and saves only after confirmation', () => {
    const category = choice('adopted', '0', 'Adopt category: Dairy');
    const product = choice('products', '1', 'Milk');
    const ui = setup('products', [category, product], {
        destination_1: {value: 'new:category', selectedOptions: [{textContent: 'New category'}]},
        new_category: {value: 'Fresh food'},
    });
    const back = {value: 'back'};
    assert.equal(ui.submit(back).prevented, true);
    assert.deepEqual(ui.list.items, ['Adopt category: Dairy', 'Milk — Fresh food']);
    assert.equal(ui.submissions.length, 0);
    assert.equal(ui.submit(back).prevented, true);
    ui.confirm();
    assert.equal(ui.modal.hidden, 1);
    assert.equal(ui.submissions.length, 1);
    assert.equal(ui.submissions[0].submitter, back);
    assert.equal(ui.submissions[0].prevented, false);
    assert.equal(ui.submissions[0].confirmation, '1');
    assert.equal(ui.confirmation.value, '');
});

test('shops and usual-shop choices are summarized without disabled entries', () => {
    const shops = setup('shops', [
        choice('shops', '1', 'Local — Main Street'),
        choice('shops', '2', 'Already added', true, true),
    ]);
    assert.equal(shops.submit({value: 'next'}).prevented, true);
    assert.deepEqual(shops.list.items, ['Local — Main Street']);
    const usual = setup('usual', [choice('categories', '3', 'Fruit')], {
        shop: {selectedOptions: [{textContent: 'No default shop'}]},
    });
    assert.equal(usual.submit({value: 'next'}).prevented, true);
    assert.deepEqual(usual.list.items, ['Usual shop: No default shop', 'Fruit']);
    usual.confirm();
    assert.equal(usual.submissions[0].confirmation, '1');
});

test('explicit add action does not open a navigation modal', () => {
    const ui = setup('shops', [choice('shops', '1', 'Local')]);
    assert.equal(ui.submit({value: 'import'}).prevented, false);
    assert.equal(ui.modal.shown, 0);
});
