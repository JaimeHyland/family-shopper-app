document.addEventListener('DOMContentLoaded', function () {
    const element = document.getElementById('notificationModal');
    if (!element) {
        return;
    }
    element.addEventListener('shown.bs.modal', function () {
        element.querySelector('button').focus();
    });
    element.addEventListener('keydown', function (event) {
        if (event.key !== 'Tab') {
            return;
        }
        const controls = element.querySelectorAll('button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])');
        const first = controls[0];
        const last = controls[controls.length - 1];
        if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first.focus();
        }
    });
    element.addEventListener('hidden.bs.modal', function () {
        const target = document.querySelector('main h1, main h2, main h3') || document.querySelector('main');
        const previousTabindex = target.getAttribute('tabindex');
        target.setAttribute('tabindex', '-1');
        // Removing tabindex immediately also removes focus in Chromium.
        target.addEventListener('blur', function () {
            if (previousTabindex === null) {
                target.removeAttribute('tabindex');
            } else {
                target.setAttribute('tabindex', previousTabindex);
            }
        }, {once: true});
        target.focus();
    });
    new bootstrap.Modal(element, {keyboard: true}).show();
});
