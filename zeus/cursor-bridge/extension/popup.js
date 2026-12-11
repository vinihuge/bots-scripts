const status = document.getElementById('status');
document.getElementById('pair').addEventListener('click', async () => {
  const label = document.getElementById('label').value;
  const code = document.getElementById('code').value;
  if (!document.getElementById('confirm').checked || !label || !code) {
    status.textContent = 'Confirm profile, account, label and code first.'; return;
  }
  document.getElementById('code').value = '';
  try { status.textContent = await chrome.runtime.sendMessage({op: 'pair', label, code}); }
  catch (_) { status.textContent = 'Bridge unavailable'; }
});
document.getElementById('refresh').addEventListener('click', async () => {
  try { status.textContent = await chrome.runtime.sendMessage({op: 'refresh'}); }
  catch (_) { status.textContent = 'Bridge unavailable'; }
});
document.getElementById('unpair').addEventListener('click', async () => {
  try { status.textContent = await chrome.runtime.sendMessage({op: 'unpair'}); }
  catch (_) { status.textContent = 'Bridge unavailable'; }
});
