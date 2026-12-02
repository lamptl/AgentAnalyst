/* Layout and interaction shared by collection and analysis. Task data stays in the host form. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const analyst = !!$('analystForm');
  const form = $(analyst ? 'analystForm' : 'crawlForm');
  if (!form) return;
  document.body.dataset.reportReady ||= 'false';
  const t = text => window.WorkbenchLocale?.t(text) || text;
  const main = document.querySelector('main');
  const controls = form.parentElement;
  const output = main.querySelector('section:last-child');
  const submit = $(analyst ? 'runBtn' : 'submitBtn');
  const defaultSubmit = analyst ? 'Run analysis' : 'Start scraping';
  const sourceTabs = $('inputSourceTabs');

  function details(title, id, nodes) {
    const element = document.createElement('details');
    element.className = 'settings-details';
    element.id = id;
    element.innerHTML = `<summary><span></span></summary><div class="settings-body"></div>`;
    element.querySelector('summary span').textContent = title;
    nodes.filter(Boolean).forEach(node => element.lastElementChild.append(node));
    return element;
  }
  function reveal(element) {
    if (!element) return;
    let ancestor = element.parentElement;
    while (ancestor) {
      if (ancestor.tagName === 'DETAILS') ancestor.open = true;
      ancestor = ancestor.parentElement;
    }
    if (element.closest('#paneScraperOut')) document.querySelector('[data-input-tab="paneScraperOut"]')?.click();
    element.scrollIntoView({block: 'center', behavior: 'instant'});
    element.focus({preventScroll: true});
  }
  const notice = document.createElement('div');
  notice.id = 'formNotice';
  notice.className = 'form-notice';
  notice.setAttribute('role', 'alert');
  notice.setAttribute('tabindex', '-1');
  notice.hidden = true;
  function clearError() {
    notice.hidden = true;
    form.querySelectorAll('[aria-invalid="true"]').forEach(element => element.removeAttribute('aria-invalid'));
  }
  function showError(message, field) {
    const element = typeof field === 'string' ? $(field) : field;
    const modal = element?.closest('.workbench-modal');
    let target = notice;
    if (modal) {
      target = modal.querySelector('[data-modal-notice]');
      if (!target) {
        target = document.createElement('div'); target.dataset.modalNotice = ''; target.className = 'form-notice';
        target.id = modal.id + 'Notice'; target.setAttribute('role', 'alert'); modal.firstElementChild.prepend(target);
      }
    }
    target.textContent = t(message); target.hidden = false;
    if (field) {
      element?.setAttribute('aria-invalid', 'true');
      element?.setAttribute('aria-describedby', target.id);
      reveal(element);
    } else reveal(notice);
  }
  function validUrls(text) {
    const urls = text.split('\n').map(value => value.trim()).filter(Boolean);
    return urls.length && urls.every(value => {
      try { return ['http:', 'https:'].includes(new URL(value).protocol); } catch (_) { return false; }
    });
  }
  window.WorkbenchUI = {t, showError, clearError, reveal, validUrls,
    confirm: message => window.confirm(t(message)), alert: message => window.alert(t(message))};
  main.id = 'mainContent';
  main.classList.add('workbench-layout');
  controls.classList.add('workbench-controls');
  output.classList.add('workbench-output');
  const skip = document.createElement('a');
  skip.href = '#mainContent'; skip.className = 'skip-link'; skip.textContent = 'Skip to workspace';
  document.body.prepend(skip);

  const header = document.querySelector('[data-ai-header]');
  const brand = document.createElement('span'); brand.className = 'workspace-brand'; brand.textContent = 'Agent Workspace';
  header.querySelector('h1').replaceWith(brand);
  const nav = document.createElement('nav');
  nav.className = 'workspace-nav'; nav.setAttribute('aria-label', 'Workspace');
  nav.innerHTML = `<a href="http://127.0.0.1:8000" ${!analyst ? 'aria-current="page"' : ''}>Collect data</a>
    <a href="http://127.0.0.1:8001" ${analyst ? 'aria-current="page"' : ''}>Analyze data</a>`;
  const collectionAddress = new URL('/', location.href); collectionAddress.port = '8000';
  const analysisAddress = new URL('/', location.href); analysisAddress.port = '8001';
  nav.firstElementChild.href = collectionAddress.href; nav.lastElementChild.href = analysisAddress.href;
  header.firstElementChild.append(nav);
  const language = document.createElement('div');
  language.className = 'workspace-language'; language.setAttribute('role', 'group'); language.setAttribute('aria-label', 'Language');
  language.innerHTML = '<button type="button" data-language="en" aria-label="English">EN</button><button type="button" data-language="vi" aria-label="Tiếng Việt">VI</button>';
  header.lastElementChild.append(language);
  language.addEventListener('click', event => {
    const button = event.target.closest('[data-language]');
    if (button) window.WorkbenchLocale.set(button.dataset.language);
  });
  const intro = document.createElement('section');
  intro.className = 'workbench-intro';
  intro.innerHTML = `<div><div class="eyebrow">${analyst ? 'Analysis workspace' : 'Collection workspace'}</div>
    <h1>${analyst ? 'A clear question. A useful report.' : 'From website to usable data.'}</h1>
    <p>${analyst ? 'Choose your data, tell us what you need, and bring the findings together.' : 'Add a website and describe what you want to collect. We will take it from there.'}</p></div>
    <ol class="workspace-flow" aria-label="How it works"><li><span>1</span> Choose data</li><li><span>2</span> Describe the task</li><li><span>3</span> Review results</li></ol>`;
  main.prepend(intro);

  const runActions = document.createElement('div');
  runActions.className = 'run-actions';
  submit.before(runActions);
  runActions.append(notice, submit, $('stopJobBtn'));
  const runHelp = document.createElement('p');
  runHelp.textContent = 'You can stop the task at any time.';
  runActions.append(runHelp);
  const storage = $('clearStorageBtn').parentElement;
  const storageDetails = details('Storage and saved sessions', 'storageSettings', []);
  storage.before(storageDetails);
  storageDetails.lastElementChild.append(storage);
  storage.className = '';
  storageDetails.classList.add('storage-settings');
  if (analyst) storage.firstElementChild?.matches('div') && storage.firstElementChild.remove();

  if (analyst) {
    const sourceSection = sourceTabs.parentElement;
    const goalSection = $('goal').parentElement.parentElement;
    const toolsSection = $('skillsGrid').parentElement;
    sourceSection.querySelector('h2').textContent = '1. Choose your data';
    const questionLabel = goalSection.querySelector('h2');
    questionLabel.textContent = '2. What would you like to find out?';
    questionLabel.id = 'analysisQuestionLabel';
    $('goal').setAttribute('aria-labelledby', questionLabel.id);
    if ($('goal').value === 'Analyze trends, create charts, assess data quality, and recommend actionable improvements.') $('goal').value = '';
    $('goal').placeholder = 'Describe your question, the date range, and the results you want.';
    sourceSection.after(goalSection);
    const advanced = details('More settings', 'analysisAdvanced', [
      $('refProjectPath').closest('.grid'), $('modeGroup')
    ]);
    runActions.before(advanced);
    // The scenario field is kept outside collapsed settings when selected.
    toolsSection.after($('scenarioOptions'));
    const toolsHeading = toolsSection.querySelector('h2');
    toolsHeading.childNodes[0].textContent = '3. Choose your results ';
    const toolDetails = details('Customize analysis tools', 'analysisTools', []);
    const toolsHeader = toolsHeading.parentElement.parentElement;
    const presets = $('useCasePresets');
    toolDetails.lastElementChild.append(toolsHeader.lastElementChild, $('skillsGrid'), $('repairOptions'));
    toolsHeader.after(presets);
    presets.after(toolDetails);
    const toolsHelp = toolsSection.querySelector('p');
    if (toolsHelp) toolsHelp.textContent = 'Start with a report and charts, or choose a preset below.';
    const summary = document.createElement('p'); summary.className = 'skill-selection-summary'; summary.id = 'selectionSummary';
    toolDetails.before(summary);
    const syncSelection = () => {
      const count = $('skillsGrid').querySelectorAll('[data-selected="true"]').length;
      summary.textContent = t('{count} analysis tools selected.').replace('{count}', count);
    };
    new MutationObserver(syncSelection).observe($('skillsGrid'), {childList: true});
    window.addEventListener('workbench-language-changed', syncSelection);
    syncSelection();
    sourceTabs.querySelector('[data-input-tab="paneScraperOut"]').textContent = 'Saved data';
    sourceTabs.querySelector('[data-input-tab="paneScrapeConfig"]').textContent = 'Website';
    sourceTabs.querySelector('[data-input-tab="paneBrowserExternal"]').textContent = 'Upload a file';
    sourceTabs.prepend(sourceTabs.querySelector('[data-input-tab="paneScrapeConfig"]'));
    const quick = document.createElement('div'); quick.className = 'quick-source';
    quick.innerHTML = '<label for="quickSourceUrl">Website link</label><input id="quickSourceUrl" type="text" inputmode="url" class="input-field" placeholder="https://example.com/results"/><p class="section-help">Add a website directly, or open collection settings for more control.</p><button type="button" id="addQuickSourceBtn" class="input-field px-3 py-2 text-sky-300">Add website</button><p id="quickSourceStatus" role="status" class="section-help"></p>';
    $('paneScrapeConfig').prepend(quick);
    const collectionHeader = quick.nextElementSibling;
    const quickActions = document.createElement('div'); quickActions.className = 'quick-source-actions';
    quick.querySelector('#quickSourceStatus').before(quickActions);
    quickActions.append($('addQuickSourceBtn'), $('addScrapeTaskBtn'));
    $('addScrapeTaskBtn').textContent = 'Collection settings';
    collectionHeader.remove();
    $('scrapeTasksContainer').hidden = !configuredScrapeTasks.length;
    $('addQuickSourceBtn').onclick = () => {
      const value = $('quickSourceUrl').value.trim();
      if (!validUrls(value)) { showError('Enter a valid website link starting with https:// or http://.', 'quickSourceUrl'); return; }
      clearError();
      const request = new CustomEvent('workbench-add-website', {detail: {url: value, added: false}});
      document.dispatchEvent(request);
      $('quickSourceUrl').value = '';
      $('quickSourceStatus').textContent = t(request.detail.added
        ? 'Website added. You can now describe your analysis below.' : 'This website is already in your data sources.');
    };
    $('quickSourceUrl').addEventListener('keydown', event => {
      if (event.key === 'Enter') { event.preventDefault(); $('addQuickSourceBtn').click(); }
    });
    $('paneScraperOut').querySelector('span')?.replaceChildren(document.createTextNode('Use a previous collection'));
    const currentSources = $('dataSources').parentElement;
    const sourceDetails = details('Or enter a file path', 'sourcePaths', [currentSources]);
    $('paneScraperOut').append(sourceDetails);
    if (!$('dataSources').value.trim()) sourceTabs.querySelector('[data-input-tab="paneScrapeConfig"]').click();
    $('goal').rows = 4;
    const promptInput = $('stPrompt');
    const promptArea = document.createElement('textarea');
    promptArea.id = promptInput.id; promptArea.value = promptInput.value; promptArea.rows = 3; promptArea.className = promptInput.className;
    promptInput.replaceWith(promptArea);
    const collectionModal = $('scrapeConfigModal');
    collectionModal.querySelector('h3').textContent = 'Collection settings';
    collectionModal.querySelector('h3').nextElementSibling.textContent = 'We will collect this data before running your analysis.';
    const paginationDetail = document.createElement('div');
    paginationDetail.id = 'stPaginationDetail';
    paginationDetail.innerHTML = '<label for="stPagePattern">URL pattern / next button selector</label><input id="stPagePattern" type="text" class="input-field w-full"/><p id="stPagePatternHelp" class="section-help"></p>';
    $('stPagination').closest('.grid').after(paginationDetail);
    const cssDetail = document.createElement('div'); cssDetail.id = 'stCssDetails';
    cssDetail.innerHTML = '<label for="stCssSelectors">CSS selector configuration (JSON)</label><textarea id="stCssSelectors" rows="4" class="input-field w-full font-mono"></textarea>';
    $('stPrompt').parentElement.after(cssDetail);
    const syncCollectionMode = () => {
      const pattern = $('stPagination').value === 'url_pattern';
      const next = $('stPagination').value === 'click_selector';
      paginationDetail.hidden = !pattern && !next; $('stPagePattern').required = pattern || next;
      $('stPagePattern').placeholder = pattern ? 'https://example.com/page-{page}' : 'a.next';
      $('stPagePatternHelp').textContent = pattern ? 'Use {page} where the page number should appear.' : 'Enter the CSS selector for the next-page button.';
      cssDetail.hidden = $('stExtractMode').value !== 'css'; $('stCssSelectors').required = !cssDetail.hidden;
    };
    $('stPagination').addEventListener('change', syncCollectionMode);
    $('stExtractMode').addEventListener('change', syncCollectionMode);
    syncCollectionMode();
    collectionModal.addEventListener('input', event => {
      event.target.removeAttribute('aria-invalid'); collectionModal.querySelector('[data-modal-notice]')?.setAttribute('hidden', '');
    });
    // Keep sign-in requests beside progress instead of below the whole page.
    output.prepend($('scrapeAuthPanel'));
  } else {
    controls.querySelector('h2').textContent = 'New collection';
    form.querySelector('label[for="urls"]').childNodes[0].textContent = '1. Website links ';
    form.querySelector('label[for="prompt"]').textContent = '2. What do you want to collect?';
    $('prompt').rows = 4;
    if ($('prompt').value === 'Extract main content') $('prompt').value = '';
    $('prompt').placeholder = 'E.g. collect product names, prices, ratings, and source links. Leave blank to collect the main content.';
    const advanced = form.querySelector('details.group');
    advanced.id = 'scraperAdvanced'; advanced.classList.add('settings-details');
    const advancedBody = advanced.querySelector('summary').nextElementSibling;
    advancedBody.classList.add('settings-body');
    advanced.querySelector('summary').innerHTML = '<span>More settings</span>';
    const timeouts = $('totalTimeout').parentElement.parentElement;
    const limits = document.createElement('div'); limits.className = 'collection-limits';
    limits.append($('maxPages').parentElement, $('maxItems').parentElement);
    const scopeHelp = document.createElement('p'); scopeHelp.className = 'scope-help';
    scopeHelp.textContent = 'The page limit controls collection size, not the date range.';
    limits.append(scopeHelp);
    advanced.before(limits);
    advancedBody.prepend($('extractModeGroup').parentElement, $('cssBox'), $('llmModelBox'), timeouts);
    form.addEventListener('submit', event => {
      if (!validUrls($('urls').value)) {
        event.preventDefault(); event.stopImmediatePropagation();
        showError('Enter valid website links starting with https:// or http://, one per line.', 'urls');
      }
    }, true);
  }

  const welcome = document.createElement('div'); welcome.className = 'workspace-welcome';
  welcome.innerHTML = `<div class="welcome-icon" aria-hidden="true"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h5"/></svg></div>
    <h3>${analyst ? 'Your next report starts here.' : 'Your data, ready for the next step.'}</h3>
    <p>${analyst ? 'Bring a website, a previous collection, or a file. We will organize the findings in one place.' : 'Collected records, source links, and downloadable files will appear here.'}</p>
    <ol class="welcome-checklist">
      <li><span>1</span><div><strong>${analyst ? 'Choose a data source' : 'Add your website'}</strong><p>${analyst ? 'Paste a link, reuse saved data, or upload a file.' : 'One link or several, each on its own line.'}</p></div></li>
      <li><span>2</span><div><strong>Describe what you need</strong><p>Write naturally in English or Vietnamese. AI can help clarify the details.</p></div></li>
      <li><span>3</span><div><strong>Run and review</strong><p>Follow progress, inspect the results, and download your files.</p></div></li>
    </ol><p class="welcome-footnote">Your original request stays available when you use AI review.</p>`;
  const resultWorkspace = document.createElement('div'); resultWorkspace.className = 'result-workspace';
  [...output.children].filter(node => node.id !== 'authPanel' && node.id !== 'scrapeAuthPanel').forEach(node => resultWorkspace.append(node));
  const status = document.createElement('p'); status.className = 'friendly-status'; status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite');
  output.append(status, welcome, resultWorkspace);
  if (analyst) {
    $('kpiRecords').parentElement.parentElement.classList.add('results-metrics');
    const logs = $('logConsole').parentElement;
    const diagnostics = details('Activity log', 'activityLog', [logs]);
    resultWorkspace.append(diagnostics);
    resultWorkspace.querySelectorAll('.tab-btn').forEach(button => button.parentElement.classList.add('result-tabs'));
  } else resultWorkspace.querySelector('[role="tablist"]').classList.add('result-tabs');
  resultWorkspace.querySelectorAll('.result-tabs').forEach(group => {
    group.setAttribute('role', 'tablist'); group.setAttribute('aria-label', 'Result views');
    group.querySelectorAll('.tab-btn').forEach(button => {
      button.setAttribute('role', 'tab');
      const paneId = analyst ? button.dataset.tab : 'panel-' + button.dataset.tab;
      button.id ||= 'view-' + paneId; button.setAttribute('aria-controls', paneId);
      $(paneId)?.setAttribute('role', 'tabpanel'); $(paneId)?.setAttribute('aria-labelledby', button.id);
    });
  });
  $('jobHistorySelect')?.setAttribute('aria-label', 'Recent tasks');
  $('logFilter')?.setAttribute('aria-label', 'Filter activity log');
  $('itemSearchInput')?.setAttribute('aria-label', 'Search records');
  $('modeGroup')?.setAttribute('aria-label', 'Analysis mode');

  const statusLabels = {
    IDLE: 'Ready to start', STARTING: 'Preparing your request', RUNNING: 'Task in progress',
    COMPLETED: 'Completed', COMPLETED_WITH_WARNINGS: 'Completed with notes', PARTIAL: 'Some results need review',
    FAILED: 'Needs your attention', CANCELLED: 'Task stopped', TIMEOUT: 'The task timed out', RECONNECTING: 'Reconnecting',
    PAUSED_AUTH: 'Sign in to continue', 'WAITING FOR SIGN-IN': 'Sign in to continue',
    'WAITING FOR ORIGIN APPROVAL': 'Your approval is needed'
  };
  function syncStatus() {
    document.title = t(analyst ? 'Analyze data' : 'Collect data') + ' | ' + t('Agent Workspace');
    const raw = $('statusText').textContent.trim();
    const busy = ['STARTING', 'RUNNING', 'RECONNECTING'].includes(raw);
    const view = raw === 'IDLE' ? 'idle' : raw === 'STARTING' ? 'preparing' : 'results';
    document.body.dataset.taskView = view;
    status.dataset.state = busy ? 'running' : raw.startsWith('COMPLETED') ? 'completed' : raw === 'FAILED' ? 'failed' : 'idle';
    status.textContent = t(statusLabels[raw] || raw);
    const submitLabel = busy ? raw === 'STARTING' ? 'Preparing request...' : 'Task in progress...' : defaultSubmit;
    if (submit.querySelector('span')) submit.querySelector('span').textContent = t(submitLabel);
    else submit.textContent = t(submitLabel);
    form.setAttribute('aria-busy', String(busy));
  }
  new MutationObserver(syncStatus).observe($('statusText'), {childList: true, characterData: true, subtree: true});
  syncStatus();
  window.addEventListener('workbench-language-changed', () => {
    syncStatus();
    language.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.language === window.WorkbenchLocale.language)));
  });
  language.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.language === window.WorkbenchLocale.language)));
  form.addEventListener('input', event => {
    event.target.removeAttribute('aria-invalid');
    if (event.target === $('urls') || event.target === $('goal')) notice.hidden = true;
  });
  form.addEventListener('submit', clearError, true);
  form.addEventListener('invalid', event => reveal(event.target), true);
  // Give unlabeled controls an explicit association, including modal fields.
  document.querySelectorAll('label:not([for])').forEach(label => {
    const field = label.querySelector('input,select,textarea') || label.parentElement.querySelector('input:not([type="hidden"]),select,textarea');
    if (field?.id) label.htmlFor = field.id;
  });
  // Keyboard navigation for tabs and segmented choices.
  document.querySelectorAll('[role="radiogroup"], [role="tablist"], #inputSourceTabs, #modeGroup').forEach(group => {
    const buttons = [...group.querySelectorAll('button')];
    if (!buttons.length) return;
    if (group === sourceTabs) { group.setAttribute('role', 'tablist'); group.setAttribute('aria-label', 'Data source type'); }
    const sync = () => buttons.forEach(button => {
      const selected = group === sourceTabs ? button.getAttribute('aria-selected') === 'true'
        : button.getAttribute('aria-checked') === 'true' || button.getAttribute('aria-selected') === 'true';
      if (group === sourceTabs) {
        button.setAttribute('role', 'tab');
        button.setAttribute('aria-controls', button.dataset.inputTab);
        const pane = $(button.dataset.inputTab); pane.setAttribute('role', 'tabpanel');
      }
      button.tabIndex = selected ? 0 : -1;
    });
    group.addEventListener('click', () => queueMicrotask(sync));
    group.addEventListener('keydown', event => {
      if (!['ArrowRight', 'ArrowLeft', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const index = buttons.indexOf(document.activeElement);
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1
        : (index + (event.key === 'ArrowRight' ? 1 : -1) + buttons.length) % buttons.length;
      buttons[next].click(); buttons[next].focus(); sync();
    });
    sync();
  });
  // Existing modal actions keep their behavior; add focus containment and Escape.
  for (const [id, closeId, label] of [
    ['scrapeConfigModal', 'closeScrapeModalBtn', 'Collection settings'],
    ['fsBrowserModal', 'closeFsBrowserBtn', 'Select a file or folder'],
    ['customSkillModal', 'closeCustomSkillBtn', 'Create a custom data processing skill']
  ]) {
    const modal = $(id); if (!modal) continue;
    modal.classList.add('workbench-modal'); modal.setAttribute('role', 'dialog'); modal.setAttribute('aria-modal', 'true'); modal.setAttribute('aria-label', label);
    $(closeId).setAttribute('aria-label', 'Close dialog');
    let opener;
    new MutationObserver(() => {
      if (!modal.classList.contains('hidden')) {
        if (!modal.contains(document.activeElement)) { opener = document.activeElement; modal.querySelector('input,button,textarea,select')?.focus(); }
      } else if (opener && modal.contains(document.activeElement)) opener.focus();
    }).observe(modal, {attributes: true, attributeFilter: ['class']});
    modal.addEventListener('keydown', event => {
      if (event.key === 'Escape') { event.stopPropagation(); $(closeId).click(); }
      if (event.key !== 'Tab') return;
      const focusable = [...modal.querySelectorAll('button,input,select,textarea,a[href]')].filter(node => !node.disabled && node.getClientRects().length);
      const first = focusable[0], last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    });
  }
  window.WorkbenchLocale.refresh();
})();
