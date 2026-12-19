/* ==========================================================================
   PMHub Admin Dashboard - TAB 2: Meetings Management (tab_meetings.js)
   ========================================================================== */
(function(App) {
  'use strict';

  const { escHtml, escAttr, sanitizeUrl, truncateUrl, getMinistryColor, saveJsonFile, submitReportOrBackup } = App;

  let isSavingMeetingUrlsDirect = false;

  function loadMoreMeetings() {
    App.state.meetingsRenderLimit += 100;
    renderMeetingsList();
  }

  function buildMeetingCardHTML(m, i, filteredLength, councilsMap) {
    const st = App.state;
    const cObj = councilsMap.get(m.councilId) || {};
    const mMinistry = m.ministry || cObj.ministry || '';
    const mCategory = m.category || cObj.category || 'COUNCIL';
    const mCouncilName = m.councilName || cObj.name || m.name || '';
    const minName = st.ministries[mMinistry] ? st.ministries[mMinistry].name : mMinistry;
    const catLabel = st.categories[mCategory] || mCategory;
    const accentColor = getMinistryColor(mMinistry);
    const mMats = m.materials || [];

    const mCorrected = st.meetingUrlCorrections[m.id] || '';
    const mHasCorr = mCorrected.trim() !== '';
    let mDiff = '';
    if (mHasCorr) {
      mDiff = `<div class="mu-diff">
        <div class="old-url">− ${escHtml(m.officialUrl)}</div>
        <div class="new-url">+ ${escHtml(mCorrected)}</div>
      </div>`;
    }

    let matRowsHtml = '';
    if (mMats.length > 0) {
      const matRows = mMats.map((mat, mi) => {
        const matKey = m.councilId + '::' + mat.url;
        const ms = st.matStatus[matKey];
        let msBadge = '<span class="url-status" style="color:var(--text-muted);font-size:0.65rem;">未検証</span>';
        if (ms === 'checking') msBadge = '<span class="url-status checking">⏳</span>';
        else if (ms === 'ok') msBadge = '<span class="url-status ok">✓ OK</span>';
        else if (ms === 'error') msBadge = '<span class="url-status error">✗ NG (エラー)</span>';
        const matType = mat.type || (mat.url && mat.url.toLowerCase().endsWith('.pdf') ? 'PDF' : (mat.url ? 'HTML' : 'PDF'));
        const typeClass = matType === 'PDF' ? 'mat-type-pdf' : matType === 'HTML' ? 'mat-type-html' : 'mat-type-other';

        let localLink = '';
        if (mat.local_path) {
          const viewUrl = `/api/materials/view?path=${encodeURIComponent(mat.local_path)}`;
          localLink = `<a href="${escAttr(viewUrl)}" target="_blank" rel="noopener" style="margin-left: 6px; color: #10b981; font-weight: 600; text-decoration: none;" title="ローカル保存ファイルを開く">📁 開く</a>`;
        }

        return `<tr>
          <td style="width: 5%;">${mi + 1}</td>
          <td style="width: 45%;">${escHtml(mat.name)}</td>
          <td style="width: 12%;"><span class="mat-type-badge ${typeClass}">${matType}</span></td>
          <td style="width: 28%;"><a href="${escAttr(sanitizeUrl(mat.url))}" target="_blank" rel="noopener">${truncateUrl(mat.url, 40)}</a>${localLink}</td>
          <td style="width: 10%;">${msBadge}</td>
        </tr>`;
      }).join('');

      matRowsHtml = `<table class="mat-table" style="margin-top: 0.35rem;">
        <thead><tr><th>#</th><th>資料名</th><th>形式</th><th>URL</th><th>疎通</th></tr></thead>
        <tbody>${matRows}</tbody>
      </table>`;
    } else {
      matRowsHtml = '<div style="font-size:0.75rem; color:var(--text-muted); padding:0.3rem 0;">※ この開催回の資料データなし</div>';
    }

    const isDateUnconfirmed = m.date === '2099/01/01' || m.isDateUnconfirmed;
    const dateDisplay = isDateUnconfirmed
      ? '<span class="meta-chip" style="color:#eab308;border-color:rgba(234,179,8,0.4);background:rgba(234,179,8,0.12);font-weight:bold;">⚠️ 開催日不明（要確認）</span>'
      : `開催日: 📅 ${m.date}`;

    const isMeetingLocked = Boolean(m.manualLock);
    const crawlStamp = m.lastUpdatedFromCrawl
      ? `🤖 自動更新: ${m.lastUpdatedFromCrawl}`
      : (m.discoveredAt ? `🤖 自動検知: ${m.discoveredAt}` : (m.isNewlyDiscovered ? '✨ 新着検知' : ''));
    const crawlBadgeHtml = crawlStamp
      ? `<span class="meta-chip" style="color:#10b981;border-color:rgba(16,185,129,0.35);background:rgba(16,185,129,0.08);font-size:0.75rem;">${escHtml(crawlStamp)}</span>`
      : '';
    const mLockBadgeHtml = isMeetingLocked
      ? '<span class="meta-chip" style="color:#fbbf24;border-color:rgba(251,191,36,0.35);background:rgba(251,191,36,0.08);font-size:0.75rem;">🔒 保護済</span>'
      : (crawlStamp ? '<span class="meta-chip" style="color:#f59e0b;border-color:rgba(245,158,11,0.35);background:rgba(245,158,11,0.08);font-size:0.75rem;">⏳ AI未補正</span>' : '');
    const mLockBtnHtml = isMeetingLocked
      ? `<button class="btn-unlock" data-action="toggle-meeting-lock" data-meeting-id="${escAttr(m.id)}" data-lock-value="false" title="この開催回の保護を解除する">🔓 保護解除</button>`
      : `<button class="btn-lock" data-action="toggle-meeting-lock" data-meeting-id="${escAttr(m.id)}" data-lock-value="true" title="AI補正済・手動確認済として保護ロックする">🔒 確認済ロック</button>`;

    return `<div class="council-card ${isMeetingLocked ? 'manual-locked' : ''}" style="--card-accent: ${accentColor}; margin-bottom: 1rem; animation-delay: ${Math.min(i * 0.02, 0.5)}s;">
      <div class="card-top">
        <div class="card-title-area">
          <div class="card-idx">#${i + 1} / ${filteredLength} ｜ ${dateDisplay}</div>
          <div class="card-name" style="font-size: 1.05rem;">${escHtml(m.name)} ${isDateUnconfirmed ? '<span class="meta-chip" style="color:#f59e0b;border-color:rgba(245,158,11,0.4);background:rgba(245,158,11,0.1);font-size:0.75rem;">要確認</span>' : ''} ${crawlBadgeHtml} ${mLockBadgeHtml}</div>
          <div class="card-id">ID: ${escHtml(m.id)} ｜ 会議体: ${escHtml(mCouncilName || m.councilId)}</div>
        </div>
        <div class="card-actions">
          ${mLockBtnHtml}
          ${mMats.length ? `<button class="btn-check-mats" data-action="check-meeting-materials" data-council-id="${escAttr(m.councilId)}" data-meeting-id="${escAttr(m.id)}">🔗 資料疎通チェック</button>` : ''}
        </div>
      </div>

      <div class="card-meta" style="margin-top: 0.65rem;">
        <span class="meta-chip"><span class="chip-icon">🏛</span> ${escHtml(minName)} (${escHtml(mMinistry)})</span>
        <span class="category-badge cat-${escAttr(mCategory)}">${escHtml(catLabel)}</span>
        <span class="meta-chip"><span class="chip-icon">📎</span> 配布資料: ${mMats.length} 件</span>
      </div>

      <div class="url-correction" style="margin-top: 0.75rem;">
        <div class="uc-label">✏️ 個別会議ページURL</div>
        <div class="uc-row">
          <input type="url" value="${escAttr(mCorrected)}" placeholder="${escAttr(m.officialUrl)}（変更不要ならそのまま）"
            class="${mHasCorr ? 'has-value' : ''}"
            data-input-action="set-corrected-meeting-url" data-meeting-id="${escAttr(m.id)}" />
          <button class="btn-open-url" data-action="open-meeting-url" data-meeting-id="${escAttr(m.id)}">開く ↗</button>
        </div>
        ${mDiff}
      </div>

      <div class="materials-panel" style="margin-top: 0.75rem;">
        <div class="mat-header">
          <div class="mat-label">📎 配布資料一覧（${mMats.length}件）</div>
        </div>
        ${matRowsHtml}
      </div>
    </div>`;
  }

  function renderMeetingsList() {
    window.renderMeetingsList = renderMeetingsList;
    const meetingsListEl = document.getElementById('meetingsList');
    if (!meetingsListEl) return;

    const st = App.state;
    const searchTerm = (document.getElementById('filterMeetingsSearch') ? document.getElementById('filterMeetingsSearch').value : '').toLowerCase();
    const fMinistry = document.getElementById('filterMeetingsMinistry') ? document.getElementById('filterMeetingsMinistry').value : '';
    const fCategory = document.getElementById('filterMeetingsCategory') ? document.getElementById('filterMeetingsCategory').value : '';
    const fDocType = document.getElementById('filterMeetingsDocType') ? document.getElementById('filterMeetingsDocType').value : '';
    const fCrawlStatus = document.getElementById('filterMeetingsCrawlStatus') ? document.getElementById('filterMeetingsCrawlStatus').value : '';
    const fUrlStatus = document.getElementById('filterMeetingsUrlStatus') ? document.getElementById('filterMeetingsUrlStatus').value : '';

    const sevenDaysAgo = new Date(Date.now() - 7 * 86400 * 1000).toISOString().slice(0, 10).replace(/-/g, '/');
    const todaySlash = new Date().toISOString().slice(0, 10).replace(/-/g, '/');

    const councilsList = st.allCouncils && st.allCouncils.length ? st.allCouncils : (st.baseCouncils || []);
    const councilsMap = new Map(councilsList.map(c => [c.id, c]));

    const filtered = st.meetings.filter(m => {
      const cObj = councilsMap.get(m.councilId) || {};
      const mMinistry = m.ministry || cObj.ministry || '';
      const mCategory = m.category || cObj.category || 'COUNCIL';
      const mCouncilName = m.councilName || cObj.name || m.name || '';
      const minName = st.ministries[mMinistry] ? st.ministries[mMinistry].name : mMinistry;
      const matNames = (m.materials || []).map(mat => mat.name).join(' ');
      const text = `${m.name} ${mCouncilName} ${m.id} ${m.date} ${minName} ${mMinistry} ${matNames}`.toLowerCase();
      if (searchTerm && !text.includes(searchTerm)) return false;
      if (fMinistry && mMinistry !== fMinistry) return false;
      if (fCategory && mCategory !== fCategory) return false;
      if (fDocType === 'has_docs' && (!m.materials || m.materials.length === 0)) return false;
      if (fDocType === 'no_docs' && m.materials && m.materials.length > 0) return false;
      if (fCrawlStatus) {
        const isAuto = Boolean(m.isNewlyDiscovered || m.discoveredAt || m.lastUpdatedFromCrawl);
        const isLocked = Boolean(m.manualLock);
        const stamp = String(m.lastUpdatedFromCrawl || m.discoveredAt || '').replace(/-/g, '/').slice(0, 10);
        if (fCrawlStatus === 'auto_unverified' && (!isAuto || isLocked)) return false;
        if (fCrawlStatus === 'auto_recent7' && (!isAuto || (!m.isNewlyDiscovered && (!stamp || stamp < sevenDaysAgo)))) return false;
        if (fCrawlStatus === 'locked' && !isLocked) return false;
        if (fCrawlStatus === 'auto_anomaly') {
          if (!isAuto || isLocked) return false;
          const mDate = String(m.date || '').replace(/-/g, '/');
          const isFuture = Boolean(mDate && mDate !== '2099/01/01' && mDate > todaySlash);
          const noRound = (m.round === undefined || m.round === null || /-s\d+$/.test(m.id || '')) && !/第\s*\d+\s*回/.test(m.name || '');
          const noMats = (!m.materials || m.materials.length === 0) && !isFuture;
          const sameName = Boolean(mCouncilName && (m.name || '').trim() === mCouncilName.trim());
          const unconfDate = Boolean(m.isDateUnconfirmed || mDate === '2099/01/01' || !mDate);
          if (!noRound && !noMats && !sameName && !unconfDate) return false;
        }
      }
      if (fUrlStatus) {
        const mMats = m.materials || [];
        const hasTargetStatus = mMats.some(mat => st.matStatus[m.councilId + '::' + mat.url] === fUrlStatus);
        if (!hasTargetStatus) return false;
      }
      return true;
    });

    filtered.sort((a, b) => String(b.date || '').localeCompare(String(a.date || '')));

    const totalDocs = filtered.reduce((sum, m) => sum + (m.materials ? m.materials.length : 0), 0);
    const totalAllDocs = st.meetings.reduce((sum, m) => sum + (m.materials ? m.materials.length : 0), 0);
    const correctedCount = Object.values(st.meetingUrlCorrections).filter(url => url && url.trim() !== '').length;

    const statMeetingsTotal = document.getElementById('statMeetingsTotal');
    const statMeetingsDocsTotal = document.getElementById('statMeetingsDocsTotal');
    const statMeetingsFiltered = document.getElementById('statMeetingsFiltered');
    const statMeetingsCorrected = document.getElementById('statMeetingsCorrected');

    if (statMeetingsTotal) statMeetingsTotal.textContent = st.meetings.length;
    if (statMeetingsDocsTotal) statMeetingsDocsTotal.textContent = `${totalAllDocs} 点`;
    if (statMeetingsFiltered) statMeetingsFiltered.textContent = `${filtered.length} 件 / ${totalDocs} 点`;
    if (statMeetingsCorrected) statMeetingsCorrected.textContent = correctedCount;

    const toRender = filtered.slice(0, st.meetingsRenderLimit);
    const badge = document.getElementById('filterMeetingsResultBadge');
    if (badge) {
      badge.textContent = `表示中: 会議 ${toRender.length} / ${filtered.length} 件 (資料 ${totalDocs} 点)`;
    }

    if (filtered.length === 0) {
      if (st.meetingsObserver) {
        st.meetingsObserver.disconnect();
        st.meetingsObserver = null;
      }
      meetingsListEl.innerHTML = `<div class="empty-state">
        <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        <p>該当する会議データがありません</p>
      </div>`;
      return;
    }

    const cardsHtml = toRender.map((m, i) => buildMeetingCardHTML(m, i, filtered.length, councilsMap)).join('');

    let footerHtml = '';
    if (filtered.length > toRender.length) {
      const remaining = filtered.length - toRender.length;
      const nextChunk = Math.min(100, remaining);
      footerHtml = `<div id="meetingsLoadMoreContainer" style="text-align: center; padding: 2rem 1rem; margin: 1.5rem 0 3rem 0; background: rgba(30, 41, 59, 0.5); border-radius: 8px; border: 1px dashed var(--border-color, #334155);">
        <div style="font-size: 0.9rem; color: var(--text-muted, #94a3b8); margin-bottom: 0.75rem;">
          全 ${filtered.length.toLocaleString()} 件中 <strong>${toRender.length.toLocaleString()}</strong> 件を表示中（残り ${remaining.toLocaleString()} 件）
        </div>
        <button type="button" class="btn-primary" id="btnLoadMoreMeetings" data-action="load-more-meetings" style="padding: 0.65rem 1.8rem; font-size: 0.9rem; font-weight: 600; cursor: pointer;">
          さらに表示（次の ${nextChunk} 件） ⬇
        </button>
        <div id="meetingsScrollTrigger" style="height: 1px; width: 100%;"></div>
      </div>`;
    } else if (filtered.length > 100) {
      footerHtml = `<div style="text-align: center; padding: 1.5rem 0; color: var(--text-muted, #94a3b8); font-size: 0.85rem;">
        全 ${filtered.length.toLocaleString()} 件をすべて表示しました
      </div>`;
    }

    meetingsListEl.innerHTML = cardsHtml + footerHtml;

    if (st.meetingsObserver) {
      st.meetingsObserver.disconnect();
      st.meetingsObserver = null;
    }
    if (filtered.length > toRender.length && typeof IntersectionObserver !== 'undefined') {
      const triggerEl = document.getElementById('meetingsScrollTrigger');
      if (triggerEl) {
        st.meetingsObserver = new IntersectionObserver((entries) => {
          if (entries[0] && entries[0].isIntersecting) {
            loadMoreMeetings();
          }
        }, { rootMargin: '300px' });
        st.meetingsObserver.observe(triggerEl);
      }
    }
  }

  function collectMeetingUrlCorrections() {
    const st = App.state;
    const corrections = [];
    Object.keys(st.meetingUrlCorrections).forEach(mId => {
      const corrUrl = st.meetingUrlCorrections[mId];
      const m = st.meetings.find(item => item.id === mId);
      if (corrUrl && corrUrl.trim() !== '' && m) {
        corrections.push({
          action: 'update_field',
          target: 'MEETINGS',
          targetId: mId,
          field: 'officialUrl',
          oldValue: m.officialUrl,
          newValue: corrUrl.trim(),
          reason: `Admin corrected meeting page URL for ${mId}`,
        });
      }
    });
    return corrections;
  }

  async function saveMeetingUrlsDirectToDataJson() {
    if (isSavingMeetingUrlsDirect) return;
    isSavingMeetingUrlsDirect = true;
    try {
      const corrections = collectMeetingUrlCorrections();
      if (corrections.length === 0) {
        alert('修正された個別会議URLがありません。');
        return;
      }

      const report = {
        _format: 'pmhub-verification-report-v2',
        _description: '個別会議URL更新',
        exportedAt: new Date().toISOString(),
        targetFile: 'docs/data.json',
        corrections,
      };

      await submitReportOrBackup({
        endpoint: '/api/save-verification-report',
        payload: report,
        backupFilename: `meeting_urls_updates_${new Date().toISOString().slice(0, 10)}.json`,
        successMessage: '【サーバー経由】docs/data.json への会議URL保存が完了しました！',
        onSuccess: () => {
          corrections.forEach(corr => {
            const targetMeeting = App.state.meetings.find(m => m.id === corr.targetId);
            if (targetMeeting) targetMeeting.officialUrl = corr.newValue;
            delete App.state.meetingUrlCorrections[corr.targetId];
          });
          renderMeetingsList();
        },
      });
    } finally {
      isSavingMeetingUrlsDirect = false;
    }
  }

  async function toggleMeetingManualLock(meetingId, lockValue) {
    const st = App.state;
    try {
      const res = await fetch('/api/toggle-manual-lock', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: meetingId, type: 'meeting', manualLock: lockValue }),
      });
      const m = st.meetings.find(x => x.id === meetingId);
      if (m) {
        m.manualLock = lockValue;
        if (lockValue) m.isNewlyDiscovered = false;
      }
      if (!res.ok) {
        console.warn('[toggleMeetingManualLock] Server returned non-OK, updated in-memory.');
      }
    } catch (e) {
      const m = st.meetings.find(x => x.id === meetingId);
      if (m) {
        m.manualLock = lockValue;
        if (lockValue) m.isNewlyDiscovered = false;
      }
      console.warn('[toggleMeetingManualLock] Server unavailable, local-only update.', e);
    }
    renderMeetingsList();
    if (typeof window.loadAndRenderNewMeetings === 'function') window.loadAndRenderNewMeetings();
  }

  function setCorrectedMeetingUrl(meetingId, url) {
    App.state.meetingUrlCorrections[meetingId] = (url || '').trim();
  }

  function openSafeUrl(url) {
    const s = sanitizeUrl(url);
    if (s && s !== '#') window.open(s, '_blank', 'noopener,noreferrer');
  }

  function openMeetingUrl(meetingId) {
    const corrected = App.state.meetingUrlCorrections[meetingId];
    const meeting = App.state.meetings.find(m => m.id === meetingId);
    const rawUrl = corrected || (meeting ? meeting.officialUrl : '');
    const url = sanitizeUrl(rawUrl);
    if (url && url !== '#') window.open(url, '_blank', 'noopener,noreferrer');
  }

  async function checkSingleMat(councilId, matUrl, skipRender = false) {
    const key = councilId + '::' + matUrl;
    App.state.matStatus[key] = 'checking';
    if (!skipRender) {
      if (typeof window.renderCards === 'function') window.renderCards();
      renderMeetingsList();
    }
    try {
      const ctrl = new AbortController();
      const tid = setTimeout(() => ctrl.abort(), 3500);
      await fetch(matUrl, { mode: 'no-cors', signal: ctrl.signal });
      clearTimeout(tid);
      App.state.matStatus[key] = 'ok';
    } catch (e) {
      App.state.matStatus[key] = 'error';
    }
    if (!skipRender) {
      if (typeof window.renderCards === 'function') window.renderCards();
      renderMeetingsList();
    }
  }

  async function checkMeetingMaterials(councilId, meetingId) {
    const targetMeeting = App.state.meetings.find(m => m.id === meetingId);
    if (!targetMeeting || !targetMeeting.materials || !targetMeeting.materials.length) return;
    const allUrls = targetMeeting.materials.map(mat => mat.url);
    for (let i = 0; i < allUrls.length; i += 3) {
      const batch = allUrls.slice(i, i + 3);
      await Promise.all(batch.map(u => checkSingleMat(councilId, u)));
      if (typeof window.renderCards === 'function') window.renderCards();
    }
  }

  function initMeetingsTab() {
    const btnExportMeetings = document.getElementById('btnExportMeetingsJson');
    if (btnExportMeetings) {
      btnExportMeetings.addEventListener('click', async () => {
        const corrections = collectMeetingUrlCorrections();
        if (corrections.length === 0) {
          alert('変更された個別会議URLがありません。');
          return;
        }
        const report = {
          _format: 'pmhub-verification-report-v2',
          _description: '個別会議URL更新',
          exportedAt: new Date().toISOString(),
          targetFile: 'docs/data.json',
          corrections,
        };
        await saveJsonFile(report, `meeting_urls_updates_${new Date().toISOString().slice(0, 10)}.json`);
      });
    }

    const btnCheckAll = document.getElementById('btnCheckAllMeetingMats');
    if (btnCheckAll) {
      btnCheckAll.addEventListener('click', async () => {
        btnCheckAll.disabled = true;
        const allUrls = [];
        App.state.meetings.forEach(m => {
          if (m.materials) {
            m.materials.forEach(mat => allUrls.push({ councilId: m.councilId, url: mat.url }));
          }
        });
        const total = allUrls.length;
        let completed = 0;
        btnCheckAll.textContent = `🔗 資料チェック中 (0 / ${total} 件)…`;

        try {
          const batchSize = 12;
          for (let i = 0; i < total; i += batchSize) {
            const batch = allUrls.slice(i, i + batchSize);
            await Promise.all(batch.map(item => checkSingleMat(item.councilId, item.url, true)));
            completed += batch.length;
            btnCheckAll.textContent = `🔗 資料チェック中 (${Math.min(completed, total)} / ${total} 件)…`;
            renderMeetingsList();
          }
        } catch (err) {
          console.error('Meetings Materials Check Error:', err);
        } finally {
          btnCheckAll.disabled = false;
          btnCheckAll.textContent = '🔗 全会議の資料を一括疎通チェック';
          renderMeetingsList();
        }
      });
    }

    const resetMeetingsLimitAndRender = () => {
      App.state.meetingsRenderLimit = 100;
      renderMeetingsList();
    };
    const searchEl = document.getElementById('filterMeetingsSearch');
    if (searchEl) searchEl.addEventListener('input', resetMeetingsLimitAndRender);
    [
      'filterMeetingsMinistry',
      'filterMeetingsCategory',
      'filterMeetingsDocType',
      'filterMeetingsCrawlStatus',
      'filterMeetingsUrlStatus',
    ].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.addEventListener('change', resetMeetingsLimitAndRender);
    });
  }

  Object.assign(App, {
    renderMeetingsList,
    buildMeetingCardHTML,
    loadMoreMeetings,
    saveMeetingUrlsDirectToDataJson,
    toggleMeetingManualLock,
    setCorrectedMeetingUrl,
    openSafeUrl,
    openMeetingUrl,
    checkSingleMat,
    checkMeetingMaterials,
    initMeetingsTab,
  });

  window.renderMeetingsList = renderMeetingsList;
  window.loadMoreMeetings = loadMoreMeetings;
  window.saveMeetingUrlsDirectToDataJson = saveMeetingUrlsDirectToDataJson;
  window.saveMeetingUrlsDirectToDataJs = saveMeetingUrlsDirectToDataJson;
  window.toggleMeetingManualLock = toggleMeetingManualLock;
  window.setCorrectedMeetingUrl = setCorrectedMeetingUrl;
  window.openSafeUrl = openSafeUrl;
  window.openMeetingUrl = openMeetingUrl;
  window.checkMeetingMaterials = checkMeetingMaterials;
})(window.AdminApp = window.AdminApp || {});
