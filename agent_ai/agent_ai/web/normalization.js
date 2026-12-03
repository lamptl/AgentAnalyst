/* Shared request preparation for the two workbenches. */
(() => {
  'use strict';
  class PromptNormalizer {
    constructor({container, collect, apply, eligible = () => true, skillInfo = () => null, capture = () => null}) {
      this.root = document.getElementById(container);
      this.collect = collect;
      this.apply = apply;
      this.eligible = eligible;
      this.skillInfo = skillInfo;
      this.capture = capture;
      this.available = false;
      this.busy = false;
      this.locked = false;
      this.cache = null;
      this.root.classList.add('prompt-normalizer');
      this.root.innerHTML = `
        <div class="normalizer-heading"><label><input type="checkbox" data-normalize-toggle checked />
          <span>Let AI clarify my request</span></label><span class="normalizer-optional">Optional</span></div>
        <p data-normalize-hint>Connect AI to get help clarifying your request.</p>
        <div class="normalizer-actions">
          <button type="button" data-normalize-preview>Review with AI</button>
          <button type="button" data-normalize-connect hidden>Connect AI</button>
          <button type="button" data-normalize-restore hidden>Restore original</button>
          <button type="button" data-normalize-retry hidden>Try again</button>
          <button type="button" data-normalize-skip hidden>Run without AI review</button>
        </div>
        <p data-normalize-status role="status" aria-live="polite"></p>
        <div data-normalize-result hidden>
          <section class="normalizer-preview"><h4>Your clarified request</h4><pre data-normalize-prompts></pre>
            <div data-normalize-skills-wrap hidden><h4>Recommended skills</h4><ul data-normalize-skills></ul></div>
            <button type="button" data-normalize-apply hidden>Apply</button>
          </section>
          <details data-normalize-notes-wrap><summary>What AI clarified</summary><div data-normalize-notes></div></details>
          <div data-normalize-questions hidden><h4>Add your answers</h4><div data-normalize-answer-fields></div>
            <button type="button" data-normalize-answers>Add answers to my request</button></div>
          <details><summary>Original request</summary><pre data-normalize-original></pre></details>
        </div>
        <details class="normalizer-usage"><summary>About AI review</summary><p>This uses the selected AI account. Each new request uses one AI call.</p></details>`;
      this.toggle = this.root.querySelector('[data-normalize-toggle]');
      this.preview = this.root.querySelector('[data-normalize-preview]');
      this.restore = this.root.querySelector('[data-normalize-restore]');
      this.applyButton = this.root.querySelector('[data-normalize-apply]');
      this.status = this.root.querySelector('[data-normalize-status]');
      this.toggle.addEventListener('change', () => this.refresh());
      this.preview.addEventListener('click', () => this.normalize().catch(() => {}));
      this.applyButton.addEventListener('click', () => {
        if (this.busy || this.locked || !this.available || !this.eligible() || !this.cache?.result.ready || this.cache.applied) return;
        if (this.cache.key !== this.key()) {
          this.message('Inputs changed. Copy the original text below, or normalize the updated request.', true);
          return;
        }
        this.apply(this.cache.result);
        this.cache.applied = true;
        this.cache.key = this.key();
        this.restore.hidden = false;
        this.message('Clarified request and recommendations applied. You can edit them before running.');
        this.refresh();
      });
      this.root.querySelector('[data-normalize-connect]').onclick = () => document.getElementById('aiConnectionButton')?.click();
      this.root.querySelector('[data-normalize-retry]').onclick = () => { this.cache = null; this.normalize().catch(() => {}); };
      this.root.querySelector('[data-normalize-skip]').onclick = () => {
        this.toggle.checked = false;
        this.message('AI review is off. Your current request will be used when you run.'); this.refresh();
      };
      this.root.querySelector('[data-normalize-answers]').onclick = () => {
        if (!this.cache || this.cache.key !== this.key()) {
          this.message('Inputs changed. Copy the original text below, or normalize the updated request.', true); return;
        }
        const answers = [...this.root.querySelectorAll('[data-normalize-answer]')].map(field => field.value.trim());
        if (answers.some(answer => !answer)) { this.message('Please answer each question before continuing.', true); return; }
        const original = this.input();
        const heading = window.WorkbenchLocale?.language === 'vi' ? 'Thông tin bổ sung' : 'Clarifications';
        const added = '\n\n' + heading + ':\n' + this.cache.result.questions.map((question, index) => `${question}\n${answers[index]}`).join('\n\n');
        if (original.goal) original.goal += added; else original.extraction_prompts[0] += added;
        this.apply({normalized_goal: original.goal, normalized_extraction_prompts: original.extraction_prompts});
        this.cache = null; this.root.querySelector('[data-normalize-questions]').hidden = true;
        this.message('Answers added. Run the task when you are ready.');
      };
      this.restore.addEventListener('click', () => {
        if (!this.cache || this.cache.key !== this.key()) {
          this.message('Inputs changed. Copy the original text below, or normalize the updated request.', true);
          return;
        }
        this.apply({
          normalized_goal: this.cache.original.goal,
          normalized_extraction_prompts: this.cache.original.extraction_prompts,
          restore_skills: this.cache.original.selected_skills || null,
          restore_state: this.cache.state,
          restore_params: {
            scenario_metric: this.cache.original.scenario_metric ?? null,
            max_pages: this.cache.original.max_pages ?? null,
            max_items: this.cache.original.max_items ?? null,
          },
        });
        this.cache = null;
        this.restore.hidden = true;
        this.root.querySelector('[data-normalize-result]').hidden = true;
        this.message('Original request restored. Turn off normalization to run it as written.');
        this.refresh();
      });
      this.refresh();
    }
    input() {
      const now = new Date();
      const reference_date = [now.getFullYear(), String(now.getMonth() + 1).padStart(2, '0'),
        String(now.getDate()).padStart(2, '0')].join('-');
      return {...this.collect(), timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', reference_date};
    }
    key(input = this.input()) {
      return JSON.stringify({input, state: this.capture()});
    }
    setAvailable(available, local = true) {
      this.available = !!available;
      this.local = local;
      this.refresh();
    }
    setLocked(locked) {
      this.locked = locked;
      this.refresh();
    }
    refresh() {
      const enabled = this.available && this.eligible();
      this.toggle.disabled = !enabled || this.busy || this.locked;
      this.preview.disabled = !enabled || this.busy || this.locked;
      this.restore.disabled = this.busy || this.locked;
      this.applyButton.hidden = !this.cache?.result.ready || this.cache.applied;
      this.applyButton.disabled = !enabled || this.busy || this.locked;
      this.root.querySelector('[data-normalize-hint]').textContent = this.local === false
        ? 'AI review is available on the local workbench.' : !this.available
        ? 'Connect AI to get help clarifying your request.'
        : !this.eligible() ? 'AI review is not needed for this mode.'
        : 'AI will clarify your request and recommend skills. Review the suggestions, then select Apply.';
      this.preview.textContent = this.busy ? 'Reviewing...' : 'Review with AI';
      this.preview.hidden = !this.available || !this.eligible();
      this.root.querySelector('[data-normalize-connect]').hidden = this.available || this.local === false;
      this.root.querySelectorAll('[data-normalize-retry],[data-normalize-skip],[data-normalize-answers]').forEach(button => button.disabled = this.busy || this.locked);
      this.root.setAttribute('aria-busy', String(this.busy));
    }
    message(text, error = false) {
      this.status.textContent = text;
      this.status.setAttribute('role', error ? 'alert' : 'status');
      this.root.querySelector('[data-normalize-retry]').hidden = !error;
      this.root.querySelector('[data-normalize-skip]').hidden = !error;
    }
    show(result, original) {
      this.root.querySelector('[data-normalize-result]').hidden = false;
      const notes = this.root.querySelector('[data-normalize-notes]');
      notes.replaceChildren();
      const skills = this.root.querySelector('[data-normalize-skills]');
      skills.replaceChildren();
      for (const sid of result.recommended_skills || []) {
        const info = this.skillInfo(sid);
        const item = document.createElement('li');
        if (!info || info.builtin === false) item.setAttribute('data-user-content', '');
        item.textContent = info?.name || sid;
        skills.appendChild(item);
      }
      this.root.querySelector('[data-normalize-skills-wrap]').hidden = !skills.childElementCount;
      const paramItems = [];
      const rp = result.recommended_params || {};
      if (rp.scenario_metric) paramItems.push(`scenario_metric: ${rp.scenario_metric}`);
      if (rp.export_formats?.length) paramItems.push(`export_formats: ${rp.export_formats.join(', ')}`);
      if (rp.max_pages != null) paramItems.push(`max_pages: ${rp.max_pages}`);
      if (rp.max_items != null) paramItems.push(`max_items: ${rp.max_items}`);
      const sections = [
        ['Recommended parameters', paramItems],
        ['Assumptions', result.assumptions],
        ['Limitations', result.warnings],
        ['Clarification needed', result.questions],
      ];
      for (const [title, values] of sections) {
        if (!values?.length) continue;
        const heading = document.createElement('p');
        heading.textContent = title;
        const list = document.createElement('ul');
        for (const value of values) {
          const item = document.createElement('li');
          item.setAttribute('data-user-content', '');
          item.textContent = value;
          list.appendChild(item);
        }
        notes.append(heading, list);
      }
      const text = (goal, prompts) => [goal, ...prompts.map((prompt, i) => `Extraction ${i + 1}:\n${prompt}`)].filter(Boolean).join('\n\n');
      this.root.querySelector('[data-normalize-original]').textContent = text(original.goal, original.extraction_prompts);
      this.root.querySelector('[data-normalize-prompts]').textContent = text(result.normalized_goal, result.normalized_extraction_prompts);
      const hasNotes = sections.some(([, values]) => values?.length);
      this.root.querySelector('[data-normalize-notes-wrap]').hidden = !hasNotes;
      this.root.querySelector('[data-normalize-notes-wrap]').open = !result.ready || Boolean(paramItems.length);
      this.root.querySelector('[data-normalize-questions]').hidden = result.ready;
      const fields = this.root.querySelector('[data-normalize-answer-fields]'); fields.replaceChildren();
      (result.questions || []).forEach((question, index) => {
        const label = document.createElement('label');
        label.textContent = question; label.setAttribute('data-user-content', ''); label.htmlFor = `normalizerAnswer${index}`;
        const field = document.createElement('textarea');
        field.id = label.htmlFor; field.rows = 2; field.dataset.normalizeAnswer = '';
        field.className = 'input-field'; field.placeholder = 'Answer this question...';
        fields.append(label, field);
      });
    }
    async normalize() {
      if (this.busy) throw new Error('Request normalization is already running.');
      const original = this.input();
      const key = this.key(original);
      if (this.cache?.key === key) return this.cache.result;
      const state = this.capture();
      this.cache = null;
      this.restore.hidden = true;
      this.root.querySelector('[data-normalize-result]').hidden = true;
      this.busy = true;
      this.refresh();
      this.message('AI is clarifying the request...');
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 200000);
      try {
        const response = await fetch('/api/ai/normalize', {method: 'POST',
          headers: {'Content-Type': 'application/json'}, body: JSON.stringify(original), signal: controller.signal});
        const result = await response.json();
        if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail
          : 'Unable to normalize this request. Review the input and retry.');
        if (this.key() !== key) {
          throw new Error('Inputs changed during normalization. Normalize the updated request again.');
        }
        if (typeof result.normalized_goal !== 'string' || !Array.isArray(result.normalized_extraction_prompts)
            || result.normalized_extraction_prompts.length !== original.extraction_prompts.length
            || typeof result.ready !== 'boolean') throw new Error('AI returned an invalid normalization. Your request is unchanged.');
        this.show(result, original);
        this.cache = {original, result, state, key, applied: false};
        this.message(result.ready ? 'Review the clarified request and recommended skills, then select Apply.'
          : 'Update the request to answer the questions above, then run again.', !result.ready);
        return result;
      } catch (error) {
        this.message(error.name === 'AbortError' ? 'AI normalization timed out. Retry or turn off normalization.'
          : error.message || 'AI normalization failed. Retry or turn off normalization.', true);
        throw error;
      } finally {
        clearTimeout(timer);
        this.busy = false;
        this.refresh();
      }
    }
    async prepare() {
      if (!this.toggle.checked || !this.available || !this.eligible()) return null;
      const result = await this.normalize();
      if (!result.ready) throw new Error('Clarification needed. Update the request using the questions in AI normalization.');
      if (!this.cache.applied) {
        const error = new Error('Review the clarified request and recommended skills, then select Apply.');
        error.name = 'NormalizationReviewRequired';
        throw error;
      }
      return result;
    }
  }
  window.PromptNormalizer = PromptNormalizer;
})();
