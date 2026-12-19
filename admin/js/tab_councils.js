/* ==========================================================================
   PMHub Admin Dashboard - TAB 3: Councils Management (tab_councils.js)
   ========================================================================== */
(function(App) {
  'use strict';

  const {
    escHtml,
    escAttr,
    sanitizeUrl,
    truncateUrl,
    getMinistryColor,
    saveSavedVerdicts,
    saveJsonFile,
    submitReportOrBackup,
  } = App;

  let isSavingCouncilDirect = false;

  function buildCouncilCardHTML(c, i, totalCount) {
    const st = App.state;
    const v = st.verdicts[c.id] || { verdict: null, notes: '', correctedUrl: '' };
    const verdictClass = v.verdict ? `verdict-${v.verdict}` : '';
    const minName = st.ministries[c.ministry] ? st.ministries[c.ministry].name : c.ministry;
    const catLabel = st.categories[c.category] || c.category;
    const cMeetings = st.meetingMap[c.id] || [];
    const uStatus = st.urlStatus[c.id];
    const accentColor = getMinistryColor(c.ministry);

    let urlBadge = '';
    if (uStatus === 'checking') urlBadge = '<span class="url-status checking">⏳ 確認中…</span>';
    else if (uStatus === 'ok') urlBadge = '<span class="url-status ok">✓ 疎通OK</span>';
    else if (uStatus === 'error') urlBadge = '<span class="url-status error">✗ エラー</span>';

    const correctedVal = v.correctedUrl || '';
    const hasCorrection = correctedVal.trim() !== '';
    let diffHtml = '';
    if (hasCorrection) {
      diffHtml = `<div class="uc-diff">
        <div class="old-url">− ${escHtml(c.officialUrl)}</div>
        <div class="new-url">+ ${escHtml(correctedVal)}</div>
      </div>`;
    }
    const urlCorrectionHtml = `<div class="url-correction">
      <div class="uc-label">🔗 会議体URL</div>
      <div class="uc-row">
        <input type="url" value="${escAttr(correctedVal)}" placeholder="${escAttr(c.officialUrl)}（変更不要ならそのまま）"
          class="${hasCorrection ? 'has-value' : ''}" id="url-input-${c.id}"
          data-input-action="set-corrected-url" data-council-id="${escAttr(c.id)}" />
        <button class="btn-open-url" data-action="open-corrected-url" data-council-id="${escAttr(c.id)}">開く ↗</button>
      </div>
      ${diffHtml}
    </div>`;

    const correctedNameVal = v.correctedName || '';
    const displayName = correctedNameVal.trim() !== '' ? correctedNameVal.trim() : c.name;
    const hasNameCorrection = correctedNameVal.trim() !== '' && correctedNameVal.trim() !== c.name;
    let nameDiffHtml = '';
    if (hasNameCorrection) {
      nameDiffHtml = `<div class="uc-diff">
        <div class="old-url">− ${escHtml(c.name)}</div>
        <div class="new-url">+ ${escHtml(correctedNameVal)}</div>
      </div>`;
    }
    const nameCorrectionHtml = `<div class="url-correction" style="margin-bottom:0.6rem;">
      <div class="uc-label">✏️ 会議体名称の修正</div>
      <div class="uc-row">
        <input type="text" value="${escAttr(correctedNameVal)}" placeholder="${escAttr(c.name)}（名称変更が必要な場合に入力）"
          class="${hasNameCorrection ? 'has-value' : ''}" id="name-input-${c.id}"
          data-input-action="set-corrected-name" data-council-id="${escAttr(c.id)}" />
      </div>
      ${nameDiffHtml}
    </div>`;

    let actionButtons = '';
    if (v.verdict === null || v.verdict === 'pending') {
      actionButtons = `
        <button class="btn-approve" data-action="set-verdict" data-council-id="${escAttr(c.id)}" data-verdict="approved">✓ 承認</button>
        <button class="btn-reject" data-action="set-verdict" data-council-id="${escAttr(c.id)}" data-verdict="rejected">✗ 却下</button>`;
    } else {
      actionButtons = `<button class="btn-revert" data-action="set-verdict" data-council-id="${escAttr(c.id)}" data-verdict="null">↩ 取消</button>`;
    }

    const isManualLocked = c.manualLock === true;
    const lockBtn = isManualLocked
      ? `<button class="btn-unlock" data-action="toggle-council-lock" data-council-id="${escAttr(c.id)}" data-lock-value="false" title="クロール保護を解除する">🔓 保護解除</button>`
      : `<button class="btn-lock" data-action="toggle-council-lock" data-council-id="${escAttr(c.id)}" data-lock-value="true" title="クロール上書きを禁止する">🔒 手動保護</button>`;
    actionButtons += lockBtn;

    const globalIdx = i + 1;
    const statusBadge = v.verdict === 'approved'
      ? '<span class="meta-chip" style="color:#10b981;border-color:rgba(16,185,129,0.3);background:rgba(16,185,129,0.08);">✓ 承認済</span>'
      : v.verdict === 'rejected'
      ? '<span class="meta-chip" style="color:#ef4444;border-color:rgba(239,68,68,0.3);background:rgba(239,68,68,0.08);">✗ 却下</span>'
      : '<span class="meta-chip" style="color:#f59e0b;border-color:rgba(245,158,11,0.3);background:rgba(245,158,11,0.08);">⏳ 未レビュー</span>';

    const srcLabel = c.discoverySource === 'llm' ? ' (LLM検出)' : (c.discoverySource === 'both' ? ' (ルール+LLM)' : '');
    const isNewChip = (c.isNew || c.isNewlyDiscovered)
      ? `<span class="meta-chip" style="color:#ec4899;border-color:rgba(236,72,153,0.3);background:rgba(236,72,153,0.08);">✨ 新着${srcLabel}</span>`
      : '';
    const lockBadge = isManualLocked
      ? '<span class="meta-chip" style="color:#fbbf24;border-color:rgba(251,191,36,0.3);background:rgba(251,191,36,0.08);">🔒 手動保護中</span>'
      : '';
    const lockedClass = isManualLocked ? 'manual-locked' : '';

    const cMaterials = c.materials || [];
    let cMatRowsHtml = '';
    if (cMaterials.length > 0) {
      cMatRowsHtml = cMaterials.map((mat, mi) => {
        let localBtn = '';
        if (mat.local_path) {
          const viewUrl = `/api/materials/view?path=${encodeURIComponent(mat.local_path)}`;
          localBtn = `<a href="${escAttr(viewUrl)}" target="_blank" rel="noopener" class="btn-open-url" style="padding:0.2rem 0.4rem; font-size:0.75rem; background:rgba(16,185,129,0.2); color:#10b981; border:1px solid rgba(16,185,129,0.4); border-radius:4px; text-decoration:none;" title="ローカル保存ファイルを開く">📁 開く</a>`;
        }
        return `
        <div class="c-mat-row" style="display:flex; align-items:center; gap:0.4rem; margin-top:0.3rem;">
          <span style="font-size:0.8rem;">${mat.type === 'PDF' || (mat.url && mat.url.endsWith('.pdf')) ? '📄' : '🌐'}</span>
          <input type="text" value="${escAttr(mat.name)}" placeholder="資料名（例: 構成員名簿）" style="flex:2; font-size:0.78rem; padding:0.25rem 0.4rem; background:var(--bg-input); border:1px solid var(--border-color-strong); border-radius:4px; color:var(--text-primary);" data-change-action="update-council-material" data-council-id="${escAttr(c.id)}" data-mat-idx="${mi}" data-field="name" />
          <input type="url" value="${escAttr(mat.url)}" placeholder="URL" style="flex:3; font-size:0.78rem; padding:0.25rem 0.4rem; background:var(--bg-input); border:1px solid var(--border-color-strong); border-radius:4px; color:var(--text-primary);" data-change-action="update-council-material" data-council-id="${escAttr(c.id)}" data-mat-idx="${mi}" data-field="url" />
          <button class="btn-open-url" style="padding:0.2rem 0.4rem; font-size:0.75rem;" data-action="open-safe-url" data-url="${escAttr(mat.url)}">公式 ↗</button>
          ${localBtn}
          <button class="btn-remove-url" style="padding:0.2rem 0.4rem; font-size:0.75rem; background:rgba(239,68,68,0.2); color:var(--color-danger); border:1px solid rgba(239,68,68,0.3); border-radius:4px; cursor:pointer;" data-action="remove-council-material" data-council-id="${escAttr(c.id)}" data-mat-idx="${mi}" title="削除">✕</button>
        </div>
      `;
      }).join('');
    }
    const cMaterialsHtml = `
      <div class="council-materials-box" style="margin-top:0.5rem; padding:0.5rem 0.7rem; background:var(--bg-secondary); border:1px solid var(--border-color); border-radius:6px;">
        <div style="display:flex; justify-content:space-between; align-items:center;">
          <span style="font-size:0.8rem; font-weight:600; color:var(--accent-primary);">📂 会議体共通資料 (構成員名簿・設置根拠等: ${cMaterials.length}件)</span>
          <button style="padding:0.2rem 0.5rem; font-size:0.75rem; background:rgba(6,182,212,0.15); color:var(--accent-primary); border:1px solid rgba(6,182,212,0.3); border-radius:4px; cursor:pointer;" data-action="add-council-material" data-council-id="${escAttr(c.id)}">＋ 資料を追加</button>
        </div>
        ${cMatRowsHtml}
      </div>
    `;

    return `<div class="council-card ${verdictClass} ${lockedClass}" style="--card-accent: ${accentColor}; animation-delay: ${i * 0.02}s;" id="card-${c.id}">
      <div class="card-top">
        <div class="card-title-area">
          <div class="card-idx">#${globalIdx} / ${totalCount}</div>
          <div class="card-name">${escHtml(displayName)} ${statusBadge} ${isNewChip} ${lockBadge} ${hasNameCorrection ? '<span class="meta-chip" style="color:#38bdf8;border-color:rgba(56,189,248,0.3);background:rgba(56,189,248,0.08);">✏️ 名称修正あり</span>' : ''}</div>
          <div class="card-id">ID: ${escHtml(c.id)}</div>
        </div>
        <div class="card-actions">${actionButtons}</div>
      </div>
      <div class="card-meta">
        <span class="meta-chip"><span class="chip-icon">🏛</span> ${escHtml(minName)} (${escHtml(c.ministry)})</span>
        <span class="category-badge cat-${escAttr(c.category)}">${escHtml(catLabel)}</span>
        <span class="meta-chip"><span class="chip-icon">🔗</span> <a href="${escAttr(sanitizeUrl(c.officialUrl))}" target="_blank" rel="noopener">${truncateUrl(c.officialUrl, 55)}</a> ${urlBadge}</span>
        <span class="meta-chip" style="cursor:pointer;" data-action="jump-to-meeting-list" data-council-id="${escAttr(c.id)}"><span class="chip-icon">📋</span> 会議数: ${cMeetings.length} 件 ↗</span>
      </div>
      ${nameCorrectionHtml}
      ${urlCorrectionHtml}
      ${cMaterialsHtml}
      <textarea class="notes-area" placeholder="検証メモ（任意）…" data-change-action="set-notes" data-council-id="${escAttr(c.id)}">${escHtml(v.notes || '')}</textarea>
    </div>`;
  }

  function updateStats() {
    const st = App.state;
    const rejIdSet = new Set((st.rejectedCouncils || []).map(rc => rc.id));
    const activeCouncils = st.allCouncils.filter(c => !rejIdSet.has(c.id));
    const total = activeCouncils.length;
    const approved = activeCouncils.filter(c => st.verdicts[c.id] && st.verdicts[c.id].verdict === 'approved').length;
    const rejected = (st.rejectedCouncils || []).length;
    const pending = total - approved;
    const urlOk = activeCouncils.filter(c => st.urlStatus[c.id] === 'ok').length;
    const corrected = activeCouncils.filter(c => {
      const v = st.verdicts[c.id];
      return v && v.correctedUrl && typeof v.correctedUrl === 'string' && v.correctedUrl.trim() !== '';
    }).length;

    const elTotal = document.getElementById('statTotal');
    const elApproved = document.getElementById('statApproved');
    const elRejected = document.getElementById('statRejected');
    const elPending = document.getElementById('statPending');
    const elUrlOk = document.getElementById('statUrlOk');
    const statCorrectedEl = document.getElementById('statCorrected');
    if (elTotal) elTotal.textContent = total;
    if (elApproved) elApproved.textContent = approved;
    if (elRejected) elRejected.textContent = rejected;
    if (elPending) elPending.textContent = pending;
    if (elUrlOk) elUrlOk.textContent = `${urlOk} / ${total}`;
    if (statCorrectedEl) statCorrectedEl.textContent = corrected;
    window.updateStats = updateStats;

    const unapprovedBaseCouncils = st.baseCouncils.filter(bc => {
      const v = st.verdicts[bc.id];
      return !v || v.verdict !== 'approved';
    });

    const bannerEl = document.getElementById('discrepancyAlertBanner');
    if (bannerEl) {
      const debugStr = `【デバッグ情報】baseCouncils件数: ${st.baseCouncils.length}件, allCouncils件数: ${st.allCouncils.length}件, statApproved: ${approved}件。`;
      if (unapprovedBaseCouncils.length > 0) {
        const itemsList = unapprovedBaseCouncils.map(c => {
          const statusText = (st.verdicts[c.id] && st.verdicts[c.id].verdict === 'rejected') ? '【却下】' : '【未レビュー】';
          return `<b>${statusText} ${escHtml(c.name)}</b> (ID: <code>${escHtml(c.id)}</code>)`;
        }).join(', ');
        bannerEl.style.display = 'block';
        bannerEl.style.background = 'rgba(245,158,11,0.12)';
        bannerEl.style.borderColor = 'rgba(245,158,11,0.4)';
        bannerEl.style.color = '#f59e0b';
        bannerEl.innerHTML = `⚠️ <b>公開データとの不一致検出:</b> 本番データ中 ${unapprovedBaseCouncils.length} 件が非承認状態です。<br/>該当会議体: ${itemsList}<br/>${debugStr}`;
      } else {
        bannerEl.style.display = 'block';
        bannerEl.style.background = 'rgba(16,185,129,0.12)';
        bannerEl.style.borderColor = 'rgba(16,185,129,0.4)';
        bannerEl.style.color = '#10b981';
        bannerEl.innerHTML = `✅ <b>不一致なし:</b> すべての baseCouncils が承認済です。<br/>${debugStr}`;
      }
    }
  }

  function renderCards() {
    const st = App.state;
    window.allCouncils = st.allCouncils;
    window.renderCards = renderCards;
    const listEl = document.getElementById('councilList');
    if (!listEl) return;

    const sEl = document.getElementById('filterSearch');
    const mEl = document.getElementById('filterMinistry');
    const cEl = document.getElementById('filterCategory');
    const vEl = document.getElementById('filterVerdict');
    const uEl = document.getElementById('filterUrlStatus');

    const searchTerm = sEl ? sEl.value.toLowerCase() : '';
    const fMinistry = mEl ? mEl.value : '';
    const fCategory = cEl ? cEl.value : '';
    const fVerdict = vEl ? vEl.value : '';
    const fUrlStatus = uEl ? uEl.value : '';

    const rejectedIdSet = new Set((st.rejectedCouncils || []).map(rc => rc.id));

    const filtered = st.allCouncils.filter(c => {
      if (rejectedIdSet.has(c.id)) return false;

      const minName = st.ministries[c.ministry] ? st.ministries[c.ministry].name : c.ministry;
      const text = `${c.name} ${c.id} ${minName} ${c.ministry}`.toLowerCase();
      if (searchTerm && !text.includes(searchTerm)) return false;
      if (fMinistry && c.ministry !== fMinistry) return false;
      if (fCategory && c.category !== fCategory) return false;
      if (fVerdict) {
        const vObj = st.verdicts[c.id];
        const v = vObj ? vObj.verdict : null;
        if (fVerdict === 'pending' && v !== null && v !== 'pending') return false;
        if (fVerdict === 'approved' && v !== 'approved') return false;
      }
      if (fUrlStatus) {
        const status = st.urlStatus[c.id] || 'unverified';
        if (fUrlStatus === 'unverified') {
          if (status && status !== 'unverified') return false;
        } else {
          if (status !== fUrlStatus) return false;
        }
      }
      return true;
    });

    const filterResultBadge = document.getElementById('filterResultBadge');
    if (filterResultBadge) {
      filterResultBadge.textContent = `表示中: 会議体 ${filtered.length} 件`;
    }
    const statFilteredCounts = document.getElementById('statFilteredCounts');
    if (statFilteredCounts) {
      statFilteredCounts.textContent = `${filtered.length} 件`;
    }

    if (filtered.length === 0) {
      let emptyMsg = '<p>該当する会議体がありません</p>';
      if (fVerdict === 'pending') {
        emptyMsg = `
          <p style="font-weight:600; color:var(--text-primary); margin-bottom:0.4rem;">未レビューの新規会議体はありません</p>
          <p style="font-size:0.85rem; color:var(--text-muted); margin-bottom:1rem;">現在すべての会議体がレビュー・登録済みです。「全ステータス」に切り替えると登録済み会議体一覧を確認できます。</p>
          <button class="btn-bulk export-json" data-action="show-all-verdicts" style="padding:0.4rem 0.9rem; font-size:0.85rem;">
            📋 全ステータスの会議体を表示する
          </button>
        `;
      }
      listEl.innerHTML = `<div class="empty-state">
        <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        ${emptyMsg}
      </div>`;
      updateStats();
      return;
    }

    const totalCount = st.allCouncils.length;
    listEl.innerHTML = filtered.map((c, i) => buildCouncilCardHTML(c, i, totalCount)).join('');
    updateStats();
  }

  async function toggleManualLock(councilId, lockValue) {
    const st = App.state;
    try {
      const res = await fetch('/api/toggle-manual-lock', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: councilId, type: 'council', manualLock: lockValue }),
      });
      if (res.ok) {
        const c = st.allCouncils.find(x => x.id === councilId);
        if (c) c.manualLock = lockValue;
        renderCards();
        console.log(`[manualLock] ${councilId} -> ${lockValue}`);
      } else {
        const err = await res.json().catch(() => ({}));
        alert(`manualLock 変更失敗: ${err.message || 'Unknown error'}`);
      }
    } catch (e) {
      const c = st.allCouncils.find(x => x.id === councilId);
      if (c) c.manualLock = lockValue;
      renderCards();
      console.warn('[toggleManualLock] Server unavailable, local-only update. Changes will not persist to data.json until server is running.', e);
    }
  }

  function updateCouncilMaterial(councilId, idx, field, value) {
    const c = App.state.allCouncils.find(x => x.id === councilId);
    if (!c) return;
    if (!c.materials) c.materials = [];
    if (c.materials[idx]) {
      const trimmed = (value || '').trim();
      c.materials[idx][field] = trimmed;
      if (field === 'url' && trimmed.toLowerCase().endsWith('.pdf')) {
        c.materials[idx].type = 'PDF';
      }
    }
  }

  function addCouncilMaterial(councilId) {
    const c = App.state.allCouncils.find(x => x.id === councilId);
    if (!c) return;
    if (!c.materials) c.materials = [];
    c.materials.push({ name: '', url: '', type: 'PDF' });
    renderCards();
  }

  function removeCouncilMaterial(councilId, idx) {
    const c = App.state.allCouncils.find(x => x.id === councilId);
    if (!c || !c.materials) return;
    c.materials.splice(idx, 1);
    renderCards();
  }

  function jumpToMeetingList(councilId) {
    App.switchTab('tab-meetings');
    const searchInput = document.getElementById('filterMeetingsSearch');
    if (searchInput) {
      searchInput.value = councilId;
      if (typeof window.renderMeetingsList === 'function') window.renderMeetingsList();
    }
  }

  async function setVerdict(id, verdict) {
    const st = App.state;
    if (!st.verdicts[id]) st.verdicts[id] = { verdict: null, notes: '', correctedUrl: '' };
    st.verdicts[id].verdict = verdict;
    saveSavedVerdicts(st.verdicts);

    const council = st.allCouncils.find(c => c.id === id);
    if (verdict === 'rejected' && council) {
      const rejItem = {
        id: council.id,
        name: council.name,
        ministry: council.ministry,
        category: council.category || 'COUNCIL',
        officialUrl: council.officialUrl || '',
        rejectedAt: new Date().toISOString().slice(0, 10),
        reason: st.verdicts[id].notes || 'Admin rejected council',
      };
      if (!st.rejectedCouncils.some(rc => rc.id === id)) {
        st.rejectedCouncils.push(rejItem);
        window.rejectedCouncils = st.rejectedCouncils;
      }

      try {
        await fetch('/api/reject-council', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            id: council.id,
            reason: rejItem.reason,
            rejectedAt: rejItem.rejectedAt,
            council: rejItem,
          }),
        });
      } catch (err) {
        console.warn('Failed to call /api/reject-council, falling back to saveRejectedCouncilsDirect:', err);
        if (typeof window.saveRejectedCouncilsDirect === 'function') {
          window.saveRejectedCouncilsDirect(true);
        }
      }

      const bIdx = st.baseCouncils.findIndex(bc => bc.id === id);
      if (bIdx !== -1) st.baseCouncils.splice(bIdx, 1);
    } else if (verdict !== 'rejected') {
      const rejIdx = st.rejectedCouncils.findIndex(rc => rc.id === id);
      if (rejIdx !== -1) {
        st.rejectedCouncils.splice(rejIdx, 1);
        window.rejectedCouncils = st.rejectedCouncils;
        if (typeof window.saveRejectedCouncilsDirect === 'function') {
          window.saveRejectedCouncilsDirect(true);
        }
      }
    }

    try {
      renderCards();
      if (typeof window.renderRejectedList === 'function') window.renderRejectedList();
    } catch (e) {
      console.error('renderCards error in setVerdict:', e);
    }
  }

  function setNotes(id, text) {
    const st = App.state;
    if (!st.verdicts[id]) st.verdicts[id] = { verdict: null, notes: '', correctedUrl: '' };
    st.verdicts[id].notes = text;
    saveSavedVerdicts(st.verdicts);
  }

  function setCorrectedUrl(id, url) {
    const st = App.state;
    if (!st.verdicts[id]) st.verdicts[id] = { verdict: null, notes: '', correctedUrl: '', correctedName: '' };
    const trimmed = (url || '').trim();
    st.verdicts[id].correctedUrl = trimmed;
    saveSavedVerdicts(st.verdicts);
    const card = document.getElementById(`card-${id}`);
    if (card) {
      const input = card.querySelector('.url-correction input[type=url]');
      if (input) input.classList.toggle('has-value', trimmed !== '');
    }
  }

  function setCorrectedName(id, name) {
    const st = App.state;
    if (!st.verdicts[id]) st.verdicts[id] = { verdict: null, notes: '', correctedUrl: '', correctedName: '' };
    const trimmed = (name || '').trim();
    st.verdicts[id].correctedName = trimmed;
    saveSavedVerdicts(st.verdicts);
    const card = document.getElementById(`card-${id}`);
    if (card) {
      const input = card.querySelector('#name-input-' + id);
      const council = st.allCouncils.find(c => c.id === id);
      const originalName = council ? council.name : '';
      if (input) input.classList.toggle('has-value', trimmed !== '' && trimmed !== originalName);
    }
  }

  function openCorrectedUrl(id) {
    const st = App.state;
    const corrected = st.verdicts[id] ? st.verdicts[id].correctedUrl : '';
    const council = st.allCouncils.find(c => c.id === id);
    const url = corrected || (council ? council.officialUrl : '');
    if (url) window.open(url, '_blank');
  }

  async function checkUrl(council, skipRender = false) {
    const st = App.state;
    st.urlStatus[council.id] = 'checking';
    if (!skipRender) renderCards();

    if (!council.officialUrl) {
      st.urlStatus[council.id] = 'error';
      if (!skipRender) renderCards();
      return;
    }

    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 3500);
      await fetch(council.officialUrl, { mode: 'no-cors', signal: controller.signal });
      clearTimeout(timeoutId);
      st.urlStatus[council.id] = 'ok';
    } catch (e) {
      console.warn(`URL Check failed for ${council.id} (${council.officialUrl}):`, e);
      st.urlStatus[council.id] = 'error';
    }
    if (!skipRender) renderCards();
  }

  async function checkMaterials(councilId) {
    const cMeetings = App.state.meetingMap[councilId] || [];
    const allUrls = [];
    cMeetings.forEach(m => {
      if (m.materials) m.materials.forEach(mat => allUrls.push(mat.url));
    });
    for (let i = 0; i < allUrls.length; i += 3) {
      const batch = allUrls.slice(i, i + 3);
      await Promise.all(batch.map(u => App.checkSingleMat(councilId, u)));
      renderCards();
    }
  }

  function collectCouncilCorrections() {
    const st = App.state;
    const corrections = [];

    st.allCouncils.forEach(c => {
      const v = st.verdicts[c.id];
      if (v && v.verdict === 'approved') {
        const finalName = (v.correctedName && v.correctedName.trim() !== '') ? v.correctedName.trim() : c.name;
        const finalUrl = (v.correctedUrl && v.correctedUrl.trim() !== '') ? v.correctedUrl.trim() : c.officialUrl;

        if (c.isNew && !st.baseCouncils.some(bc => bc.id === c.id)) {
          corrections.push({
            action: 'add_council',
            council: {
              id: c.id,
              name: finalName,
              ministry: c.ministry,
              category: c.category,
              officialUrl: finalUrl,
            },
          });
        } else {
          if (v.correctedUrl && v.correctedUrl.trim() !== '') {
            corrections.push({
              action: 'update_field',
              target: 'COUNCILS',
              targetId: c.id,
              field: 'officialUrl',
              oldValue: c.officialUrl,
              newValue: v.correctedUrl.trim(),
              reason: 'Admin corrected council top page URL',
            });
          }
          if (v.correctedName && v.correctedName.trim() !== '' && v.correctedName.trim() !== c.name) {
            corrections.push({
              action: 'update_field',
              target: 'COUNCILS',
              targetId: c.id,
              field: 'name',
              oldValue: c.name,
              newValue: v.correctedName.trim(),
              reason: 'Admin corrected council name',
            });
          }
        }
      } else if (v && v.verdict === 'rejected' && st.baseCouncils.some(bc => bc.id === c.id)) {
        corrections.push({
          action: 'remove_council',
          targetId: c.id,
          reason: 'Admin rejected council',
        });
      }

      const cMeetings = st.meetingMap[c.id] || [];
      cMeetings.forEach(m => {
        const mCorr = st.meetingUrlCorrections[m.id];
        if (mCorr && mCorr.trim() !== '') {
          corrections.push({
            action: 'update_field',
            target: 'MEETINGS',
            targetId: m.id,
            field: 'officialUrl',
            oldValue: m.officialUrl,
            newValue: mCorr.trim(),
            reason: `Admin corrected meeting page URL for ${m.id}`,
          });
        }
      });
    });

    return corrections;
  }

  async function saveCouncilDirectToDataJson() {
    if (isSavingCouncilDirect) return;
    isSavingCouncilDirect = true;
    const btn = document.getElementById('btnSaveCouncilDirect');
    let origText = '';
    if (btn) {
      origText = btn.textContent;
      btn.disabled = true;
      btn.textContent = '💾 保存中…';
    }
    try {
      const st = App.state;
      const corrections = collectCouncilCorrections();
      if (corrections.length === 0) {
        alert('変更または新規承認された会議体情報がありません。');
        return;
      }

      const report = {
        _format: 'pmhub-verification-report-v2',
        _description: '会議体・会議ページURL更新および新規会議体追加',
        exportedAt: new Date().toISOString(),
        targetFile: 'docs/data.json',
        corrections,
      };

      const applyCouncilInMemory = () => {
        corrections.forEach(corr => {
          if (corr.action === 'add_council' && corr.council) {
            const added = corr.council;
            const target = st.allCouncils.find(c => c.id === added.id);
            if (target) {
              target.isNew = false;
              if (!st.baseCouncils.some(bc => bc.id === added.id)) {
                st.baseCouncils.push(added);
              }
            }
          } else if (corr.target === 'COUNCILS') {
            const targetCouncil = st.allCouncils.find(c => c.id === corr.targetId);
            if (targetCouncil) {
              if (corr.field === 'name') targetCouncil.name = corr.newValue;
              else targetCouncil.officialUrl = corr.newValue;
            }
            if (st.verdicts[corr.targetId]) {
              if (corr.field === 'name') st.verdicts[corr.targetId].correctedName = '';
              else st.verdicts[corr.targetId].correctedUrl = '';
            }
          } else if (corr.target === 'MEETINGS') {
            const targetMeeting = st.meetings.find(m => m.id === corr.targetId);
            if (targetMeeting) targetMeeting.officialUrl = corr.newValue;
            delete st.meetingUrlCorrections[corr.targetId];
          }
        });
        saveSavedVerdicts(st.verdicts);
        renderCards();
      };

      await submitReportOrBackup({
        endpoint: '/api/save-verification-report',
        payload: report,
        backupFilename: `verification_report_${new Date().toISOString().slice(0, 10)}.json`,
        successMessage: '【サーバー経由】docs/data.json への直接保存が完了しました！',
        onSuccess: applyCouncilInMemory,
      });
    } finally {
      isSavingCouncilDirect = false;
      if (btn) {
        btn.disabled = false;
        btn.textContent = origText || '💾 docs/data.json に直接反映';
      }
    }
  }

  function initCouncilsTab() {
    const st = App.state;

    const btnCheckUrls = document.getElementById('btnCheckUrls');
    if (btnCheckUrls) {
      btnCheckUrls.addEventListener('click', async () => {
        btnCheckUrls.disabled = true;
        const total = st.allCouncils.length;
        let completed = 0;
        btnCheckUrls.textContent = `🔗 チェック中 (0 / ${total} 件)…`;
        console.log(`Starting URL check for ${total} councils...`);

        try {
          const batchSize = 10;
          for (let i = 0; i < total; i += batchSize) {
            const batch = st.allCouncils.slice(i, i + batchSize);
            console.log(`Checking batch ${i} to ${i + batch.length} / ${total}`);
            await Promise.allSettled(batch.map(c => checkUrl(c, true)));
            completed += batch.length;
            btnCheckUrls.textContent = `🔗 チェック中 (${Math.min(completed, total)} / ${total} 件)…`;
            try {
              renderCards();
            } catch (re) {
              console.error('renderCards error during url check:', re);
            }
          }
          console.log('URL check completed successfully.');
        } catch (err) {
          console.error('URL Check Error:', err);
        } finally {
          btnCheckUrls.disabled = false;
          btnCheckUrls.textContent = '🔗 URL一括疎通チェック';
          try {
            renderCards();
          } catch (e) {}
        }
      });
    }

    const btnLoadAiReport = document.getElementById('btnLoadAiReport');
    if (btnLoadAiReport) {
      btnLoadAiReport.addEventListener('click', async () => {
        btnLoadAiReport.disabled = true;
        btnLoadAiReport.textContent = '🤖 読み込み中...';
        try {
          const response = await fetch('ai_verification_report.json');
          if (!response.ok) throw new Error('Report not found');
          const reportData = await response.json();

          let updateCount = 0;
          for (const [cId, aiResult] of Object.entries(reportData)) {
            if (!st.verdicts[cId]) st.verdicts[cId] = { verdict: null, notes: '', correctedUrl: '' };
            if (st.verdicts[cId].verdict === 'approved' || st.verdicts[cId].verdict === 'rejected') continue;
            if (aiResult.verdict === 'approved' || aiResult.verdict === 'rejected') {
              st.verdicts[cId].verdict = aiResult.verdict;
              st.verdicts[cId].notes = `[AI判定] ${aiResult.reason || ''}`;
              updateCount++;
            }
          }

          alert(`AIによる判定結果を ${updateCount} 件ロードしました。`);
          renderCards();
        } catch (err) {
          console.error('Failed to load AI report:', err);
          alert('AIの判定結果 (ai_verification_report.json) の読み込みに失敗しました。先にバックエンドで python ai_autonomous_verifier.py を実行してください。');
        } finally {
          btnLoadAiReport.disabled = false;
          btnLoadAiReport.textContent = '🤖 AIの自動判定をロードする';
        }
      });
    }

    const btnApproveAll = document.getElementById('btnApproveAll');
    if (btnApproveAll) {
      btnApproveAll.addEventListener('click', () => {
        const pending = st.allCouncils.filter(c => st.verdicts[c.id].verdict === null || st.verdicts[c.id].verdict === 'pending');
        if (pending.length === 0) {
          alert('未レビューの会議体はありません。');
          return;
        }
        if (!confirm(`未レビューの ${pending.length} 件を全て承認しますか？`)) return;

        const originalText = btnApproveAll.textContent;
        btnApproveAll.textContent = '🔄 処理中...';
        btnApproveAll.disabled = true;

        requestAnimationFrame(() => {
          pending.forEach(c => {
            if (!st.verdicts[c.id]) st.verdicts[c.id] = { verdict: null, notes: '', correctedUrl: '' };
            st.verdicts[c.id].verdict = 'approved';

            const card = document.getElementById(`card-${c.id}`);
            if (card) {
              card.classList.remove('verdict-approved', 'verdict-rejected');
              card.classList.add('verdict-approved');
              const radios = card.querySelectorAll(`input[name="verdict-${c.id}"]`);
              radios.forEach(r => { r.checked = r.value === 'approved'; });

              const filterV = document.getElementById('filterVerdict');
              if (filterV && filterV.value === 'pending') {
                card.style.display = 'none';
              }
            }
          });
          saveSavedVerdicts(st.verdicts);
          updateStats();

          btnApproveAll.textContent = originalText;
          btnApproveAll.disabled = false;
        });
      });
    }

    const btnExportJson = document.getElementById('btnExportJson');
    if (btnExportJson) {
      btnExportJson.addEventListener('click', async () => {
        const approvedCouncils = st.allCouncils.filter(c => st.verdicts[c.id] && st.verdicts[c.id].verdict === 'approved');
        if (approvedCouncils.length === 0) {
          alert('承認済の会議体がありません。先に会議体を承認してください。');
          return;
        }
        const corrections = collectCouncilCorrections();
        const report = {
          _format: 'pmhub-verification-report-v2',
          _description: 'AI Agent向け検証レポート。corrections配列の各エントリをdocs/data.jsonに適用してください。',
          exportedAt: new Date().toISOString(),
          targetFile: 'docs/data.json',
          summary: {
            totalApproved: approvedCouncils.length,
            totalCorrections: corrections.length,
          },
          corrections,
        };
        await saveJsonFile(report, `verification_report_${new Date().toISOString().slice(0, 10)}.json`);
        alert(`${approvedCouncils.length} 件の承認済会議体の検証データをJSONエクスポートしました。`);
      });
    }

    // Bind each council filter control exactly once
    const filterSearch = document.getElementById('filterSearch');
    if (filterSearch) filterSearch.addEventListener('input', renderCards);
    ['filterMinistry', 'filterCategory', 'filterVerdict', 'filterUrlStatus'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.addEventListener('change', renderCards);
    });

    const filterVerdictEl = document.getElementById('filterVerdict');
    if (filterVerdictEl) filterVerdictEl.value = 'pending';
  }

  Object.assign(App, {
    buildCouncilCardHTML,
    renderCards,
    updateStats,
    toggleManualLock,
    updateCouncilMaterial,
    addCouncilMaterial,
    removeCouncilMaterial,
    jumpToMeetingList,
    setVerdict,
    setNotes,
    setCorrectedUrl,
    setCorrectedName,
    openCorrectedUrl,
    checkUrl,
    checkMaterials,
    saveCouncilDirectToDataJson,
    initCouncilsTab,
  });

  window.renderCards = renderCards;
  window.updateStats = updateStats;
  window.toggleManualLock = toggleManualLock;
  window.updateCouncilMaterial = updateCouncilMaterial;
  window.addCouncilMaterial = addCouncilMaterial;
  window.removeCouncilMaterial = removeCouncilMaterial;
  window.jumpToMeetingList = jumpToMeetingList;
  window.setVerdict = setVerdict;
  window.setNotes = setNotes;
  window.setCorrectedUrl = setCorrectedUrl;
  window.setCorrectedName = setCorrectedName;
  window.openCorrectedUrl = openCorrectedUrl;
  window.checkMaterials = checkMaterials;
  window.saveCouncilDirectToDataJson = saveCouncilDirectToDataJson;
  window.saveCouncilDirectToDataJs = saveCouncilDirectToDataJson;
})(window.AdminApp = window.AdminApp || {});
