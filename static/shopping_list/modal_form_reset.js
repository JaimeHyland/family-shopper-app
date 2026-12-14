document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('[data-reset-form]').forEach(function (modal) {
        const form = document.getElementById(modal.dataset.resetForm);
        const defaults = document.getElementById(modal.dataset.resetTemplate);
        modal.addEventListener('hidden.bs.modal', function () {
            form.replaceChildren(defaults.content.cloneNode(true));
        });
    });
});
