// Run through CatalogueDraftTests.test_dom_*: fixtures are real rendered pages.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {JSDOM, VirtualConsole} = require('jsdom');

const fixtures = JSON.parse(readFileSync(process.env.STARTER_CATALOGUE_FIXTURE, 'utf8'));
const source = readFileSync(join(__dirname, '../static/shopping_list/starter_catalogue.js'), 'utf8');
const helper = readFileSync(join(__dirname, 'templates/base.html'), 'utf8')
    .match(/function getBootstrapInstance\([\s\S]+?^\}/m)[0];
const flush = () => new Promise(resolve => setImmediate(resolve));

function setup(page = 'products', options = {}) {
    const step = page === 'removed' ? 'products' : page === 'categories_empty' ? 'categories' : page;
    const navigationErrors = [];
    const virtualConsole = new VirtualConsole();
    virtualConsole.on('jsdomError', error => {
        if (error.message.includes('Not implemented: navigation')) navigationErrors.push(error);
        else throw error;
    });
    const dom = new JSDOM(fixtures[page], {
        url: `http://localhost/families/draft-family/starter/${step}/`,
        runScripts: 'outside-only', virtualConsole,
    });
    const {window} = dom;
    const {document} = window;
    const config = JSON.parse(document.getElementById('starter-catalogue-config').textContent);
    // Fixture URLs use the actual family's generated slug.
    dom.reconfigure({url: `http://localhost${config.urls[step]}`});
    const storageKey = `starter-catalogue:${config.urls.categories}`;
    if (options.marker) window.localStorage.setItem(`${storageKey}:departed`, options.marker);
    if (options.storage || (config.hasDraft && !options.noStorage)) {
        window.sessionStorage.setItem(storageKey, options.storage || JSON.stringify({
            seed: config.draft.seed[0], forms: {}, dirty: false,
        }));
    }
    window.performance.getEntriesByType = () => [{type: options.navigationType || 'navigate'}];
    window.HTMLInputElement.prototype.getClientRects = function () {
        return this.closest('[hidden]') ? [] : [{}];
    };
    const instances = new Map();
    class Modal {
        constructor(element) { this.element = element; instances.set(element, this); }
        static getInstance(element) { return instances.get(element); }
        show() { this.element.dataset.shown = 'true'; }
        hide() {
            this.element.dataset.shown = 'false';
            this.element.dispatchEvent(new window.Event('hidden.bs.modal'));
        }
    }
    window.bootstrap = {Modal};
    window.navigation = new window.EventTarget();
    const discarded = [];
    const beacons = [];
    const loggedErrors = [];
    window.console.error = error => loggedErrors.push(error);
    window.fetch = async (url, request) => {
        discarded.push({url, action: request.body.get('action')});
        return {ok: !options.failDiscard, status: options.failDiscard ? 503 : 204};
    };
    window.navigator.sendBeacon = (url, body) => {
        beacons.push({url, action: body.get('action')});
        return true;
    };
    window.eval(`${helper}\n${source}`);
    const submissions = [];
    const form = document.getElementById('starter-catalogue-form');
    form?.addEventListener('submit', event => {
        if (!event.defaultPrevented) {
            const data = new window.FormData(form);
            data.set('action', event.submitter.value);
            submissions.push(data);
        }
        event.preventDefault();
    });
    function tick(input, checked) {
        input.checked = checked;
        input.dispatchEvent(new window.Event('change', {bubbles: true}));
    }
    function row(name) {
        return Array.from(document.querySelectorAll('[data-product-id]'))
            .find(row => row.querySelector('label').textContent === name);
    }
    return {
        window, document, config, form, tick, row, submissions, discarded, beacons,
        navigationErrors, loggedErrors,
        storage: () => window.sessionStorage.getItem(storageKey),
        marker: () => window.localStorage.getItem(`${storageKey}:departed`),
        modal: () => document.getElementById('starter-catalogue-confirm'),
        continue: () => document.querySelector('[data-confirm-continue]').click(),
        cancel: () => Modal.getInstance(document.getElementById('starter-catalogue-confirm')).hide(),
        open(name) { row(name).querySelector('[data-destination-button]').click(); },
        apply(value) {
            document.getElementById('starter-destination-picker').value = value;
            document.querySelector('[data-destination-apply]').click();
        },
    };
}

