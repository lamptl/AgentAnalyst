/* Shared account connection UI. Provider output is rendered as text, never HTML. */
(() => {
  const trigger = document.getElementById('aiConnectionButton');
  if (!trigger) return;
  const dialog = document.createElement('dialog');
  dialog.className = 'ai-dialog';
  dialog.id = 'aiConnectionDialog';
  dialog.setAttribute('aria-labelledby', 'aiConnectionTitle');
  dialog.innerHTML = `
    <div class="ai-heading"><h2 id="aiConnectionTitle">AI Connection</h2><button type="button" data-ai="close" aria-label="Close AI Connection">Close</button></div>
    <p>Connect an AI account and use it across Scraper and Analyst.</p>
    <div class="ai-row" role="group" aria-label="AI provider">
      <button type="button" data-ai="codex" aria-pressed="true">Codex / ChatGPT</button>
      <button type="button" data-ai="gemini" aria-pressed="false">Gemini / Google</button>
    </div>
    <p role="status" aria-live="polite" data-ai="status">Checking connection...</p>
    <p class="ai-muted" data-ai="primary"></p>
    <p role="alert" data-ai="error" hidden></p>
    <div class="ai-row">
      <button type="button" data-ai="login">Sign in with ChatGPT</button>
      <button type="button" data-ai="refresh">Refresh connection</button>
      <button type="button" data-ai="cancel" hidden>Cancel sign-in</button>
    </div>
    <p data-ai="loginHint" hidden><a data-ai="loginLink" target="_blank" rel="noopener noreferrer">Continue sign-in in your browser</a></p>
    <label for="aiConnectionModel" data-ai="modelLabel">Codex model</label>
    <select id="aiConnectionModel" data-ai="model"><option value="">Automatic (Codex default)</option></select>
    <div class="ai-row">
      <button type="button" class="ai-primary" data-ai="save">Use as primary AI</button>
      <button type="button" data-ai="disable">Disable AI calls</button>
    </div>
    <p class="ai-muted" data-ai="usage">The selected provider manages sign-in credentials on this host. Usage follows your account limits. USD totals exclude account-plan usage. Applying a repair to your project still requires your confirmation.</p>
    <details><summary>Other connections</summary>
      <p class="ai-muted">Gemini uses the official Antigravity CLI with private workbench settings. Antigravity manages Google sign-in in its secure account store. Direct Claude account sign-in for third-party products requires approval from Anthropic.</p>
      <button type="button" data-ai="legacy">Use existing API or local-model configuration</button>
    </details>`;
  document.body.appendChild(dialog);
  const el = name => dialog.querySelector(`[data-ai="${name}"]`);
  let busy = false, snapshot = null, timer = null, refreshing = false;
  let provider = null;
  const providerName = () => provider === 'gemini' ? 'Gemini' : 'Codex';
  const signInName = () => provider === 'gemini' ? 'Google' : 'ChatGPT';
  function error(message) {
    el('error').textContent = message || '';
    el('error').hidden = !message;
  }
  function controls() {
    dialog.setAttribute('aria-busy', String(busy));
    ['login', 'refresh', 'cancel', 'save', 'disable', 'legacy', 'model', 'codex', 'gemini'].forEach(name => { el(name).disabled = busy || refreshing; });
    el('login').disabled ||= !snapshot?.installed || !!snapshot?.pending;
    el('save').disabled ||= !snapshot?.connected || !snapshot?.models?.length || !!snapshot?.pending;
    el('model').disabled ||= !snapshot?.connected;
  }
  async function api(path, body) {
    const response = await fetch('/api/ai/' + path, body === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
    });
    const result = await response.json();
    if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'The connection request could not be completed.');
    return result;
  }
  function showLogin(url) {
    let safe = false;
    try { const parsed = new URL(url); const hosts = provider === 'gemini' ? ['accounts.google.com', 'antigravity.google', 'antigravity.google.com'] : ['auth.openai.com', 'chatgpt.com', 'auth0.openai.com']; safe = parsed.protocol === 'https:' && hosts.includes(parsed.hostname) && !parsed.username && !parsed.password; } catch (_) {}
    el('loginHint').hidden = !safe;
    if (safe) el('loginLink').href = url;
    else el('loginLink').removeAttribute('href');
  }
  function render(data) {
    snapshot = data;
    provider = data.provider || provider || 'codex';
    ['codex', 'gemini'].forEach(name => el(name).setAttribute('aria-pressed', String(provider === name)));
    el('login').textContent = `Sign in with ${signInName()}`;
    el('modelLabel').textContent = `${providerName()} model`;
    el('status').textContent = data.pending ? `Waiting for ${signInName()} sign-in...` : data.connected
      ? `Connected to ${providerName()}${data.plan ? ' (' + data.plan + ')' : ''}.` : data.installed ? `Sign in with ${signInName()} to connect ${providerName()}.` : `${providerName()} CLI is not installed on this host.`;
    const primary = data.primary || {};
    el('primary').textContent = ['codex', 'gemini'].includes(primary.provider) ? `Primary AI: ${primary.provider === 'gemini' ? 'Gemini' : 'Codex'} / ${primary.model || 'Automatic'}`
      : primary.provider === 'none' ? 'AI calls are disabled.' : 'Primary AI: existing API or local-model configuration.';
    error(data.error);
    el('cancel').hidden = !data.pending;
    showLogin(data.login_url);
    el('model').replaceChildren(new Option(`Automatic (${providerName()} default)`, ''));
    (data.models || []).forEach(model => el('model').appendChild(new Option(model.name, model.id)));
    el('model').value = primary.provider === provider ? primary.model || '' : '';
    controls();
    clearTimeout(timer);
    if (data.pending && dialog.open) timer = setTimeout(() => refresh(true), 2000);
  }
  async function refresh(silent = false) {
    if (refreshing || busy) return;
    refreshing = true;
    if (!silent) { busy = true; controls(); error(''); }
    try { render(await api('connection' + (provider ? '?provider=' + provider : ''))); }
    catch (failure) { error(failure.message); clearTimeout(timer); }
    finally { refreshing = false; busy = false; controls(); }
  }
  async function act(action) {
    if (busy || refreshing) return;
    busy = true; controls(); error(''); clearTimeout(timer);
    try { await action(); }
    catch (failure) { error(failure.message); }
    finally { busy = false; controls(); }
  }
  async function choose(selected, model = null) {
    const result = await api('primary', {provider: selected, model});
    snapshot ||= {};
    snapshot.primary = result.primary;
    render(snapshot);
    window.dispatchEvent(new CustomEvent('ai-connection-changed'));
    el('status').textContent = ['codex', 'gemini'].includes(selected) ? `${providerName()} is now the primary AI for Scraper and Analyst.`
      : selected === 'none' ? 'AI calls disabled. Your AI accounts stay signed in on this host.' : 'Existing API or local-model configuration enabled.';
  }
  trigger.addEventListener('click', () => { dialog.showModal(); refresh(); });
  el('close').onclick = () => dialog.close();
  dialog.addEventListener('close', () => { clearTimeout(timer); trigger.focus(); });
  el('refresh').onclick = () => refresh();
  el('login').onclick = () => act(async () => {
    const result = await api('login', {provider});
    snapshot.pending = result.pending; snapshot.login_url = result.url; snapshot.error = null;
    render(snapshot);
    if (!result.pending) setTimeout(() => refresh(), 0);
    // The link remains available when popup blocking prevents opening a new tab.
    if (!el('loginHint').hidden && !result.browser_opened_by_cli) window.open(result.url, '_blank', 'noopener,noreferrer');
  });
  el('cancel').onclick = () => act(async () => { await api('login/cancel', {provider}); snapshot.pending = false; snapshot.login_url = null; render(snapshot); });
  ['codex', 'gemini'].forEach(name => { el(name).onclick = () => { provider = name; refresh(); }; });
  el('save').onclick = () => act(() => choose(provider, el('model').value || null));
  el('disable').onclick = () => act(() => choose('none'));
  el('legacy').onclick = () => act(() => choose('legacy'));
})();
