/* ==========================================================================
   PMHub Admin Dashboard - TAB 5: Ministry Metadata (tab_ministries.js)
   ========================================================================== */
(function(App) {
  'use strict';

  const { escHtml, escAttr, saveJsonFile, submitReportOrBackup } = App;

  let isSavingMinistryDirect = false;

  function getMinistryCouncilsUrls(code) {
    const min = App.state.ministries[code];
    const update = App.state.ministryUpdates[code] || {};
    if (update.councilsUrls !== undefined) return update.councilsUrls;
    if (min && min.councilsUrls) return min.councilsUrls;
    if (min && min.councilsUrl) return [min.councilsUrl];
    return [];
  }

  function renderMinistryList() {
    window.renderMinistryList = renderMinistryList;
    const container = document.getElementById('ministryListContainer');
    if (!container) return;

    const { ministries, ministryUpdates } = App.state;
    const codes = Object.keys(ministries).sort();
    let html = `<table class="ministry-table">
      <thead>
        <tr>
          <th style="width: 15%">省庁名 (コード)</th>
          <th style="width: 30%">省庁トップページURL</th>
          <th style="width: 42%">審議会等ページURL (複数可)</th>
          <th style="width: 13%">審議会等の有無</th>
        </tr>
      </thead>
      <tbody>`;

    codes.forEach(code => {
      const min = ministries[code];
      const update = ministryUpdates[code] || {};
      const oUrl = update.officialUrl !== undefined ? update.officialUrl : (min.officialUrl || '');
      const cUrls = getMinistryCouncilsUrls(code);
      const hasC = update.hasCouncils !== undefined ? update.hasCouncils : (min.hasCouncils !== false);
      const isCUrlsChanged = update.councilsUrls !== undefined;

      let cUrlsHtml = '';
      if (cUrls.length === 0) {
        cUrlsHtml = `<div class="url-cell-flex" style="margin-bottom:0.35rem;">
          <input type="url" value="" data-input-action="update-ministry-council-url" data-ministry-code="${escAttr(code)}" data-idx="0" class="${isCUrlsChanged ? 'changed' : ''}" placeholder="審議会等一覧ページのURL" />
          <button class="btn-open-url" data-action="open-ministry-url" data-ministry-code="${escAttr(code)}" data-field="councilsUrls" data-idx="0">開く ↗</button>
        </div>`;
      } else {
        cUrlsHtml = cUrls.map((u, idx) => `
          <div class="url-cell-flex" style="margin-bottom:0.35rem;">
            <input type="url" value="${escAttr(u)}" data-input-action="update-ministry-council-url" data-ministry-code="${escAttr(code)}" data-idx="${idx}" class="${isCUrlsChanged ? 'changed' : ''}" placeholder="審議会等一覧ページのURL" />
            <button class="btn-open-url" data-action="open-ministry-url" data-ministry-code="${escAttr(code)}" data-field="councilsUrls" data-idx="${idx}">開く ↗</button>
            ${cUrls.length > 1 ? `<button class="btn-remove-url" data-action="remove-ministry-council-url" data-ministry-code="${escAttr(code)}" data-idx="${idx}" title="削除">✕</button>` : ''}
          </div>
        `).join('');
      }

      html += `<tr>
        <td><strong>${escHtml(min.name)}</strong><br><span style="font-size:0.75rem;color:var(--text-muted);">${escHtml(code)}</span></td>
        <td>
          <div class="url-cell-flex">
            <input type="url" value="${escAttr(oUrl)}" data-input-action="update-ministry-official-url" data-ministry-code="${escAttr(code)}" class="${update.officialUrl !== undefined ? 'changed' : ''}" />
            <button class="btn-open-url" data-action="open-ministry-url" data-ministry-code="${escAttr(code)}" data-field="officialUrl">開く ↗</button>
          </div>
        </td>
        <td>
          ${cUrlsHtml}
          <button class="btn-add-url" data-action="add-ministry-council-url" data-ministry-code="${escAttr(code)}">＋ URLを追加</button>
        </td>
        <td>
          <label class="toggle-switch">
            <input type="checkbox" ${hasC ? 'checked' : ''} data-change-action="update-ministry-has-councils" data-ministry-code="${escAttr(code)}" />
            <span>${hasC ? 'あり' : 'なし'}</span>
          </label>
        </td>
      </tr>`;
    });

    html += '</tbody></table>';
    container.innerHTML = html;
  }

  function openMinistryUrl(code, field, idx = 0) {
    if (field === 'officialUrl') {
      const min = App.state.ministries[code];
      const update = App.state.ministryUpdates[code] || {};
      const url = update.officialUrl !== undefined ? update.officialUrl : (min ? min.officialUrl : '');
      if (url) window.open(url, '_blank');
    } else {
      const cUrls = getMinistryCouncilsUrls(code);
      const url = cUrls[idx];
      if (url) window.open(url, '_blank');
    }
  }

  function updateMinistry(code, field, value, el) {
    const { ministries, ministryUpdates } = App.state;
    if (!ministryUpdates[code]) ministryUpdates[code] = {};
    const min = ministries[code];
    const originalValue = min[field] !== undefined ? min[field] : (field === 'hasCouncils' ? true : '');
    if (value === originalValue) {
      delete ministryUpdates[code][field];
      if (Object.keys(ministryUpdates[code]).length === 0) delete ministryUpdates[code];
      if (el && el.tagName === 'INPUT') el.classList.remove('changed');
    } else {
      ministryUpdates[code][field] = value;
      if (el && el.tagName === 'INPUT' && el.type === 'url') el.classList.add('changed');
    }
  }

  function updateMinistryCouncilUrl(code, idx, value, el) {
    const { ministryUpdates } = App.state;
    if (!ministryUpdates[code]) ministryUpdates[code] = {};
    const current = [...getMinistryCouncilsUrls(code)];
    current[idx] = value;
    ministryUpdates[code].councilsUrls = current;
    if (el && el.tagName === 'INPUT') el.classList.add('changed');
  }

  function addMinistryCouncilUrl(code) {
    const scrollY = window.scrollY;
    const { ministryUpdates } = App.state;
    if (!ministryUpdates[code]) ministryUpdates[code] = {};
    const current = [...getMinistryCouncilsUrls(code)];
    current.push('');
    ministryUpdates[code].councilsUrls = current;
    renderMinistryList();
    window.scrollTo(0, scrollY);
  }

  function removeMinistryCouncilUrl(code, idx) {
    const scrollY = window.scrollY;
    const { ministryUpdates } = App.state;
    if (!ministryUpdates[code]) ministryUpdates[code] = {};
    const current = [...getMinistryCouncilsUrls(code)];
    current.splice(idx, 1);
    ministryUpdates[code].councilsUrls = current;
    renderMinistryList();
    window.scrollTo(0, scrollY);
  }

  function collectMinistryCorrections() {
    const { ministries, ministryUpdates } = App.state;
    const corrections = [];
    Object.keys(ministryUpdates).forEach(code => {
      const u = ministryUpdates[code];
      if (u.officialUrl !== undefined) {
        corrections.push({
          action: 'update_field',
          target: 'MINISTRIES',
          targetId: code,
          field: 'officialUrl',
          oldValue: ministries[code].officialUrl,
          newValue: u.officialUrl.trim(),
          reason: 'Admin corrected ministry officialUrl',
        });
      }
      if (u.councilsUrls !== undefined) {
        const cleaned = u.councilsUrls.map(x => x.trim()).filter(Boolean);
        const old = ministries[code].councilsUrls || (ministries[code].councilsUrl ? [ministries[code].councilsUrl] : []);
        corrections.push({
          action: 'update_field',
          target: 'MINISTRIES',
          targetId: code,
          field: 'councilsUrls',
          oldValue: old,
          newValue: cleaned,
          reason: 'Admin updated councilsUrls',
        });
      }
      if (u.hasCouncils !== undefined) {
        corrections.push({
          action: 'update_field',
          target: 'MINISTRIES',
          targetId: code,
          field: 'hasCouncils',
          oldValue: ministries[code].hasCouncils,
          newValue: u.hasCouncils,
          reason: 'Admin toggled hasCouncils',
        });
      }
    });
    return corrections;
  }

  async function exportMinistryJson() {
    const corrections = collectMinistryCorrections();
    if (corrections.length === 0) {
      alert('変更された省庁データはありません。');
      return;
    }
    const report = {
      _format: 'pmhub-verification-report-v2',
      _description: '省庁データ更新',
      exportedAt: new Date().toISOString(),
      targetFile: 'docs/data.json',
      corrections,
    };
    await saveJsonFile(report, `ministry_updates_${new Date().toISOString().split('T')[0]}.json`);
  }

  async function saveDirectToDataJson() {
    if (isSavingMinistryDirect) return;
    isSavingMinistryDirect = true;
    try {
      const { ministries, ministryUpdates } = App.state;
      const updates = Object.keys(ministryUpdates);
      if (updates.length === 0) {
        alert('変更された省庁データはありません。');
        return;
      }

      const corrections = collectMinistryCorrections();
      const exportedAt = new Date().toISOString();
      await submitReportOrBackup({
        endpoint: '/api/save-ministry-updates',
        payload: { exportedAt, corrections },
        backupFilename: `ministry_updates_${exportedAt.split('T')[0]}.json`,
        successMessage: '【サーバー経由】docs/data.json への直接保存が完了しました！',
        onSuccess: () => {
          updates.forEach(code => {
            const u = ministryUpdates[code];
            if (!ministries[code]) ministries[code] = { name: code, code, color: 'var(--color-cao)' };
            if (u.officialUrl !== undefined) ministries[code].officialUrl = u.officialUrl.trim();
            if (u.councilsUrls !== undefined) ministries[code].councilsUrls = u.councilsUrls.map(x => x.trim()).filter(Boolean);
            if (u.hasCouncils !== undefined) ministries[code].hasCouncils = u.hasCouncils;
          });
          Object.keys(ministryUpdates).forEach(k => delete ministryUpdates[k]);
          renderMinistryList();
        },
      });
    } finally {
      isSavingMinistryDirect = false;
    }
  }

  function initMinistriesTab() {
    // Rendering and delegated input/click handlers are wired from admin_dashboard.js
  }

  Object.assign(App, {
    getMinistryCouncilsUrls,
    renderMinistryList,
    openMinistryUrl,
    updateMinistry,
    updateMinistryCouncilUrl,
    addMinistryCouncilUrl,
    removeMinistryCouncilUrl,
    exportMinistryJson,
    saveDirectToDataJson,
    initMinistriesTab,
  });

  window.renderMinistryList = renderMinistryList;
  window.openMinistryUrl = openMinistryUrl;
  window.updateMinistry = updateMinistry;
  window.updateMinistryCouncilUrl = updateMinistryCouncilUrl;
  window.addMinistryCouncilUrl = addMinistryCouncilUrl;
  window.removeMinistryCouncilUrl = removeMinistryCouncilUrl;
  window.exportMinistryJson = exportMinistryJson;
  window.saveDirectToDataJson = saveDirectToDataJson;
  window.saveDirectToDataJs = saveDirectToDataJson;
})(window.AdminApp = window.AdminApp || {});
