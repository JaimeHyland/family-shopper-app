// Run with: node --test shopping_list/tests_unit_controls.js
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');

function compatibilitySource() {
    const template = readFileSync(join(__dirname, 'templates/base.html'), 'utf8');
    return template.slice(template.indexOf('function getBootstrapInstance('),
        template.indexOf('function submitForm()'));
}

test('buy basket confirmation submits once until the request finishes', async () => {
    const template = readFileSync(join(__dirname, 'templates/base.html'), 'utf8');
    const source = template.slice(
        template.indexOf('function confirmBuyBasket('),
        template.indexOf('// Submits one product row'),
    );
    let resolvePurchase;
    let purchases = 0;
    const context = vm.createContext({
        buyMyBasket: () => {
            purchases++;
            return new Promise(resolve => { resolvePurchase = resolve; });
        },
    });
    vm.runInContext(source, context);
    const button = {disabled: false};
    const purchase = context.confirmBuyBasket(button);
    context.confirmBuyBasket(button);
    assert.equal(purchases, 1);
    assert.equal(button.disabled, true);
    resolvePurchase();
    await purchase;
    assert.equal(button.disabled, false);
});

test('product quantity and duplicate prompt update live, including a filtered row', () => {
    const template = readFileSync(join(__dirname, 'templates/base.html'), 'utf8');
    const source = template.slice(
        template.indexOf('function updateProductListStatus('),
        template.indexOf('// Tracks whether the "list complete"'),
    );
    const hidden = new Set(['d-none']);
    const elements = Object.fromEntries([
        '.on-list-quantity', '.on-list-unbasketed-quantity',
        '.on-list-basket-quantity', '.on-list-bought-quantity',
    ].map(selector => [selector, {textContent: ''}]));
    elements['.on-list-badge'] = {
        classList: {
            add: name => hidden.add(name),
            remove: name => hidden.delete(name),
        },
    };
    const removeButton = {disabled: false, dataset: {}};
    const removeAttributes = {};
    const removeControl = {
        dataset: {enabledTitle: 'Remove', disabledTitle: 'Unavailable'},
        classList: {toggle: (name, value) => { removeAttributes[name] = value; }},
        setAttribute: (name, value) => { removeAttributes[name] = value; },
        removeAttribute: name => { delete removeAttributes[name]; },
        querySelector: () => removeButton,
    };
    elements['.product-remove-control'] = removeControl;
    const conflictElements = {
        '.duplicate-required-quantity': {textContent: ''},
        '.duplicate-next-quantity': {textContent: ''},
    };
    let rendered = true;
    const context = vm.createContext({
        document: {
            querySelector: selector => {
                if (selector === ".duplicate-product-conflict[data-product-id='7']") {
                    return {querySelector: name => conflictElements[name]};
                }
                assert.equal(selector, ".product-row[data-product-id='7']");
                return rendered ? {
                    querySelector: name => elements[name],
                } : null;
            },
        },
    });
    vm.runInContext(source, context);
    for (const [total, required, unbasketed, basket, bought] of [
        [2, 2, 2, 0, 0], [3, 3, 3, 0, 0], [4, 3, 1, 2, 1], [0, 0, 0, 0, 0],
    ]) {
        context.updateProductListStatus({
            product_id: 7, list_total_quantity: total,
            list_required_quantity: required,
            list_unbasketed_quantity: unbasketed,
            list_basket_quantity: basket, list_bought_quantity: bought,
            list_removable_item_id: unbasketed ? 42 : null,
        });
        assert.equal(conflictElements['.duplicate-required-quantity'].textContent, required);
        assert.equal(conflictElements['.duplicate-next-quantity'].textContent, required + 1);
        assert.equal(elements['.on-list-quantity'].textContent, total);
        assert.equal(elements['.on-list-unbasketed-quantity'].textContent, unbasketed);
        assert.equal(elements['.on-list-basket-quantity'].textContent, basket);
        assert.equal(elements['.on-list-bought-quantity'].textContent, bought);
        assert.equal(hidden.has('d-none'), total === 0);
        assert.equal(removeButton.disabled, !unbasketed);
        assert.equal(removeButton.dataset.itemId, unbasketed ? 42 : '');
        assert.equal(removeControl.title, unbasketed ? 'Remove' : 'Unavailable');
        assert.equal(removeAttributes['d-none'], total === 0);
    }
    rendered = false;
    context.updateProductListStatus({product_id: 7, list_required_quantity: 3});
    assert.equal(conflictElements['.duplicate-required-quantity'].textContent, 3);
});

