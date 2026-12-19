/* ==========================================================================
   PMHub Admin Dashboard - TAB 4: Rejected Councils (tab_rejected.js)
   ========================================================================== */
(function(App) {
  'use strict';

  const { escHtml, escAttr, sanitizeUrl, truncateUrl, getMinistryColor, saveSavedVerdicts, saveJsonFile } = App;

  async function loadRejectedCouncils() {
    try {
      const res = await fetch('/api/rejected-councils');
      if (res.ok) {
        const list = await res.json();
        App.state.rejectedCouncils = Array.isArray(list) ? list : [];
        window.rejectedCouncils = App.state.rejectedCouncils;
        App.populateFilterDropdowns();
        renderRejectedList();
      }
    } catch (e) {
      console.warn('Rejected councils load error:', e);
    }
  }

  function renderRejectedList() {
    window.renderRejectedList = renderRejectedList;
    const listEl = document.getElementById('rejectedList');
    if (!listEl) return;

    const st = App.state;
    const sEl = document.getElementById('filterRejectedSearch');
    const mEl = document.getElementById('filterRejectedMinistry');
    const cEl = document.getElementById('filterRejectedCategory');

    const searchTerm = sEl ? sEl.value.toLowerCase() : '';
    const fMinistry = mEl ? mEl.value : '';
    const fCategory = cEl ? cEl.value : '';

    const filtered = (st.rejectedCouncils || []).filter(c => {
      const minName = st.ministries[c.ministry] ? st.ministries[c.ministry].name : c.ministry;
      const text = `${c.name || ''} ${c.id || ''} ${minName || ''} ${c.ministry || ''} ${c.reason || ''}`.toLowerCase();
      if (searchTerm && !text.includes(searchTerm)) return false;
      if (fMinistry && c.ministry !== fMinistry) return false;
      if (fCategory && c.category !== fCategory) return false;
      return true;
    });

    const statTotalEl = document.getElementById('statRejectedTotal');
    const statFilteredEl = document.getElementById('statRejectedFiltered');
    const filterResultBadge = document.getElementById('filterRejectedResultBadge');

    if (statTotalEl) statTotalEl.textContent = (st.rejectedCouncils || []).length;
    if (statFilteredEl) statFilteredEl.textContent = `${filtered.length} 件`;
    if (filterResultBadge) filterResultBadge.textContent = `表示中: 却下会議体 ${filtered.length} 件`;

    if (filtered.length === 0) {
      listEl.innerHTML = `<div class="empty-state">
        <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        <p>該当する却下会議体はありません</p>
      </div>`;
      return;
    }

    const totalCount = st.rejectedCouncils.length;
    listEl.innerHTML = filtered.map((c, i) => {
      const minName = st.ministries[c.ministry] ? st.ministries[c.ministry].name : c.ministry;
      const catLabel = st.categories[c.category] || c.category || 'COUNCIL';
      const accentColor = getMinistryColor(c.ministry);
      const globalIdx = i + 1;

      return `<div class="council-card verdict-rejected" style="--card-accent: ${accentColor};" id="rej-card-${c.id}">
        <div class="card-top">
          <div class="card-title-area">
            <div class="card-idx">#${globalIdx} / ${totalCount}</div>
            <div class="card-name">${escHtml(c.name || c.id)} <span class="meta-chip" style="color:#ef4444;border-color:rgba(239,68,68,0.3);background:rgba(239,68,68,0.08);">✗ 却下済み</span></div>
            <div class="card-id">ID: ${escHtml(c.id)}</div>
          </div>
          <div class="card-actions">
            <button class="btn-revert" data-action="revert-rejected-council" data-council-id="${escAttr(c.id)}">↩ 却下を解除（再レビューへ戻す）</button>
          </div>
        </div>
        <div class="card-meta">
          <span class="meta-chip"><span class="chip-icon">🏛</span> ${escHtml(minName)} (${escHtml(c.ministry || '—')})</span>
          <span class="category-badge cat-${escAttr(c.category || 'COUNCIL')}">${escHtml(catLabel)}</span>
          <span class="meta-chip"><span class="chip-icon">🔗</span> <a href="${escAttr(sanitizeUrl(c.officialUrl))}" target="_blank" rel="noopener">${truncateUrl(c.officialUrl, 55) || 'URLなし'}</a></span>
          <span class="meta-chip"><span class="chip-icon">📅</span> 却下日: ${escHtml(c.rejectedAt || '—')}</span>
        </div>
        <div style="margin-top:0.75rem; padding:0.6rem 0.85rem; background:rgba(239,68,68,0.06); border:1px solid rgba(239,68,68,0.2); border-radius:var(--radius-md); font-size:0.8rem; color:#f87171;">
          <b>🚫 却下理由:</b> ${escHtml(c.reason || '手動却下')}
        </div>
      </div>`;
    }).join('');
  }

  async function saveRejectedCouncilsDirect(silent = false) {
    const st = App.state;
    try {
      const res = await fetch('/api/save-rejected-councils', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(st.rejectedCouncils),
      });
      if (res.ok) {
        if (!silent) alert('【サーバー経由】admin/rejected_councils.json への保存が完了しました！');
        return;
      }
    } catch (e) {
      console.warn('Network error on save-rejected-councils:', e);
    }
    if (!silent) {
      await saveJsonFile(st.rejectedCouncils, 'rejected_councils.json');
      alert('rejected_councils.json をエクスポートしました。');
    }
  }

  async function revertRejectedCouncil(id) {
    const st = App.state;
    const idx = st.rejectedCouncils.findIndex(c => c.id === id);
    if (idx === -1) return;
    const target = st.rejectedCouncils[idx];
    if (!confirm(`「${target.name || target.id}」の却下を解除し、未レビュー状態に戻しますか？`)) return;

    st.rejectedCouncils.splice(idx, 1);
    window.rejectedCouncils = st.rejectedCouncils;

    if (st.verdicts[id]) {
      st.verdicts[id].verdict = null;
    } else {
      st.verdicts[id] = { verdict: null, notes: '', correctedUrl: '' };
    }
    saveSavedVerdicts(st.verdicts);

    if (!st.allCouncils.some(c => c.id === id)) {
      const restoredCouncil = {
        id: target.id,
        name: target.name,
        ministry: target.ministry,
        category: target.category || 'COUNCIL',
        officialUrl: target.officialUrl || '',
        isNew: true,
        status: 'pending',
      };
      st.allCouncils.push(restoredCouncil);
      window.allCouncils = st.allCouncils;
    }

    try {
      await fetch('/api/revert-rejected-council', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: target.id }),
      });
    } catch (err) {
      console.warn('Failed to call /api/revert-rejected-council, falling back to saveRejectedCouncilsDirect:', err);
      await saveRejectedCouncilsDirect(true);
    }

    renderRejectedList();
    if (typeof window.renderCards === 'function') window.renderCards();
    alert(`「${target.name || target.id}」を再レビュー対象に戻しました。`);
  }

  async function exportRejectedJson() {
    const list = App.state.rejectedCouncils;
    await saveJsonFile(list, `rejected_councils_${new Date().toISOString().slice(0, 10)}.json`);
    alert(`${list.length} 件の却下会議体データをJSONエクスポートしました。`);
  }

  function initRejectedTab() {
    const searchEl = document.getElementById('filterRejectedSearch');
    const minEl = document.getElementById('filterRejectedMinistry');
    const catEl = document.getElementById('filterRejectedCategory');
    if (searchEl) searchEl.addEventListener('input', renderRejectedList);
    if (minEl) minEl.addEventListener('change', renderRejectedList);
    if (catEl) catEl.addEventListener('change', renderRejectedList);
    loadRejectedCouncils();
  }

  Object.assign(App, {
    loadRejectedCouncils,
    renderRejectedList,
    revertRejectedCouncil,
    saveRejectedCouncilsDirect,
    exportRejectedJson,
    initRejectedTab,
  });

  window.renderRejectedList = renderRejectedList;
  window.revertRejectedCouncil = revertRejectedCouncil;
  window.saveRejectedCouncilsDirect = saveRejectedCouncilsDirect;
  window.exportRejectedJson = exportRejectedJson;
})(window.AdminApp = window.AdminApp || {});
