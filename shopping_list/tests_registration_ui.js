// Run with: node --test shopping_list/tests_registration_ui.js
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');

function setup() {
    const listeners = {};
    const attributes = new Map([
        ['aria-invalid', 'true'],
        ['aria-describedby', 'email-help id_email_error'],
    ]);
    const email = {
        id: 'id_email',
        value: 'Existing@Example.com',
        focused: false,
        addEventListener: (type, callback) => { listeners[type] = callback; },
        getAttribute: name => attributes.get(name) || null,
        setAttribute: (name, value) => attributes.set(name, value),
        removeAttribute: name => attributes.delete(name),
        focus() { this.focused = true; },
    };
    const error = {hidden: false};
    const submit = {hidden: true};
    const button = {
        addEventListener: (type, callback) => { listeners[type] = callback; },
    };
    const form = {
        querySelector: selector => ({
            '[name="email"]': email,
            '[data-duplicate-email-error]': error,
            '[data-registration-submit]': submit,
            '[data-use-different-email]': button,
        })[selector],
    };
    const state = {
        hidden: false,
        dataset: {rejectedEmail: 'Existing@Example.com'},
        closest: () => form,
    };
    const source = readFileSync(
        join(__dirname, '..', 'static', 'shopping_list', 'registration_duplicate_email.js'), 'utf8',
    );
    vm.runInNewContext(source, {
        document: {querySelector: () => state},
    });
    return {email, error, submit, state, listeners, attributes};
}

test('choosing a different email clears and focuses only the email field', () => {
    const {email, error, submit, state, listeners} = setup();
    listeners.click();
    assert.equal(email.value, '');
    assert.equal(email.focused, true);
    assert.equal(state.hidden, false);
    assert.equal(error.hidden, false);
    assert.equal(submit.hidden, true);
});

test('editing changes the duplicate state and restores it for the rejected email', () => {
    const {email, error, submit, state, listeners, attributes} = setup();
    email.value = 'other@example.com';
    listeners.input();
    assert.equal(state.hidden, true);
    assert.equal(error.hidden, true);
    assert.equal(submit.hidden, false);
    assert.equal(attributes.has('aria-invalid'), false);
    assert.equal(attributes.get('aria-describedby'), 'email-help');
    email.value = '  EXISTING@example.com  ';
    listeners.input();
    assert.equal(state.hidden, false);
    assert.equal(error.hidden, false);
    assert.equal(submit.hidden, true);
    assert.equal(attributes.get('aria-invalid'), 'true');
    assert.equal(attributes.get('aria-describedby'), 'email-help id_email_error');
});
