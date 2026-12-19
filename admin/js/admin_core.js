/* ==========================================================================
   PMHub Admin Dashboard - Core State, Helpers & Navigation (admin_core.js)
   ========================================================================== */
(function(App) {
  'use strict';

  const STORAGE_KEY_VERDICTS = 'pmhub_council_verdicts';
  const STORAGE_KEY_DISCOVERED = 'pmhub_discovered_councils';
  const KNOWN_NEW_IDS = [];

  App.constants = {
    STORAGE_KEY_VERDICTS,
    STORAGE_KEY_DISCOVERED,
    KNOWN_NEW_IDS,
    knownIdSet: new Set(KNOWN_NEW_IDS),
  };

  App.state = {
    data: {
      councils: [],
      meetings: [],
      ministries: {},
      categories: {},
      docTypes: {},
      initialAlertKeywords: [],
      lastCrawlTime: '',
    },
    baseCouncils: [],
    allCouncils: [],
    meetings: [],
    ministries: {},
    categories: {},
    rejectedCouncils: [],
    meetingMap: {},
    verdicts: {},
    urlStatus: {},
    matStatus: {},
    meetingUrlCorrections: {},
    ministryUpdates: {},
    meetingsRenderLimit: 100,
    meetingsObserver: null,
  };

  // --- Utility & Sanitization Helpers (XSS Protection) ---
  function sanitizeUrl(url) {
    if (!url) return '#';
    url = String(url).trim();
    const sanitizedUrl = url.replace(/[\u0000-\u001F\u007F-\u009F]/g, '');
    const lowerUrl = sanitizedUrl.toLowerCase();
    if (
      lowerUrl.startsWith('http://') ||
      lowerUrl.startsWith('https://') ||
      lowerUrl.startsWith('/') ||
      lowerUrl.startsWith('.') ||
      lowerUrl.startsWith('?') ||
      lowerUrl.startsWith('#')
    ) {
      return sanitizedUrl;
    }
    return '#';
  }

  function escHtml(str) {
    return (str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function escAttr(str) {
    return (str || '')
      .replace(/&/g, '&amp;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }

  function truncateUrl(url, max) {
    if (!url) return '';
    if (url.length <= max) return url;
    return url.substring(0, max) + '…';
  }

  function getMinistryColor(code) {
    if (!code) return '#3b82f6';
    const normCode = code === 'ENV' ? 'MOE' : String(code).toUpperCase();
    const ministries = App.state.ministries;
    if (ministries && ministries[normCode]) {
      if (ministries[normCode].hexColor) return ministries[normCode].hexColor;
      if (ministries[normCode].color) return ministries[normCode].color;
    }
    return `var(--color-${normCode.toLowerCase()}, #3b82f6)`;
  }

  function isSessionName(name) {
    if (!name) return false;
    return /第\s*[\d０-９一二三四五六七八九十百千]+\s*回|第\s*[\d０-９一二三四五六七八九十百千]+\s*期|配布資料|配付資料|議事次第|議事録|議事要旨|中間とりまとめ|中間報告|報告書|開催案内|の開催について/.test(name);
  }

  function isGenericPortalUrl(url) {
    if (!url) return true;
    const u = url.replace(/\/+$/, '').toLowerCase();
    return (
      u.endsWith('/index.html') ||
      u.endsWith('/index.htm') ||
      u.endsWith('/shingikailist.html') ||
      u.endsWith('/indexshingi.html') ||
      u.endsWith('/councils') ||
      u.endsWith('/kenkyu.htm') ||
      u.endsWith('/minutes') ||
      u.endsWith('/meeting.html')
    );
  }

  function isRejectedCouncil(c) {
    if (!c) return false;
    const rList = window.rejectedCouncils || App.state.rejectedCouncils || [];
    if (c.id && rList.some(rc => rc.id === c.id)) return true;
    const cName = (c.name || '').trim();
    if (cName && rList.some(rc => (rc.name || '').trim() === cName)) return true;
    const cUrl = (c.officialUrl || '').replace(/\/+$/, '').toLowerCase();
    if (cUrl && !isGenericPortalUrl(cUrl) && rList.some(rc => (rc.officialUrl || '').replace(/\/+$/, '').toLowerCase() === cUrl)) {
      return true;
    }
    return false;
  }

  function normalizeVerdict(item, defaultV) {
    if (!item) return { verdict: defaultV, notes: '', correctedUrl: '' };
    if (typeof item === 'string') return { verdict: item, notes: '', correctedUrl: '' };
    return {
      verdict: item.verdict !== undefined ? item.verdict : defaultV,
      notes: item.notes || '',
      correctedUrl: item.correctedUrl || '',
    };
  }

  function getSavedVerdicts() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY_VERDICTS) || '{}');
    } catch (e) {
      return {};
    }
  }

  function saveSavedVerdicts(vMap) {
    try {
      localStorage.setItem(STORAGE_KEY_VERDICTS, JSON.stringify(vMap));
    } catch (e) {
      console.warn('localStorage save failed (Verdicts). Quota exceeded?', e);
    }
  }

  function getSavedDiscovered() {
    try {
      const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY_DISCOVERED) || '[]');
      const list = Array.isArray(parsed) ? parsed : (parsed && Array.isArray(parsed.councils) ? parsed.councils : []);
      return list.filter(item => item && item.id && !isSessionName(item.name));
    } catch (e) {
      return [];
    }
  }

  function saveSavedDiscovered(list) {
    try {
      const cleanList = (list || []).filter(item => item && item.id && !isSessionName(item.name));
      localStorage.setItem(STORAGE_KEY_DISCOVERED, JSON.stringify(cleanList));
    } catch (e) {
      console.warn('localStorage save failed (Discovered). Quota exceeded?', e);
    }
  }

  async function saveJsonFile(report, defaultFilename) {
    const jsonStr = JSON.stringify(report, null, 2);
    if ('showSaveFilePicker' in window) {
      try {
        const handle = await window.showSaveFilePicker({
          suggestedName: defaultFilename,
          types: [{ description: 'JSON File', accept: { 'application/json': ['.json'] } }],
        });
        const writable = await handle.createWritable();
        await writable.write(jsonStr);
        await writable.close();
        alert(`保存が完了しました: ${handle.name}`);
        return;
      } catch (err) {
        if (err.name === 'AbortError' || err.name === 'NotAllowedError' || err.name === 'SecurityError') return;
        console.warn('showSaveFilePicker failed, fallback to direct download:', err);
      }
    }
    const blob = new Blob([jsonStr], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = defaultFilename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }

  async function submitReportOrBackup({ endpoint, payload, backupFilename, successMessage, onSuccess }) {
    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        if (typeof onSuccess === 'function') {
          try {
            onSuccess();
          } catch (errMem) {
            console.warn('onSuccess callback warning:', errMem);
          }
        }
        alert(successMessage);
        return true;
      }
      const errData = await res.json().catch(() => ({}));
      console.warn(`Server error on ${endpoint}:`, errData);
    } catch (e) {
      console.warn(`Network error on ${endpoint}:`, e);
    }

    await saveJsonFile(payload, backupFilename);
    alert(
      `【サーバー保存エラー】${(window.location && window.location.host) || 'ローカルサーバー'} への保存処理が完了できませんでした。\n` +
      'ローカルサーバー (py admin/server.py) を起動し、http://localhost:8000/admin/admin_dashboard.html からアクセスしているかご確認ください。\n\n' +
      'バックアップとしてJSONを出力しました。'
    );
    return false;
  }

  // --- Global Navigation Engine ---
  function switchTab(tabId, btn) {
    document.querySelectorAll('.tab-content').forEach(el => el.classList.remove('active'));
    document.querySelectorAll('.tab-btn').forEach(el => el.classList.remove('active'));
    const content = document.getElementById(tabId);
    if (content) content.classList.add('active');

    let targetBtn = btn;
    if (!targetBtn) {
      document.querySelectorAll('.tab-btn').forEach(b => {
        if (b.getAttribute('data-tab') === tabId) {
          targetBtn = b;
        }
      });
    }
    if (targetBtn) targetBtn.classList.add('active');
    if (window.history && window.history.replaceState) {
      window.history.replaceState(null, null, `#${tabId.replace('tab-', '')}`);
    }

    try {
      if (tabId === 'tab-councils') {
        if (typeof window.renderCards === 'function') window.renderCards();
      } else if (tabId === 'tab-meetings') {
        if (typeof window.renderMeetingsList === 'function') window.renderMeetingsList();
      } else if (tabId === 'tab-rejected') {
        if (typeof window.renderRejectedList === 'function') window.renderRejectedList();
      } else if (tabId === 'tab-ministries') {
        if (typeof window.renderMinistryList === 'function') window.renderMinistryList();
      }
    } catch (e) {
      console.warn('Tab render notice:', e);
    }
  }

  function clearCacheAndSyncWithDataJson() {
    if (confirm('ブラウザの古いlocalStorageキャッシュをクリアし、docs/data.json の最新データで強制同期しますか？')) {
      localStorage.removeItem(STORAGE_KEY_DISCOVERED);
      localStorage.removeItem(STORAGE_KEY_VERDICTS);
      window.location.reload();
    }
  }

  function populateFilterDropdowns() {
    const st = App.state;
    const rejectedIdSet = new Set((st.rejectedCouncils || []).map(rc => rc.id));
    const activeCouncils = st.allCouncils.filter(c => !rejectedIdSet.has(c.id));
    const councilsMap = new Map(st.allCouncils.map(c => [c.id, c]));

    const councilMinistrySet = new Set(activeCouncils.map(c => c.ministry).filter(Boolean));
    const councilCategorySet = new Set(activeCouncils.map(c => c.category).filter(Boolean));

    const meetingMinistrySet = new Set();
    const meetingCategorySet = new Set();
    (st.meetings || []).forEach(m => {
      const cObj = councilsMap.get(m.councilId) || {};
      const min = m.ministry || cObj.ministry || '';
      const cat = m.category || cObj.category || 'COUNCIL';
      if (min) meetingMinistrySet.add(min);
      if (cat) meetingCategorySet.add(cat);
    });

    const rejectedMinistrySet = new Set((st.rejectedCouncils || []).map(c => c.ministry).filter(Boolean));
    const rejectedCategorySet = new Set((st.rejectedCouncils || []).map(c => c.category).filter(Boolean));

    const fillMinistrySelect = (el, codes, defaultLabel) => {
      if (!el) return;
      const prev = el.value;
      let html = `<option value="">${defaultLabel}</option>`;
      Array.from(codes).sort().forEach(code => {
        const name = st.ministries[code] ? st.ministries[code].name : code;
        html += `<option value="${escAttr(code)}">${escHtml(name)} (${escHtml(code)})</option>`;
      });
      el.innerHTML = html;
      if (prev && codes.has(prev)) el.value = prev;
    };

    const fillCategorySelect = (el, cats, defaultLabel) => {
      if (!el) return;
      const prev = el.value;
      let html = `<option value="">${defaultLabel}</option>`;
      Array.from(cats).sort().forEach(cat => {
        const label = st.categories[cat] || cat;
        html += `<option value="${escAttr(cat)}">${escHtml(label)}</option>`;
      });
      el.innerHTML = html;
      if (prev && cats.has(prev)) el.value = prev;
    };

    fillMinistrySelect(document.getElementById('filterMinistry'), councilMinistrySet, '全省庁');
    fillMinistrySelect(document.getElementById('filterMeetingsMinistry'), meetingMinistrySet, '全省庁');
    fillMinistrySelect(document.getElementById('filterRejectedMinistry'), rejectedMinistrySet, '全省庁');
    fillMinistrySelect(
      document.getElementById('kwMinistrySelect'),
      new Set(Object.keys(st.ministries || {}).length ? Object.keys(st.ministries) : councilMinistrySet),
      '省庁を選択...'
    );

    fillCategorySelect(document.getElementById('filterCategory'), councilCategorySet, '全カテゴリ');
    fillCategorySelect(document.getElementById('filterMeetingsCategory'), meetingCategorySet, '全カテゴリ');
    fillCategorySelect(document.getElementById('filterRejectedCategory'), rejectedCategorySet, '全カテゴリ');
  }

  function integrateDiscoveredCouncils(newCouncilsList) {
    if (!newCouncilsList || !newCouncilsList.length) return 0;
    const st = App.state;
    const currentIds = new Set(st.allCouncils.map(c => c.id));
    let addedCount = 0;
    newCouncilsList.forEach(dc => {
      if (dc && dc.id && !isSessionName(dc.name) && !isRejectedCouncil(dc)) {
        const aiVerdict = (dc.status === 'approved' || dc.status === 'rejected') ? dc.status : null;
        if (!currentIds.has(dc.id)) {
          dc.isNew = true;
          st.allCouncils.push(dc);
          window.allCouncils = st.allCouncils;
          currentIds.add(dc.id);
          st.verdicts[dc.id] = { verdict: aiVerdict, notes: '', correctedUrl: '' };
          addedCount++;
        } else if (aiVerdict && (!st.verdicts[dc.id] || st.verdicts[dc.id].verdict === null || st.verdicts[dc.id].verdict === 'pending')) {
          st.verdicts[dc.id] = { verdict: aiVerdict, notes: '', correctedUrl: st.verdicts[dc.id]?.correctedUrl || '' };
        }
      }
    });
    saveSavedDiscovered(st.allCouncils.filter(c => c.isNew && !st.baseCouncils.some(bc => bc.id === c.id)));
    saveSavedVerdicts(st.verdicts);
    populateFilterDropdowns();
    if (typeof window.renderCards === 'function') window.renderCards();
    return addedCount;
  }

  // Export on App & window
  Object.assign(App, {
    sanitizeUrl,
    escHtml,
    escAttr,
    truncateUrl,
    getMinistryColor,
    isSessionName,
    isGenericPortalUrl,
    isRejectedCouncil,
    normalizeVerdict,
    getSavedVerdicts,
    saveSavedVerdicts,
    getSavedDiscovered,
    saveSavedDiscovered,
    saveJsonFile,
    submitReportOrBackup,
    switchTab,
    clearCacheAndSyncWithDataJson,
    populateFilterDropdowns,
    integrateDiscoveredCouncils,
  });

  window.sanitizeUrl = sanitizeUrl;
  window.escHtml = escHtml;
  window.escAttr = escAttr;
  window.switchTab = switchTab;
  window.clearCacheAndSyncWithDataJson = clearCacheAndSyncWithDataJson;
  window.integrateDiscoveredCouncils = integrateDiscoveredCouncils;
})(window.AdminApp = window.AdminApp || {});
