(function () {
    const actions = document.querySelector('.shopping-list-fixed-actions');
    function updateActionsHeight() {
        document.documentElement.style.setProperty('--shopping-list-actions-height', `${actions.offsetHeight}px`);
    }
    updateActionsHeight();
    if ('ResizeObserver' in window) {
        new ResizeObserver(updateActionsHeight).observe(actions, {box: 'border-box'});
    } else {
        window.addEventListener('resize', updateActionsHeight);
    }
})();
