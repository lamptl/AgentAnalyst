/* Render common report Markdown using DOM nodes. HTML from a report is always text. */
(() => {
  'use strict';
  function inline(parent, text) {
    const tokens = /\[([^\]]+)\]\(([^\s)]+)\)|\*\*([^*]+)\*\*|`([^`]+)`/g;
    let cursor = 0;
    for (const match of text.matchAll(tokens)) {
      parent.append(document.createTextNode(text.slice(cursor, match.index)));
      if (match[1]) {
        let url;
        try { url = new URL(match[2], location.href); } catch (_) {}
        if (url && ['http:', 'https:'].includes(url.protocol)) {
          const link = document.createElement('a'); link.href = url.href;
          link.target = '_blank'; link.rel = 'noopener noreferrer'; link.textContent = match[1]; parent.append(link);
        } else parent.append(document.createTextNode(match[1]));
      } else {
        const element = document.createElement(match[3] ? 'strong' : 'code');
        element.textContent = match[3] || match[4]; parent.append(element);
      }
      cursor = match.index + match[0].length;
    }
    parent.append(document.createTextNode(text.slice(cursor)));
  }
  const cells = line => line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(value => value.trim());
  function render(container, markdown) {
    const fragment = document.createDocumentFragment();
    const lines = String(markdown || '').replace(/\r\n?/g, '\n').split('\n');
    for (let index = 0; index < lines.length;) {
      const line = lines[index];
      if (!line.trim()) { index++; continue; }
      if (/^\s*```/.test(line)) {
        const code = document.createElement('code'); const pre = document.createElement('pre');
        const values = []; index++;
        while (index < lines.length && !/^\s*```/.test(lines[index])) values.push(lines[index++]);
        code.textContent = values.join('\n'); pre.append(code); fragment.append(pre); index++; continue;
      }
      const heading = /^(#{1,6})\s+(.+)$/.exec(line);
      if (heading) {
        const element = document.createElement('h' + Math.min(6, heading[1].length + 2));
        inline(element, heading[2]); fragment.append(element); index++; continue;
      }
      if (line.includes('|') && index + 1 < lines.length
          && cells(lines[index + 1]).every(value => /^:?-{3,}:?$/.test(value))) {
        const wrap = document.createElement('div'); wrap.className = 'report-table-wrap';
        const table = document.createElement('table'); const thead = document.createElement('thead'); const tr = document.createElement('tr');
        cells(line).forEach(value => { const th = document.createElement('th'); th.scope = 'col'; inline(th, value); tr.append(th); });
        thead.append(tr); table.append(thead); const tbody = document.createElement('tbody'); index += 2;
        while (index < lines.length && lines[index].includes('|') && lines[index].trim()) {
          const row = document.createElement('tr');
          cells(lines[index++]).forEach(value => { const td = document.createElement('td'); inline(td, value); row.append(td); }); tbody.append(row);
        }
        table.append(tbody); wrap.append(table); fragment.append(wrap); continue;
      }
      const bullet = /^\s*(?:[-*+] |\d+\. )/;
      if (bullet.test(line)) {
        const ordered = /^\s*\d+\. /.test(line); const list = document.createElement(ordered ? 'ol' : 'ul');
        while (index < lines.length && bullet.test(lines[index]) && /^\s*\d+\. /.test(lines[index]) === ordered) {
          const item = document.createElement('li'); inline(item, lines[index++].replace(bullet, '')); list.append(item);
        }
        fragment.append(list); continue;
      }
      const paragraph = document.createElement('p'); inline(paragraph, line); fragment.append(paragraph); index++;
    }
    container.classList.add('report-prose'); container.replaceChildren(fragment);
  }
  window.WorkbenchReports = {render};
})();
