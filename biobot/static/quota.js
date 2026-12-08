// Show the active key's BioBot allowance without querying or exposing API credentials.
(() => {
  const label = document.getElementById('account-quota');
  if (!label) return;
  let pending = null, timer;
  function render(status) {
    label.hidden = false;
    label.classList.toggle('is-empty', status.remaining === 0);
    const scope = status.personal_key ? 'Personal' : 'Shared';
    if (status.remaining === null) {
      label.textContent = status.personal_key ? 'Personal quota: Unlimited' : 'Quota: Unlimited';
      label.title = `Your ${scope.toLowerCase()} daily allowance is unlimited.`;
    } else {
      const usd = value => '$' + Number(value).toLocaleString('en-US', {minimumFractionDigits:2, maximumFractionDigits:6});
      label.textContent = `${usd(status.remaining)} left today`;
      label.title = `${scope} API quota · ${usd(status.spent)} used or reserved${status.credit ? ` · ${usd(status.credit)} extra credit` : ''}. Resets at 00:00 UTC.`;
    }
  }
  function refresh() {
    if (document.hidden) return Promise.resolve();
    if (pending) return pending;
    clearTimeout(timer);
    pending = (async () => {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 10000);
      try {
        const response = await fetch('/user/quota', {cache:'no-store', signal:controller.signal});
        if (response.status === 401 || response.status === 403) {label.hidden = true; return;}
        if (!response.ok) throw Error('Quota unavailable');
        render(await response.json());
      } catch (_) {
        label.hidden = false;
        label.textContent = 'Quota unavailable';
        label.title = 'Could not refresh the remaining allowance. It will update automatically when the connection returns.';
        label.classList.toggle('is-empty', false);
      } finally {
        clearTimeout(timeout);
        pending = null;
        timer = setTimeout(refresh, 30000);
      }
    })();
    return pending;
  }
  window.refreshUserQuota = refresh;
  window.addEventListener('focus', refresh);
  document.addEventListener('visibilitychange', refresh);
  refresh();
})();
