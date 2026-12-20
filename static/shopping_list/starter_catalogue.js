(function () {
    const root = document.querySelector('[data-catalogue-wizard]');
    if (!root) return;
    const config = JSON.parse(document.getElementById('starter-catalogue-config').textContent);
    const form = root.querySelector('form');
    const step = root.dataset.step;
    const key = `starter-catalogue:${config.urls.categories}`;
    const departureKey = `${key}:departed`;
    const saved = JSON.parse(sessionStorage.getItem(key) || 'null');
    const navigationType = performance.getEntriesByType('navigation')[0]?.type;
    let state = saved || {seed: config.draft.seed?.[0], forms: {}, dirty: false};
    let safeNavigation = false;
    let nativeExit = false;
    let pendingConfirmation = null;
    let activeRow = null;
    const confirmation = document.getElementById('starter-catalogue-confirm');
    const destinationModal = document.getElementById('starter-destination-modal');
    const picker = document.getElementById('starter-destination-picker');
    const rows = form ? Array.from(form.querySelectorAll('[data-product-id]')) : [];
    const groups = form ? Array.from(form.querySelectorAll('[data-product-group]')) : [];
    const customList = root.querySelector('[data-custom-category-list]');

    function persist() {
        sessionStorage.setItem(key, JSON.stringify(state));
    }

    function showError(error) {
        console.error(error);
        let alert = root.querySelector('[data-draft-error]');
        if (!alert) {
            alert = document.createElement('p');
            alert.className = 'alert alert-danger';
            alert.setAttribute('role', 'alert');
            root.prepend(alert);
        }
        alert.textContent = config.labels.draft_error;
        alert.hidden = false;
    }

    async function discard() {
        const body = new FormData();
        body.set('action', 'discard');
        body.set('csrfmiddlewaretoken', config.csrf);
        const response = await fetch(config.urls.categories, {method: 'POST', body});
        if (!response.ok) throw new Error(`Draft discard failed (${response.status})`);
        state.dirty = false;
        sessionStorage.removeItem(key);
        localStorage.removeItem(departureKey);
        safeNavigation = true;
    }

    function confirm(message, callback) {
        pendingConfirmation = callback;
        confirmation.querySelector('[data-confirm-message]').textContent = message;
        getBootstrapInstance(bootstrap.Modal, confirmation).show();
    }

    confirmation.querySelector('[data-confirm-continue]').addEventListener('click', async () => {
        const callback = pendingConfirmation;
        pendingConfirmation = null;
        getBootstrapInstance(bootstrap.Modal, confirmation).hide();
        if (callback) {
            try {
                await callback();
            } catch (error) {
                showError(error);
            }
        }
    });
    confirmation.addEventListener('hidden.bs.modal', () => { pendingConfirmation = null; });

    const returningAfterExit = saved?.departed && navigationType !== 'reload' &&
        !(navigationType === 'back_forward' && saved.lastPath !== location.pathname);
    if (returningAfterExit || (!saved && localStorage.getItem(departureKey))) {
        discard().then(() => location.replace(config.urls.categories)).catch(showError);
        return;
    }
    if ((state.completing && !config.hasDraft) ||
        (config.draft.seed && state.seed !== config.draft.seed[0])) {
        state = {seed: config.draft.seed?.[0], forms: {}, dirty: false};
    }
    state.departed = false;
    localStorage.removeItem(departureKey);
    state.completing = false;
    state.lastPath = location.pathname;

    function eligible(scope, name, visibleOnly = false) {
        const selector = `input[name="${name}"]:not(:disabled)` +
            (name === 'adopted' ? ', input[name="custom_selected"]:not(:disabled)' : '');
        return Array.from(scope.querySelectorAll(selector))
            .filter(input => !visibleOnly || (input.getClientRects().length > 0 &&
                !['hidden', 'collapse'].includes(getComputedStyle(input).visibility)));
    }

    function syncToggle(control, choices) {
        const all = choices.length > 0 && choices.every(input => input.checked);
        let group = control.hasAttribute('data-toggle-products') ? 'products_category' :
            (control.dataset.togglePage === 'adopted' ? 'categories_page' : 'products_page');
        if (group === 'products_category' && !control.closest('[data-product-group]').dataset.productGroup) {
            group = 'products_no_category';
        }
        const text = config.labels[`${all ? 'deselect' : 'select'}_${group}`];
        if (control.textContent !== text) control.textContent = text;
        control.setAttribute('aria-pressed', String(all));
        if (control.disabled !== (choices.length === 0)) control.disabled = choices.length === 0;
    }

    function sync() {
        if (customList) {
            form.elements.namedItem('custom_categories').value = Array.from(
                customList.querySelectorAll('input:checked'), input => input.value,
            ).join('\n');
        }
        for (const row of rows) {
            const checked = row.querySelector('[name="products"]').checked;
            const destination = row.querySelector('select');
            const button = row.querySelector('[data-destination-button]');
            row.classList.toggle('text-muted', !checked);
            if (button.disabled === checked) button.disabled = !checked;
            const text = config.labels[destination.value ? 'change_category' : 'choose_category'];
            if (button.textContent !== text) button.textContent = text;
        }
        for (const group of groups) {
            const choices = eligible(group, 'products');
            syncToggle(group.querySelector('[data-toggle-products]'), choices);
            const clear = group.querySelector('[data-clear-products]');
            const disabled = !choices.some(input => input.checked);
            if (clear.disabled !== disabled) clear.disabled = disabled;
        }
        form?.querySelectorAll('[data-toggle-page]').forEach(control => {
            syncToggle(control, eligible(form, control.dataset.togglePage, true));
        });
    }

    function regroup(row) {
        const value = row.querySelector('select').value;
        const target = groups.find(group => group.dataset.productGroup === value)
            .querySelector('[data-product-list]');
        if (row.parentElement !== target) {
            const next = Array.from(target.children).find(other =>
                Number(other.dataset.productId) > Number(row.dataset.productId));
            target.insertBefore(row, next || null);
        }
    }

    if (form && state.forms[step]) {
        for (const [name, values] of Object.entries(state.forms[step])) {
            for (const input of Array.from(form.elements).filter(input => input.name === name)) {
                if (input.type === 'checkbox') input.checked = values.includes(input.value);
                else if (input.tagName === 'SELECT') {
                    input.value = values[0];
                    if (input.selectedIndex < 0) input.value = '';
                } else input.value = values[0];
            }
        }
        rows.forEach(regroup);
    }

    function renderCustomCategories() {
        const names = form.elements.namedItem('custom_category_names').value.split('\n').filter(Boolean);
        const selected = form.elements.namedItem('custom_categories').value.split('\n');
        customList.replaceChildren();
        names.forEach((name, index) => {
            const row = document.createElement('div');
            row.className = 'form-check mb-2';
            const checkbox = document.createElement('input');
            checkbox.type = 'checkbox';
            checkbox.className = 'form-check-input';
            checkbox.name = 'custom_selected';
            checkbox.value = name;
            checkbox.id = `custom-category-${index}`;
            checkbox.checked = selected.includes(name);
            const label = document.createElement('label');
            label.className = 'form-check-label';
            label.htmlFor = checkbox.id;
            label.textContent = name;
            row.append(checkbox, label);
            customList.appendChild(row);
        });
        const section = root.querySelector('[data-custom-category-section]');
        if (section.hidden !== (names.length === 0)) section.hidden = names.length === 0;
        const heading = root.querySelector('[data-custom-category-heading]');
        heading.textContent = config.labels[names.length ? 'another_custom_category' : 'custom_categories'];
    }

    if (customList) {
        if (state.forms[step] && !('custom_category_names' in state.forms[step])) {
            form.elements.namedItem('custom_category_names').value =
                form.elements.namedItem('custom_categories').value;
        }
        renderCustomCategories();
    }

    function snapshot() {
        if (form) {
            const fields = {};
            for (const input of Array.from(form.elements)) {
                if (!input.name || ['csrfmiddlewaretoken', 'action', 'confirm_choices'].includes(input.name)) continue;
                if (!(input.name in fields)) fields[input.name] = [];
                if (input.type !== 'checkbox' || input.checked) fields[input.name].push(input.value);
            }
            state.forms[step] = fields;
        }
        const categories = state.forms.categories || config.draft;
        const products = state.forms.products || config.draft;
        state.dirty = Boolean(categories.adopted?.length || categories.custom_categories?.[0]?.trim() ||
            categories.custom_category_names?.[0]?.trim() || categories.custom_category_name?.[0]?.trim() ||
            products.products?.length);
        persist();
    }

    if (form) {
        if (customList) {
            const input = form.elements.namedItem('custom_category_name');
            const error = document.getElementById('custom-category-error');
            function clearCustomError() {
                input.removeAttribute('aria-invalid');
                error.hidden = true;
            }
            function createCustomCategory() {
                const name = input.value.trim();
                const names = form.elements.namedItem('custom_category_names');
                const existing = names.value.split('\n').filter(Boolean).concat(
                    eligible(form, 'adopted').filter(choice => choice.name === 'adopted' && choice.checked)
                        .map(choice => choice.labels[0].textContent.trim()),
                );
                if (!name || name.length > 50 ||
                    existing.some(value => value.toLowerCase() === name.toLowerCase())) {
                    error.textContent = config.labels.invalid_custom_category;
                    error.hidden = false;
                    input.setAttribute('aria-invalid', 'true');
                    input.focus();
                    return;
                }
                clearCustomError();
                names.value = [...names.value.split('\n').filter(Boolean), name].join('\n');
                const selected = form.elements.namedItem('custom_categories');
                selected.value = [...selected.value.split('\n').filter(Boolean), name].join('\n');
                input.value = '';
                renderCustomCategories();
                sync();
                snapshot();
                input.focus();
            }
            root.querySelector('[data-create-custom-category]').addEventListener('click', createCustomCategory);
            input.addEventListener('input', clearCustomError);
            input.addEventListener('keydown', event => {
                if (event.key === 'Enter') {
                    event.preventDefault();
                    createCustomCategory();
                }
            });
        }
        form.addEventListener('change', () => {
            sync();
            snapshot();
        });
        form.querySelectorAll('[data-toggle-products], [data-clear-products]').forEach(control => {
            control.addEventListener('click', () => {
                const choices = eligible(control.closest('[data-product-group]'), 'products');
                const select = control.hasAttribute('data-toggle-products') &&
                    !choices.every(input => input.checked);
                choices.forEach(input => { input.checked = select; });
                sync();
                snapshot();
            });
        });
        form.addEventListener('input', snapshot);
        form.querySelectorAll('[data-toggle-page]').forEach(control => {
            control.addEventListener('click', () => {
                const choices = eligible(form, control.dataset.togglePage, true);
                const select = !choices.every(input => input.checked);
                choices.forEach(input => { input.checked = select; });
                sync();
                snapshot();
            });
        });
        form.addEventListener('submit', event => {
            const submitter = event.submitter;
            if (!submitter) return;
            snapshot();
            if (submitter.dataset.confirm && form.elements.namedItem('confirm_choices').value !== '1') {
                event.preventDefault();
                confirm(submitter.dataset.confirm, () => {
                    form.elements.namedItem('confirm_choices').value = '1';
                    form.requestSubmit(submitter);
                });
                return;
            }
            if (step === 'categories' && form.elements.namedItem('seed').value !== state.seed) {
                event.preventDefault();
                confirm(config.labels.dataset_change, () => {
                    state = {seed: form.elements.namedItem('seed').value, forms: {}, dirty: false};
                    safeNavigation = true;
                    persist();
                    form.requestSubmit(form.querySelector('[value="dataset"]'));
                });
                return;
            }
            state.completing = ['finish', 'skip_products'].includes(submitter.value);
            safeNavigation = true;
            persist();
        });
        new MutationObserver(sync).observe(form, {
            subtree: true, childList: true, attributes: true,
            attributeFilter: ['hidden', 'class', 'style', 'disabled'],
        });
    }

    if (destinationModal) {
        root.addEventListener('click', event => {
            const button = event.target.closest('[data-destination-button]');
            if (!button || button.disabled) return;
            activeRow = button.closest('[data-product-id]');
            const select = activeRow.querySelector('select');
            picker.replaceChildren(...Array.from(select.options, option => option.cloneNode(true)));
            picker.value = select.value;
            if (!select.value) picker.selectedIndex = -1;
            destinationModal.querySelector('[data-destination-product]').textContent =
                activeRow.querySelector('label').textContent;
            getBootstrapInstance(bootstrap.Modal, destinationModal).show();
        });
        destinationModal.querySelector('[data-destination-apply]').addEventListener('click', () => {
            if (!activeRow || picker.selectedIndex < 0) return;
            activeRow.querySelector('select').value = picker.value;
            regroup(activeRow);
            sync();
            snapshot();
            getBootstrapInstance(bootstrap.Modal, destinationModal).hide();
        });
        destinationModal.addEventListener('hidden.bs.modal', () => {
            activeRow?.querySelector('[data-destination-button]').focus();
            activeRow = null;
        });
    }

    document.addEventListener('click', event => {
        const link = event.target.closest('a[href]');
        if (!link || link.target === '_blank' || event.ctrlKey || event.metaKey || event.shiftKey) return;
        const target = new URL(link.href, location.href);
        if (target.origin === location.origin && Object.values(config.urls).includes(target.pathname)) {
            safeNavigation = true;
            return;
        }
        if (target.pathname === location.pathname && target.origin === location.origin) return;
        if (!state.dirty) return;
        event.preventDefault();
        confirm(config.labels.unsaved_exit, async () => {
            await discard();
            location.assign(link.href);
        });
    });
    document.addEventListener('submit', event => {
        if (event.target === form || safeNavigation || !state.dirty) return;
        event.preventDefault();
        const otherForm = event.target;
        const submitter = event.submitter;
        confirm(config.labels.unsaved_exit, async () => {
            await discard();
            otherForm.requestSubmit(submitter);
        });
    });
    window.navigation?.addEventListener('navigate', event => {
        const target = new URL(event.destination.url);
        if (target.origin === location.origin && Object.values(config.urls).includes(target.pathname)) {
            safeNavigation = true;
            nativeExit = false;
        } else if (!state.completing) {
            safeNavigation = false;
            nativeExit = true;
        }
    });
    window.addEventListener('beforeunload', event => {
        if (!state.dirty || safeNavigation) return;
        event.preventDefault();
        event.returnValue = '';
    });
    window.addEventListener('pagehide', () => {
        if (safeNavigation || !state.dirty) return;
        state.departed = true;
        persist();
        // Only a discard marker survives a closed tab, never the draft's contents.
        localStorage.setItem(departureKey, '1');
        if (nativeExit) {
            const body = new FormData();
            body.set('action', 'discard');
            body.set('csrfmiddlewaretoken', config.csrf);
            if (!navigator.sendBeacon(config.urls.categories, body)) {
                console.warn('Draft discard could not be sent; the next wizard entry will discard it.');
            }
        }
    });
    window.addEventListener('pageshow', event => {
        if (!event.persisted) return;
        safeNavigation = true;
        const current = JSON.parse(sessionStorage.getItem(key) || 'null');
        if (current?.departed) {
            discard().then(() => location.replace(config.urls.categories)).catch(showError);
        } else location.reload();
    });
    sync();
    snapshot();
})();