test('Products restored from browser history reloads current quantities', () => {
    const template = readFileSync(join(__dirname, 'templates/shopping_list/product_list.html'), 'utf8');
    const source = template.slice(template.indexOf("window.addEventListener('pageshow'"),
        template.indexOf('</script>', template.indexOf("window.addEventListener('pageshow'")));
    let handler, reloads = 0;
    vm.runInNewContext(source, {
        window: {
            addEventListener: (event, callback) => { assert.equal(event, 'pageshow'); handler = callback; },
            location: {reload: () => { reloads++; }},
        },
    });
    handler({persisted: false});
    assert.equal(reloads, 0);
    handler({persisted: true});
    assert.equal(reloads, 1);
});
test('empty category/shop headings are hidden once every row beneath them is hidden', () => {
    const template = readFileSync(join(__dirname, 'templates/base.html'), 'utf8');
    const source = template.slice(
        template.indexOf('function toggleCancelledVisibility'),
        template.indexOf('// Both visibility filters'),
    );

    function makeClassList(initial = []) {
        const set = new Set(initial);
        return {
            contains: name => set.has(name),
            toggle: (name, force) => {
                if (force) { set.add(name); } else { set.delete(name); }
            },
        };
    }

    function makeList(rows) {
        return {
            classList: makeClassList(['hide-cancelled', 'hide-bought']),
            children: rows.map(row => ({
                dataset: row.heading ? {groupHeading: row.heading} : {},
                classList: makeClassList(row.classes || []),
            })),
        };
    }

    let list, toggle, boughtToggle;
    const context = vm.createContext({
        document: {
            getElementById: id => (
                id === 'shopping_list' ? list
                    : id === 'cancelled-toggle' ? toggle
                        : id === 'bought-toggle' ? boughtToggle : null
            ),
        },
    });
    vm.runInContext(source, context);

    // Category A keeps one visible item; Category B's only item is
    // cancelled and hidden by default -> its heading must hide too.
    list = makeList([
        {heading: 'primary'}, {classes: []},
        {heading: 'primary'}, {classes: ['cancelled-list-item']},
    ]);
    context.syncGroupHeadingVisibility();
    assert.equal(list.children[0].classList.contains('d-none'), false);
    assert.equal(list.children[2].classList.contains('d-none'), true);

    // Toggling "Show cancelled items" on must reveal that heading again.
    toggle = {checked: true};
    context.toggleCancelledVisibility();
    assert.equal(list.classList.contains('hide-cancelled'), false);
    assert.equal(list.children[2].classList.contains('d-none'), false);

    // Two-level grouping: an empty sub-heading hides even while its
    // parent heading stays visible because of its other sub-group.
    list = makeList([
        {heading: 'primary'},
        {heading: 'secondary'}, {classes: ['cancelled-list-item']},
        {heading: 'secondary'}, {classes: []},
    ]);
    toggle = {checked: false};
    context.toggleCancelledVisibility();
    assert.equal(list.children[0].classList.contains('d-none'), false);
    assert.equal(list.children[1].classList.contains('d-none'), true);
    assert.equal(list.children[3].classList.contains('d-none'), false);

    list = makeList([
        {heading: 'primary'}, {classes: ['bought-only-list-item']},
        {heading: 'primary'}, {classes: []},
    ]);
    boughtToggle = {checked: false};
    context.toggleBoughtVisibility();
    assert.equal(list.children[0].classList.contains('d-none'), true);
    assert.equal(list.children[2].classList.contains('d-none'), false);
    boughtToggle.checked = true;
    context.toggleBoughtVisibility();
    assert.equal(list.children[0].classList.contains('d-none'), false);
});

