(function () {
    const state = document.querySelector('[data-duplicate-email-state]');
    const form = state.closest('form');
    const email = form.querySelector('[name="email"]');
    const error = form.querySelector('[data-duplicate-email-error]');
    const submit = form.querySelector('[data-registration-submit]');
    const differentEmail = form.querySelector('[data-use-different-email]');
    const rejected = state.dataset.rejectedEmail.trim().toLowerCase();
    const describedBy = email.getAttribute('aria-describedby');
    const otherDescriptions = describedBy && describedBy.split(/\s+/)
        .filter(id => id !== `${email.id}_error`).join(' ');

    function update() {
        const current = email.value.trim().toLowerCase();
        const duplicate = !current || current === rejected;
        state.hidden = !duplicate;
        error.hidden = !duplicate;
        submit.hidden = duplicate;
        if (duplicate) {
            email.setAttribute('aria-invalid', 'true');
        } else {
            email.removeAttribute('aria-invalid');
        }
        const descriptions = duplicate ? describedBy : otherDescriptions;
        if (descriptions) {
            email.setAttribute('aria-describedby', descriptions);
        } else {
            email.removeAttribute('aria-describedby');
        }
    }

    differentEmail.addEventListener('click', function () {
        email.value = '';
        update();
        email.focus();
    });
    email.addEventListener('input', update);
}());