test('category bulk selection, partial selections and refresh preserve custom draft only', () => {
    const ui = setup('categories');
    const boxes = Array.from(ui.form.querySelectorAll('[name="adopted"]'));
    boxes[1].disabled = true;
    ui.tick(boxes[0], true);
    ui.document.querySelector('[data-toggle-page]').click();
    assert.ok(boxes.filter(box => !box.disabled).every(box => box.checked));
    assert.equal(boxes[1].checked, false);
    const custom = ui.form.elements.namedItem('custom_category_name');
    custom.value = 'Household';
    ui.document.querySelector('[data-create-custom-category]').click();
    const restored = setup('categories', {storage: ui.storage(), navigationType: 'reload'});
    assert.equal(restored.form.elements.namedItem('custom_categories').value, 'Fruit & Vegetables\nHousehold');
    assert.equal(restored.form.querySelector('[name="adopted"]').checked, true);
    assert.equal(restored.submissions.length, 0);
    restored.form.querySelectorAll('[name="adopted"]')[1].disabled = true;
    restored.document.querySelector('[data-toggle-page]').click();
    assert.ok(Array.from(restored.form.querySelectorAll('[name="adopted"]')).every(box => !box.checked));
    assert.ok(Array.from(restored.form.querySelectorAll('[name="custom_selected"]')).every(box => !box.checked));
});

test('custom category creation lists checked entries, validates and restores unchecked drafts', () => {
    const ui = setup('categories_empty');
    const input = ui.form.elements.namedItem('custom_category_name');
    const heading = ui.document.querySelector('[data-custom-category-heading]');
    const section = ui.document.querySelector('[data-custom-category-section]');
    const button = ui.document.querySelector('[data-create-custom-category]');
    assert.equal(input.tagName, 'INPUT');
    assert.equal(input.type, 'text');
    assert.equal(heading.textContent, 'Create your own custom category');
    assert.equal(section.hidden, true);
    input.value = ' Household ';
    button.click();
    assert.equal(heading.textContent, 'Create another custom category');
    assert.equal(section.hidden, false);
    assert.ok(section.querySelector('hr'));
    assert.equal(input.value, '');
    assert.equal(ui.document.activeElement, input);
    let boxes = Array.from(section.querySelectorAll('[name="custom_selected"]'));
    assert.equal(boxes.length, 1);
    assert.equal(boxes[0].value, 'Household');
    assert.equal(boxes[0].checked, true);
    input.value = 'Cleaning';
    input.dispatchEvent(new ui.window.KeyboardEvent('keydown', {
        key: 'Enter', bubbles: true, cancelable: true,
    }));
    boxes = Array.from(section.querySelectorAll('[name="custom_selected"]'));
    assert.equal(boxes.length, 2);
    assert.equal(ui.submissions.length, 0);
    for (const invalid of ['', 'houseHOLD', 'x'.repeat(51)]) {
        input.value = invalid;
        button.click();
        assert.equal(ui.document.getElementById('custom-category-error').hidden, false);
        assert.equal(section.querySelectorAll('[name="custom_selected"]').length, 2);
    }
    input.value = '';
    input.dispatchEvent(new ui.window.Event('input', {bubbles: true}));
    ui.tick(boxes[0], false);
    ui.tick(boxes[1], false);
    const restored = setup('categories_empty', {storage: ui.storage(), navigationType: 'reload'});
    const restoredBoxes = Array.from(restored.form.querySelectorAll('[name="custom_selected"]'));
    assert.deepEqual(restoredBoxes.map(box => box.value), ['Household', 'Cleaning']);
    assert.ok(restoredBoxes.every(box => !box.checked));
    assert.equal(restored.document.querySelector('[data-custom-category-heading]').textContent,
        'Create another custom category');
    assert.equal(restored.form.elements.namedItem('custom_categories').value, '');
    restored.tick(restoredBoxes[1], true);
    restored.form.querySelector('[value="next"]').click();
    assert.equal(restored.submissions[0].get('custom_categories'), 'Cleaning');
    assert.equal(restored.submissions[0].get('custom_category_names'), 'Household\nCleaning');
    const legacy = JSON.parse(ui.storage());
    delete legacy.forms.categories.custom_category_names;
    legacy.forms.categories.custom_categories = ['Kitchen\nBathroom'];
    const migrated = setup('categories_empty', {storage: JSON.stringify(legacy), navigationType: 'reload'});
    assert.deepEqual(Array.from(migrated.form.querySelectorAll('[name="custom_selected"]'),
        box => ({name: box.value, checked: box.checked})),
    [{name: 'Kitchen', checked: true}, {name: 'Bathroom', checked: true}]);
});