test('Bootstrap 5.0.1 components reuse instances and preserve options', () => {
    const context = vm.createContext({});
    vm.runInContext(compatibilitySource(), context);
    for (const name of ['Collapse', 'Modal', 'Toast']) {
        const instances = new Map();
        let constructions = 0;
        class Component {
            static getInstance(element) { return instances.get(element); }
            constructor(element, options) {
                constructions++;
                this.options = options;
                instances.set(element, this);
            }
        }
        const element = {}, options = {toggle: false};
        const first = context.getBootstrapInstance(Component, element, options);
        assert.equal(first.options, options, name);
        assert.equal(context.getBootstrapInstance(Component, element), first, name);
        assert.equal(constructions, 1, name);
    }
    const template = readFileSync(join(__dirname, 'templates/base.html'), 'utf8');
    assert.doesNotMatch(template, /\.getOrCreateInstance\(/);
});

test('bought filter toggles fully bought rows without a separate collapse', () => {
    const template = readFileSync(join(__dirname, 'templates/base.html'), 'utf8');
    const source = template.slice(template.indexOf('// Both visibility filters'),
        template.indexOf('// All quantities, attribution'));
    const events = {};
    const toggle = {checked: true, addEventListener: (name, fn) => { events[name] = fn; }};
    let boughtSyncs = 0, cancelledSyncs = 0;
    let initialize;
    const context = vm.createContext({
        document: {
            getElementById: id => id === 'bought-toggle' ? toggle : null,
            addEventListener: (name, fn) => { initialize = fn; },
        },
        toggleBoughtVisibility: () => { boughtSyncs++; },
        toggleCancelledVisibility: () => { cancelledSyncs++; },
    });
    vm.runInContext(source, context);
    initialize();
    assert.equal(boughtSyncs, 1);
    assert.equal(cancelledSyncs, 1);
    toggle.checked = true;
    events.change();
    assert.equal(boughtSyncs, 2);
    toggle.checked = false;
    events.change();
    assert.equal(boughtSyncs, 3);
    context.document.getElementById = () => null;
    assert.doesNotThrow(initialize);
    assert.equal(template.includes('bought-items-list'), false);
});

test('live product row refresh serializes updates and restores focus by product', async () => {
    const template = readFileSync(join(__dirname, 'templates/base.html'), 'utf8');
    const source = template.slice(
        template.indexOf('let rowRefreshRunning = false;'),
        template.indexOf('let finalUnitId = null;'),
    );
    let fetches = 0, resolveFirst, focuses = 0, headingSyncs = 0;
    const button = {
        dataset: {itemId: '17', basketAction: 'add_to_basket'},
        closest: selector => selector === 'li[data-product-id]'
            ? {dataset: {productId: '9', state: 'ordinary'}} : null,
    };
    const control = {disabled: false, focus: () => { focuses++; }};
    const selectors = [];
    const list = {
        innerHTML: '',
        contains: element => element === button,
        querySelector: selector => {
            selectors.push(selector);
            return selector === '[data-product-id="9"]' ? {
                querySelector: name => name === '[data-basket-action="add_to_basket"]:not(:disabled)'
                    ? control : null,
            } : null;
        },
    };
    const tooltipClasses = new Set();
    const tooltipAttributes = new Map();
    const tooltipTransitions = [];
    const tooltip = {
        title: 'Mark everything in your basket as bought.',
        classList: {toggle: (name, enabled) => {
            tooltipTransitions.push([name, enabled]);
            if (enabled) tooltipClasses.add(name); else tooltipClasses.delete(name);
        }},
        setAttribute: (name, value) => tooltipAttributes.set(name, value),
        removeAttribute: name => tooltipAttributes.delete(name),
    };
    const fields = {
        shopping_list: list, 'bought-count': {}, 'buy-my-basket-btn': {},
        'buy-basket-tooltip': tooltip,
    };
    const response = rows => ({
        ok: true, json: async () => ({
            shopping_list_id: 7, rows_html: rows, bought_count: 1,
            has_basket_items: rows === 'latest', show_completion_suggestion: false,
        }),
    });
    const context = vm.createContext({
        document: {
            activeElement: button, body: {},
            getElementById: id => {
                assert.ok(Object.hasOwn(fields, id), `Unexpected element ${id}`);
                return fields[id];
            },
        },
        currentOpenListId: 7,
        window: {location: {href: 'http://localhost/list/', reload: () => assert.fail('Unexpected reload')}},
        URL, console,
        syncGroupHeadingVisibility: () => { headingSyncs++; },
        fetch: () => {
            fetches++;
            return fetches === 1 ? new Promise(resolve => { resolveFirst = resolve; })
                : Promise.resolve(response('latest'));
        },
    });
    vm.runInContext(source, context);
    const pending = context.refreshShoppingListRows();
    await context.refreshShoppingListRows();
    assert.equal(fetches, 1);
    resolveFirst(response('first'));
    await pending;
    assert.equal(fetches, 2);
    assert.equal(list.innerHTML, 'latest');
    assert.equal(fields['bought-count'].textContent, 1);
    assert.equal(fields['buy-my-basket-btn'].disabled, false);
    assert.deepEqual(tooltipTransitions, [
        ['icon-tooltip', true], ['tooltip-start', true],
        ['icon-tooltip', false], ['tooltip-start', false],
    ]);
    assert.equal(tooltipClasses.size, 0);
    assert.equal(tooltipAttributes.size, 0);
    assert.equal(focuses, 2);
    assert.equal(headingSyncs, 2);
    assert.ok(selectors.includes('[data-product-id="9"]'));
    assert.ok(selectors.every(selector => !selector.includes('data-state')));
});

test('disabled controls, final-unit confirmation and dismissal', async () => {
    const template = readFileSync(join(__dirname, 'templates/base.html'), 'utf8');
    const source = template.slice(template.indexOf('function getBootstrapInstance('),
        template.indexOf('function buyMyBasket()')) + '\n' +
        template.slice(template.indexOf('let finalUnitId = null;'),
            template.indexOf('function showBasketBoughtModal'));
    const handlers = {}, events = {};
    const fields = {'item-id': {value: ''}, 'action-type': {value: ''}};
    const modal = {addEventListener: (name, fn) => { handlers[name] = fn; }};
    const form = {getAttribute: () => '/shopping-list/'};
    const calls = [];
    let shows = 0, refreshes = 0;
    let response = {ok: false, status: 409,
        json: async () => ({confirmation_required: true, item_id: 42})};
    const context = vm.createContext({
        document: {
            getElementById: id => id === 'finalUnitModal' ? modal :
                id === 'confirm-final-unit' ? {
                    addEventListener: (name, fn) => { handlers.confirm = fn; },
                } : id === 'shopping-list-form' ? form : fields[id],
            addEventListener: (name, fn) => { events[name] = fn; },
        },
        bootstrap: {Modal: class {
            static getInstance() { return null; }
            show() { shows++; }
            hide() { handlers['hidden.bs.modal'](); }
        }},
        FormData: class {},
        fetch: () => {
            calls.push([fields['item-id'].value, fields['action-type'].value]);
            return Promise.resolve(response);
        },
        getCSRFToken: () => '',
        refreshShoppingListRows: () => { refreshes++; },
        pendingRowFocus: null,
        openItemDetailsProductId: null,
        console,
        alert: () => assert.fail('Unexpected alert'),
        window: {location: {reload: () => assert.fail('Unexpected reload')}},
    });

    vm.runInContext(source, context);
    const button = {disabled: false, dataset: {itemId: '42', basketAction: 'remove_unit'}};
    const click = target => events.click({target: {
        closest: selector => selector === '[data-basket-action]' ? target : null,
    }});
    const settle = () => new Promise(resolve => setImmediate(resolve));

    click({disabled: true}); // Native disabled button, even if invoked synthetically.
    click(null); // Hover/focus wrapper has no action and cannot submit.
    await settle();
    assert.equal(calls.length, 0);
    click(button);
    await settle();
    assert.equal(calls.length, 1);
    assert.equal(shows, 1);
    handlers['hidden.bs.modal'](); // Close, Escape, backdrop or "Keep item".
    await settle();
    assert.equal(calls.length, 1);
    assert.equal(refreshes, 1);
    handlers.confirm();
    assert.equal(calls.length, 1); // Dismissal clears the pending action.

    button.disabled = false;
    click(button);
    await settle();
    assert.equal(shows, 2);
    response = {ok: true, status: 200};
    handlers.confirm();
    await settle();
    assert.equal(calls.length, 3);
    assert.equal(calls[2][1], 'cancel_final_unit');
    handlers.confirm();
    assert.equal(calls.length, 3); // Rapid repeated confirmation is ignored.

    button.disabled = false;
    click(button);
    await settle();
    assert.equal(calls.length, 4);
    assert.equal(calls[3][1], 'remove_unit');
    assert.equal(shows, 2); // Ordinary quantity reduction does not open a modal.

    for (const action of ['add_unit', 'add_to_basket', 'remove_from_basket']) {
        button.disabled = false;
        button.dataset.basketAction = action;
        click(button);
        await settle();
        assert.deepEqual(calls.at(-1), ['42', action]);
    }
    assert.equal(calls.length, 7);
    assert.equal(shows, 2);
});

test('extra-unit confirmation cancels without mutation and confirms exactly once', async () => {
    const template = readFileSync(join(__dirname, 'templates/base.html'), 'utf8');
    const source = template.slice(template.indexOf('function getBootstrapInstance('),
        template.indexOf('function buyMyBasket()')) + '\n' +
        template.slice(template.indexOf("document.addEventListener('click', function(event) {"),
            template.indexOf('function showBasketBoughtModal')) + '\n' +
        template.slice(template.indexOf('let extraUnitId = null;'),
            template.indexOf('// Updates (or hides) a product catalogue row'));
    const handlers = {}, fields = {'item-id': {value: ''}, 'action-type': {value: ''}};
    const modal = {addEventListener: (name, fn) => { handlers.hidden = fn; }};
    const description = {dataset: {
        singular: 'The required unit of {name} is covered.',
        plural: 'All {count} required units of {name} are covered; increase from {count} to {next}?',
    }};
    const confirm = {dataset: {label: 'Increase to {next} and add'},
        addEventListener: (name, fn) => { handlers.confirm = fn; }};
    let response = {ok: false, status: 409, json: async () => ({
        extra_confirmation_required: true, item_id: 42, required: 3,
        product_name: '<Milk>',
    })};
    const calls = [];
    const context = vm.createContext({
        document: {
            getElementById: id => ({
                'shopping-list-form': {getAttribute: () => '/shopping-list/'},
                'extraUnitModal': modal, 'extraUnitModalDescription': description,
                'confirm-extra-unit': confirm, ...fields,
            })[id],
            addEventListener: (name, fn) => { handlers.click = fn; },
        },
        bootstrap: {Modal: class {
            static getInstance() { return null; }
            show() {}
            hide() { handlers.hidden(); }
        }},
        FormData: class {},
        fetch: () => {
            calls.push([fields['item-id'].value, fields['action-type'].value]);
            return Promise.resolve(response);
        },
        getCSRFToken: () => '',
        refreshShoppingListRows: () => {},
        pendingRowFocus: null,
        console,
        alert: () => assert.fail('Unexpected alert'),
        window: {location: {reload: () => assert.fail('Unexpected reload')}},
    });
    vm.runInContext(source, context);
    const button = {disabled: false, dataset: {itemId: '42', basketAction: 'add_to_basket'}};
    const click = () => handlers.click({target: {
        closest: selector => selector === '[data-basket-action]' ? button : null,
    }});
    const settle = () => new Promise(resolve => setImmediate(resolve));
    click();
    await settle();
    assert.equal(description.textContent, 'All 3 required units of <Milk> are covered; increase from 3 to 4?');
    assert.equal(confirm.textContent, 'Increase to 4 and add');
    handlers.hidden();
    handlers.confirm.call(confirm);
    assert.equal(calls.length, 1);
    button.disabled = false;
    click();
    await settle();
    response = {ok: true, status: 200};
    handlers.confirm.call(confirm);
    handlers.confirm.call(confirm);
    await settle();
    assert.deepEqual(calls, [
        ['42', 'add_to_basket'], ['42', 'add_to_basket'],
        [42, 'confirm_extra_to_basket'],
    ]);
});

test('open item modal refreshes server details and handles removed rows without stealing outside focus', () => {
    const template = readFileSync(join(__dirname, 'templates/base.html'), 'utf8');
    const source = template.slice(
        template.indexOf('let rowRefreshRunning = false;'),
        template.indexOf('async function refreshShoppingListRows()'),
    );
    let focused = '', available = true;
    const oldAction = {dataset: {basketAction: 'remove_unit'}};
    const newAction = {focus: () => { focused = 'action'; }};
    const close = {focus: () => { focused = 'close'; }};
    const confirmation = {hidden: false, contains: element => element === confirmationFocus};
    const confirmationFocus = {};
    const content = {
        dataset: {unavailable: 'Unavailable'}, textContent: '',
        contains: element => element === oldAction,
        replaceChildren: child => { content.rendered = child; },
        querySelector: selector => selector === '[data-basket-action="remove_unit"]:not(:disabled)'
            ? newAction : null,
    };
    const fields = {
        itemDetailsContent: content, itemDetailsModalLabel: {},
        itemDetailsClose: close, itemDetailsFinalConfirmation: confirmation,
    };
    const row = {querySelector: selector => selector === '.item-details-template'
        ? {content: {cloneNode: () => 'updated details'}}
        : {textContent: 'Milk'}};
    const list = {querySelector: () => available ? row : null};
    const context = vm.createContext({
        document: {getElementById: id => fields[id]},
        finalUnitId: 42,
    });
    vm.runInContext(source, context);
    vm.runInContext('openItemDetailsProductId = "9"', context);
    context.refreshItemDetails(list, oldAction);
    assert.equal(content.rendered, 'updated details');
    assert.equal(fields.itemDetailsModalLabel.textContent, 'Milk');
    assert.equal(focused, 'action');
    focused = '';
    context.refreshItemDetails(list, {});
    assert.equal(focused, '');
    available = false;
    context.refreshItemDetails(list, confirmationFocus);
    assert.equal(content.textContent, 'Unavailable');
    assert.equal(confirmation.hidden, true);
    assert.equal(context.finalUnitId, null);
    assert.equal(focused, 'close');
});

test('final-unit confirmation stays inside item modal and cancels or confirms once', () => {
    const template = readFileSync(join(__dirname, 'templates/base.html'), 'utf8');
    const source = template.slice(
        template.indexOf('let finalUnitId = null;'),
        template.indexOf("document.addEventListener('click', function(event) {"),
    );
    const handlers = {}, calls = [];
    const fields = {
        itemDetailsModal: {addEventListener: (name, fn) => { handlers.hidden = fn; }},
        itemDetailsFinalConfirmation: {hidden: true},
        'keep-item-details-unit': {
            addEventListener: (name, fn) => { handlers.keep = fn; }, focus: () => {},
        },
        'confirm-item-details-final-unit': {
            addEventListener: (name, fn) => { handlers.confirm = fn; },
        },
    };
    const context = vm.createContext({
        document: {getElementById: id => fields[id]},
        openItemDetailsProductId: '9',
        refreshShoppingListRows: () => calls.push('refresh'),
        updateForm: (id, action) => calls.push([id, action]),
        submitForm: () => calls.push('submit'),
    });
    vm.runInContext(source, context);
    context.showFinalUnitModal(42);
    assert.equal(fields.itemDetailsFinalConfirmation.hidden, false);
    handlers.keep();
    assert.equal(fields.itemDetailsFinalConfirmation.hidden, true);
    handlers.confirm();
    assert.deepEqual(calls, ['refresh']);
    context.showFinalUnitModal(42);
    handlers.confirm();
    handlers.confirm();
    assert.deepEqual(calls, ['refresh', [42, 'cancel_final_unit'], 'submit']);
});
