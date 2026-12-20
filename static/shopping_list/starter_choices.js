(function () {
    const form = document.querySelector('[data-wizard-choices-form]');
    if (!form) return;

    const skip = document.querySelector('[data-wizard-skip]');
    const skipHelp = document.querySelector('[data-wizard-skip-help]');
    const modalElement = document.getElementById('starter-choices-modal');
    const list = modalElement.querySelector('[data-wizard-choice-list]');
    const confirmButton = modalElement.querySelector('[data-wizard-confirm]');
    const confirmation = form.elements.namedItem('confirm_choices');
    const selectionButtons = Array.from(form.querySelectorAll('[data-wizard-toggle-group]'));
    const destinationButtons = Array.from(form.querySelectorAll('[data-wizard-destination]'));
    let pendingSubmitter = null;
    let confirmed = false;

    function selectedChoices() {
        return Array.from(form.querySelectorAll('input[type="checkbox"][name]:checked:not(:disabled)'));
    }

    function updateSkip() {
        if (skip) {
            skip.disabled = selectedChoices().length > 0;
            skipHelp.hidden = !skip.disabled;
        }
    }

    function toggleChoices(button) {
        const category = button.closest('[data-wizard-category]');
        const choices = Array.from((category || form).querySelectorAll(
            `input[type="checkbox"][name="${button.dataset.wizardToggleGroup}"]:not(:disabled)`
        ));
        return category ? choices : choices.filter(input => input.getClientRects().length > 0 &&
            !['hidden', 'collapse'].includes(getComputedStyle(input).visibility));
    }

    function syncSelection() {
        updateSkip();
        destinationButtons.forEach(button => {
            const destination = form.elements.namedItem(`destination_${button.dataset.wizardDestination}`);
            if (destination.value === '' || destination.value === destination.dataset.starterDestination) {
                const category = form.querySelector(
                    `[name="adopted"][value="${destination.dataset.starterDestination.slice(8)}"]`
                );
                destination.value = category && category.checked ? destination.dataset.starterDestination : '';
            }
            const label = destination.value ? form.dataset.changeCategoryLabel : form.dataset.chooseCategoryLabel;
            if (button.textContent !== label) button.textContent = label;
        });
        selectionButtons.forEach(button => {
            const choices = toggleChoices(button);
            const allSelected = choices.length > 0 && choices.every(input => input.checked);
            if (button.type === 'checkbox') {
                button.checked = allSelected;
                button.indeterminate = !allSelected && choices.some(input => input.checked);
            } else {
                const label = allSelected ? button.dataset.deselectLabel : button.dataset.selectLabel;
                if (button.textContent !== label) button.textContent = label;
            }
            if (button.disabled !== (choices.length === 0)) button.disabled = choices.length === 0;
        });
    }

    selectionButtons.forEach(button => {
        button.addEventListener('click', () => {
            const choices = toggleChoices(button);
            const select = !choices.every(input => input.checked);
            choices.forEach(input => { input.checked = select; });
            form.dispatchEvent(new Event('change', {bubbles: true}));
        });
    });

    function destinationLabel(destination) {
        if (!destination.value || destination.value === 'none:') return form.dataset.noCategoryLabel;
        if (destination.value.startsWith('adopted:')) {
            const category = form.querySelector(
                `[name="adopted"][value="${destination.value.slice(8)}"]`
            );
            if (!category || !category.checked) return form.dataset.noCategoryLabel;
        }
        if (destination.value === 'new:category') {
            return form.elements.namedItem('new_category').value.trim() ||
                destination.selectedOptions[0].textContent.trim();
        }
        return destination.selectedOptions[0].textContent.trim();
    }

    if (destinationButtons.length) {
        const modal = document.getElementById('starter-destination-modal');
        const picker = modal.querySelector('[data-destination-picker]');
        let activeDestination = null;
        let activeButton = null;
        destinationButtons.forEach(button => {
            button.addEventListener('click', () => {
                activeButton = button;
                activeDestination = form.elements.namedItem(`destination_${button.dataset.wizardDestination}`);
                picker.replaceChildren(...Array.from(activeDestination.options, option => option.cloneNode(true)));
                picker.value = activeDestination.value;
                modal.querySelector('[data-destination-product]').textContent = button.dataset.productName;
                getBootstrapInstance(bootstrap.Modal, modal).show();
            });
        });
        modal.querySelector('[data-destination-apply]').addEventListener('click', () => {
            if (!activeDestination) return;
            activeDestination.value = picker.value;
            form.dispatchEvent(new Event('change', {bubbles: true}));
            getBootstrapInstance(bootstrap.Modal, modal).hide();
        });
        modal.addEventListener('hidden.bs.modal', () => {
            activeDestination = null;
            if (activeButton) activeButton.focus();
            activeButton = null;
        });
    }

    function choiceText(input) {
        let text = input.labels[0].textContent.trim();
        if (form.dataset.wizardChoicesForm === 'products' && input.name === 'products') {
            const destination = form.elements.namedItem(`destination_${input.value}`);
            text += ` — ${destinationLabel(destination)}`;
        }
        return text;
    }

    form.addEventListener('change', syncSelection);
    syncSelection();
    if (selectionButtons.length) {
        new MutationObserver(syncSelection).observe(form, {
            subtree: true, childList: true, attributes: true,
            attributeFilter: ['hidden', 'class', 'style', 'disabled', 'checked'],
        });
    }

    form.addEventListener('submit', event => {
        const submitter = event.submitter;
        if (confirmed || !submitter || !['back', 'next'].includes(submitter.value)) return;
        const choices = selectedChoices();
        if (!choices.length) return;

        event.preventDefault();
        list.replaceChildren();
        if (form.dataset.wizardChoicesForm === 'usual') {
            const shop = form.elements.namedItem('shop');
            const item = document.createElement('li');
            item.textContent = `${form.dataset.usualShopLabel}: ${shop.selectedOptions[0].textContent.trim()}`;
            list.appendChild(item);
        }
        choices.forEach(choice => {
            const item = document.createElement('li');
            item.textContent = choiceText(choice);
            list.appendChild(item);
        });
        pendingSubmitter = submitter;
        getBootstrapInstance(bootstrap.Modal, modalElement).show();
    });

    confirmButton.addEventListener('click', () => {
        if (!pendingSubmitter) return;
        const submitter = pendingSubmitter;
        pendingSubmitter = null;
        getBootstrapInstance(bootstrap.Modal, modalElement).hide();
        confirmation.value = '1';
        confirmed = true;
        form.requestSubmit(submitter);
        confirmed = false;
        confirmation.value = '';
    });
})();