test('chooser enables only for ticked products, preselects current category and cancellation does not move', () => {
    const ui = setup();
    const row = ui.row('Potatoes');
    const button = row.querySelector('button');
    assert.equal(button.disabled, true);
    ui.tick(row.querySelector('[name="products"]'), true);
    assert.equal(button.disabled, false);
    assert.equal(button.textContent, 'Change category');
    ui.open('Potatoes');
    const picker = ui.document.getElementById('starter-destination-picker');
    assert.equal(picker.value, 'adopted:0');
    assert.deepEqual(Array.from(picker.options, option => option.value),
        ['', 'adopted:0', 'new:Fruit & Vegetables']);
    picker.value = 'new:Fruit & Vegetables';
    ui.window.bootstrap.Modal.getInstance(ui.document.getElementById('starter-destination-modal')).hide();
    assert.equal(row.querySelector('select').value, 'adopted:0');
    const uncategorised = setup('removed');
    const potato = uncategorised.row('Potatoes');
    uncategorised.tick(potato.querySelector('input'), true);
    uncategorised.open('Potatoes');
    assert.equal(uncategorised.document.getElementById('starter-destination-picker').selectedIndex, -1);
    assert.equal(potato.querySelector('button').textContent, 'Choose category');
});

test('applying a destination immediately regroups and synchronises group and footer toggles', () => {
    const ui = setup();
    const row = ui.row('Potatoes');
    const checkbox = row.querySelector('[name="products"]');
    ui.tick(checkbox, true);
    ui.open('Potatoes');
    ui.apply('new:Fruit & Vegetables');
    const group = row.closest('[data-product-group]');
    assert.equal(group.dataset.productGroup, 'new:Fruit & Vegetables');
    assert.equal(checkbox.checked, true);
    assert.equal(group.querySelector('[data-toggle-products]').textContent,
        'Deselect all products in this category');
    ui.document.querySelector('[data-toggle-page]').click();
    assert.ok(Array.from(ui.form.querySelectorAll('[name="products"]')).every(box => box.checked));
    assert.equal(ui.document.querySelector('[data-toggle-page]').textContent,
        'Deselect all products shown on this page');
    ui.open('Potatoes');
    ui.apply('adopted:0');
    assert.equal(group.querySelector('[data-toggle-products]').disabled, true);
    ui.document.querySelector('[data-toggle-page]').click();
    assert.ok(Array.from(ui.form.querySelectorAll('[name="products"]')).every(box => !box.checked));
    ui.tick(checkbox, true);
    const categoryToggle = row.closest('fieldset').querySelector('[data-toggle-products]');
    assert.equal(categoryToggle.textContent, 'Select all products in this category');
    categoryToggle.click();
    assert.ok(Array.from(row.closest('fieldset').querySelectorAll('[name="products"]'))
        .every(box => box.checked));
});

test('group buttons toggle partial selections, clear only their group and skip disabled products', () => {
    const ui = setup();
    const potato = ui.row('Potatoes').querySelector('[name="products"]');
    const apple = ui.row('Apples').querySelector('[name="products"]');
    const group = potato.closest('[data-product-group]');
    const toggle = group.querySelector('[data-toggle-products]');
    const clear = group.querySelector('[data-clear-products]');
    const choices = Array.from(group.querySelectorAll('[name="products"]'));
    assert.equal(toggle.type, 'button');
    assert.equal(clear.type, 'button');
    assert.equal(clear.disabled, true);
    ui.tick(apple, true);
    ui.tick(potato, true);
    assert.equal(toggle.textContent, 'Select all products in this category');
    toggle.click();
    assert.ok(choices.every(box => box.checked));
    assert.equal(toggle.textContent, 'Deselect all products in this category');
    assert.equal(toggle.getAttribute('aria-pressed'), 'true');
    toggle.click();
    assert.ok(choices.every(box => !box.checked));
    assert.equal(apple.checked, true);
    const disabled = choices.find(box => box !== potato);
    disabled.disabled = true;
    toggle.click();
    assert.equal(disabled.checked, false);
    assert.equal(potato.checked, true);
    assert.equal(toggle.textContent, 'Deselect all products in this category');
    disabled.checked = true;
    clear.click();
    assert.equal(disabled.checked, true);
    assert.equal(potato.checked, false);
    assert.equal(apple.checked, true);
    assert.equal(clear.disabled, true);
    assert.equal(toggle.textContent, 'Select all products in this category');
    choices.forEach(box => { box.disabled = true; });
    potato.dispatchEvent(new ui.window.Event('change', {bubbles: true}));
    assert.equal(toggle.disabled, true);
    assert.equal(clear.disabled, true);
    const uncategorisedToggle = apple.closest('[data-product-group]').querySelector('[data-toggle-products]');
    ui.tick(apple, false);
    assert.equal(uncategorisedToggle.textContent, 'Select all products with no category');
    uncategorisedToggle.click();
    assert.equal(uncategorisedToggle.textContent, 'Deselect all products with no category');
    uncategorisedToggle.click();
    assert.equal(uncategorisedToggle.textContent, 'Select all products with no category');
    assert.equal(ui.submissions.length, 0);
});

