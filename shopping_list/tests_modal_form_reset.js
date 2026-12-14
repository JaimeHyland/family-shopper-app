// Run with: node --test shopping_list/tests_modal_form_reset.js
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');

const source = readFileSync(
    join(__dirname, '../static/shopping_list/modal_form_reset.js'), 'utf8'
);

function dialogs(bound) {
    const defaults = {
        shop: {
            name: '', type: '1', notes: '', errors: [], csrf: 'retained-token',
        },
        category: {
            name: '', notes: '', errors: [], csrf: 'retained-token',
        },
    };
    const fields = {};
    const events = {};
    const elements = {};
    const modals = Object.keys(defaults).map(kind => {
        fields[kind] = {
            name: `Submitted ${kind}`, notes: 'Submitted notes',
            errors: bound ? ['Duplicate name'] : [], csrf: 'retained-token',
            ...(kind === 'shop' ? {type: '2'} : {}),
        };
        events[kind] = {};
        elements[`${kind}-form`] = {
            replaceChildren: replacement => { fields[kind] = replacement; },
        };
        elements[`${kind}-defaults`] = {
            content: {
                cloneNode: deep => {
                    assert.equal(deep, true);
                    return structuredClone(defaults[kind]);
                },
            },
        };
        return {
            dataset: {
                resetForm: `${kind}-form`, resetTemplate: `${kind}-defaults`,
            },
            addEventListener: (event, handler) => {
                events[kind][event] = handler;
            },
        };
    });
    vm.runInNewContext(source, {
        document: {
            addEventListener: (event, handler) => {
                assert.equal(event, 'DOMContentLoaded');
                handler();
            },
            querySelectorAll: () => modals,
            getElementById: id => elements[id],
        },
    });
    return {defaults, fields, events};
}

for (const kind of ['shop', 'category']) {
    for (const bound of [false, true]) {
        test(`${kind}: reset ${bound ? 'bound' : 'unsaved'} fields on dismissal`, () => {
            const ui = dialogs(bound);
            const other = kind === 'shop' ? 'category' : 'shop';
            const untouched = structuredClone(ui.fields[other]);
            assert.equal(ui.fields[kind].name, `Submitted ${kind}`);
            assert.equal(ui.fields[kind].errors.length, bound ? 1 : 0);
            ui.events[kind]['hidden.bs.modal']();
            assert.deepEqual(ui.fields[kind], ui.defaults[kind]);
            assert.deepEqual(ui.fields[other], untouched);

            ui.fields[kind].name = 'Another unsaved entry';
            ui.events[kind]['hidden.bs.modal']();
            assert.deepEqual(ui.fields[kind], ui.defaults[kind]);
        });
    }
}
