document.querySelector('[data-auto-redeem]')?.requestSubmit();
document.addEventListener('click', async event => {
    const button = event.target.closest('[data-copy-invite]');
    if (!button) return;
    const input = document.getElementById(button.dataset.copyInvite);
    try {
        if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(input.value);
        else { input.focus(); input.select(); if (!document.execCommand('copy')) throw new Error('copy unavailable'); }
        button.textContent = 'Скопировано';
    } catch (_) { input.focus(); input.select(); button.textContent = 'Нажмите Ctrl+C'; }
});