test('untick, retick, refresh and removed destinations preserve draft assignment and ticks correctly', () => {
    const ui = setup();
    const row = ui.row('Potatoes');
    ui.tick(row.querySelector('input'), true);
    ui.open('Potatoes');
    ui.apply('new:Fruit & Vegetables');
    ui.tick(row.querySelector('input'), false);
    assert.equal(row.classList.contains('text-muted'), true);
    assert.equal(row.querySelector('button').disabled, true);
    const restored = setup('products', {storage: ui.storage(), navigationType: 'reload'});
    const potato = restored.row('Potatoes');
    assert.equal(potato.closest('fieldset').dataset.productGroup, 'new:Fruit & Vegetables');
    assert.equal(potato.querySelector('input').checked, false);
    restored.tick(potato.querySelector('input'), true);
    assert.equal(potato.classList.contains('text-muted'), false);
    assert.equal(potato.querySelector('button').disabled, false);
    restored.open('Potatoes');
    restored.apply('adopted:0');
    const removed = setup('removed', {storage: restored.storage()});
    assert.equal(removed.row('Potatoes').closest('fieldset').dataset.productGroup, '');
    assert.equal(removed.row('Potatoes').querySelector('input').checked, true);
});

test('page toggles preserve disabled and hidden selections and do not submit', () => {
    const ui = setup();
    const hidden = ui.row('Potatoes');
    hidden.hidden = true;
    ui.tick(hidden.querySelector('input'), true);
    const disabled = ui.row('Apples').querySelector('input');
    disabled.disabled = true;
    ui.document.querySelector('[data-toggle-page]').click();
    assert.equal(disabled.checked, false);
    assert.equal(hidden.querySelector('input').checked, true);
    ui.document.querySelector('[data-toggle-page]').click();
    assert.equal(hidden.querySelector('input').checked, true);
    assert.equal(ui.submissions.length, 0);
});

test('skip products cancellation keeps the draft and confirmation submits the categories-only action', async () => {
    const ui = setup();
    ui.tick(ui.row('Potatoes').querySelector('input'), true);
    ui.form.querySelector('[value="skip_products"]').click();
    assert.equal(ui.modal().dataset.shown, 'true');
    ui.cancel();
    assert.equal(ui.submissions.length, 0);
    assert.equal(ui.row('Potatoes').querySelector('input').checked, true);
    ui.form.querySelector('[value="skip_products"]').click();
    ui.continue();
    await flush();
    assert.equal(ui.submissions.length, 1);
    assert.equal(ui.submissions[0].get('action'), 'skip_products');
    assert.equal(ui.submissions[0].get('confirm_choices'), '1');
    assert.equal(JSON.parse(ui.storage()).completing, true);
    const reopened = setup('welcome', {storage: ui.storage()});
    assert.equal(JSON.parse(reopened.storage()).dirty, false);
});

