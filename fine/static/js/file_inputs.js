(() => {
    function sync(widget) {
        const checkbox = widget.querySelector('[data-file-clear-checkbox]');
        const button = widget.querySelector('[data-file-clear]');
        if (!checkbox || !button) return;
        button.setAttribute('aria-pressed', String(checkbox.checked));
        button.textContent = checkbox.checked ? 'Отменить очистку' : 'Очистить';
        widget.querySelector('[data-file-clear-status]').textContent = checkbox.checked
            ? 'Изображение будет удалено после сохранения формы.' : '';
    }
    document.addEventListener('click', event => {
        const button = event.target.closest('[data-file-clear]');
        if (!button || button.disabled) return;
        const widget = button.closest('[data-file-widget]');
        const checkbox = widget.querySelector('[data-file-clear-checkbox]');
        if (!checkbox || checkbox.disabled) return;
        checkbox.checked = !checkbox.checked;
        if (checkbox.checked) widget.querySelector('input[type=file]').value = '';
        sync(widget);
    });
    document.addEventListener('change', event => {
        if (!event.target.matches('[data-file-widget] input[type=file]')) return;
        const widget = event.target.closest('[data-file-widget]');
        const checkbox = widget.querySelector('[data-file-clear-checkbox]');
        if (checkbox && event.target.files.length) {
            checkbox.checked = false;
            sync(widget);
        }
    });
    document.addEventListener('reset', event => {
        if (!(event.target instanceof HTMLFormElement)) return;
        setTimeout(() => event.target.querySelectorAll('[data-file-widget]').forEach(sync), 0);
    });
})();
