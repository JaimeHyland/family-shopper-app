const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const events = {};
let ready;
let focused;
let shown = false;
let options;
let blur;
const attributes = new Map();
const button = {focus: () => { focused = 'ok'; }};
const target = {
    getAttribute: name => attributes.get(name) ?? null,
    setAttribute: (name, value) => attributes.set(name, value),
    removeAttribute: name => attributes.delete(name),
    addEventListener: (name, callback) => {
        assert.equal(name, 'blur');
        blur = callback;
    },
    focus: () => { focused = 'page'; },
};
const element = {
    addEventListener: (name, callback) => { events[name] = callback; },
    querySelector: () => button,
    querySelectorAll: () => [button],
};
vm.runInNewContext(fs.readFileSync(
    path.join(__dirname, '..', 'static', 'shopping_list', 'notification_modal.js'),
    'utf8',
), {
    document: {
        activeElement: button,
        addEventListener: (_, callback) => { ready = callback; },
        getElementById: () => element,
        querySelector: () => target,
    },
    bootstrap: {
        Modal: function (modal, config) {
            assert.equal(modal, element);
            options = config;
            this.show = () => { shown = true; };
        },
    },
});
ready();
assert.equal(shown, true);
assert.equal(options.keyboard, true);
events['shown.bs.modal']();
assert.equal(focused, 'ok');
for (const shiftKey of [false, true]) {
    let prevented = false;
    events.keydown({key: 'Tab', shiftKey, preventDefault: () => { prevented = true; }});
    assert.equal(prevented, true);
    assert.equal(focused, 'ok');
}
events['hidden.bs.modal']();
assert.equal(focused, 'page');
assert.equal(attributes.get('tabindex'), '-1');
blur();
assert.equal(attributes.has('tabindex'), false);
attributes.set('tabindex', '0');
events['hidden.bs.modal']();
blur();
assert.equal(attributes.get('tabindex'), '0');
console.log('Notification modal lifecycle, Tab boundaries and focus checks passed.');