test('in-app exit warns; staying retains choices, successful exit discards, and failure is visible', async () => {
    const ui = setup();
    ui.tick(ui.row('Potatoes').querySelector('input'), true);
    const link = ui.document.querySelector('a[href$="/shopping-list/"]');
    link.click();
    ui.cancel();
    assert.equal(ui.discarded.length, 0);
    assert.equal(JSON.parse(ui.storage()).dirty, true);
    link.click();
    ui.continue();
    await flush();
    assert.equal(ui.storage(), null);
    assert.deepEqual(ui.discarded.map(request => request.action), ['discard']);
    const failed = setup('products', {failDiscard: true});
    failed.tick(failed.row('Potatoes').querySelector('input'), true);
    failed.document.querySelector('a[href$="/shopping-list/"]').click();
    failed.continue();
    await flush();
    assert.equal(JSON.parse(failed.storage()).dirty, true);
    assert.equal(failed.document.querySelector('[data-draft-error]').hidden, false);
    assert.equal(failed.loggedErrors.length, 1);
});

test('native exit warning, confirmed departure and reload retain or discard the right draft', async () => {
    const ui = setup();
    ui.tick(ui.row('Potatoes').querySelector('input'), true);
    const warning = new ui.window.Event('beforeunload', {cancelable: true});
    ui.window.dispatchEvent(warning);
    assert.equal(warning.defaultPrevented, true);
    ui.window.dispatchEvent(new ui.window.PageTransitionEvent('pagehide'));
    assert.equal(JSON.parse(ui.storage()).departed, true);
    assert.equal(ui.beacons.length, 0);
    const reload = setup('products', {storage: ui.storage(), navigationType: 'reload'});
    assert.equal(reload.row('Potatoes').querySelector('input').checked, true);
    const reopened = setup('products', {storage: ui.storage()});
    await flush();
    assert.equal(reopened.storage(), null);
    assert.equal(reopened.discarded.length, 1);
    const newTab = setup('products', {noStorage: true, marker: ui.marker()});
    await flush();
    assert.equal(newTab.storage(), null);
    assert.equal(newTab.discarded.length, 1);
    const refresh = setup();
    refresh.tick(refresh.row('Potatoes').querySelector('input'), true);
    const refreshEvent = new refresh.window.Event('navigate');
    refreshEvent.destination = {url: refresh.window.location.href};
    refresh.window.navigation.dispatchEvent(refreshEvent);
    const refreshWarning = new refresh.window.Event('beforeunload', {cancelable: true});
    refresh.window.dispatchEvent(refreshWarning);
    assert.equal(refreshWarning.defaultPrevented, false);
    refresh.window.dispatchEvent(new refresh.window.PageTransitionEvent('pagehide'));
    assert.equal(refresh.beacons.length, 0);
    const departure = setup();
    departure.tick(departure.row('Potatoes').querySelector('input'), true);
    const navigate = new departure.window.Event('navigate');
    navigate.destination = {url: 'https://example.org/'};
    departure.window.navigation.dispatchEvent(navigate);
    departure.window.dispatchEvent(new departure.window.PageTransitionEvent('pagehide'));
    assert.equal(departure.beacons[0].action, 'discard');
    const olderBrowser = setup();
    olderBrowser.window.navigation = undefined;
    olderBrowser.tick(olderBrowser.row('Potatoes').querySelector('input'), true);
    olderBrowser.window.dispatchEvent(new olderBrowser.window.PageTransitionEvent('pagehide'));
    const olderReload = setup('products', {
        storage: olderBrowser.storage(), marker: olderBrowser.marker(), navigationType: 'reload',
    });
    assert.equal(olderReload.row('Potatoes').querySelector('input').checked, true);
});

test('Back submits only the draft; changing a collection requires confirming draft replacement', async () => {
    const ui = setup();
    ui.tick(ui.row('Potatoes').querySelector('input'), true);
    ui.form.querySelector('[value="back"]').click();
    assert.equal(ui.submissions[0].get('action'), 'back');
    assert.equal(ui.submissions[0].get('confirm_choices'), '');
    assert.equal(JSON.parse(ui.storage()).forms.products.products.length, 1);
    const categories = setup('categories', {storage: ui.storage()});
    const seed = categories.form.elements.namedItem('seed');
    seed.value = Array.from(seed.options).find(option => option.value !== seed.value).value;
    categories.form.querySelector('[value="next"]').click();
    assert.equal(categories.submissions.length, 0);
    categories.cancel();
    assert.ok(JSON.parse(categories.storage()).forms.products);
    categories.form.querySelector('[value="dataset"]').click();
    categories.continue();
    await flush();
    assert.equal(categories.submissions[0].get('action'), 'dataset');
    assert.deepEqual(JSON.parse(categories.storage()).forms.products, undefined);
});
