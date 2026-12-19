/* ==========================================================================
   PMHub Admin Dashboard - Bootstrap & Unified Event Delegation
   ========================================================================== */
(function(App) {
  'use strict';

  function bindAdminDelegatedEvents() {
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        document.querySelectorAll('.modal-overlay:not(.hidden)').forEach(el => el.classList.add('hidden'));
      }
    });

    document.addEventListener('click', (e) => {
      const t = e && e.target;
      if (t && t.classList && (t.classList.contains('modal-overlay') || t.classList.contains('modal-close-btn'))) {
        const modal = typeof t.closest === 'function' ? t.closest('.modal-overlay') : t;
        if (modal) modal.classList.add('hidden');
      }

      if (!t || typeof t.closest !== 'function') return;
      const actionEl = t.closest('[data-action]');
      if (!actionEl) return;

      const action = actionEl.getAttribute('data-action');
      const councilId = actionEl.getAttribute('data-council-id') || '';
      const meetingId = actionEl.getAttribute('data-meeting-id') || '';

      switch (action) {
        case 'switch-tab': {
          const tabId = actionEl.getAttribute('data-tab');
          if (tabId) App.switchTab(tabId, actionEl.classList && actionEl.classList.contains('tab-btn') ? actionEl : undefined);
          break;
        }
        case 'clear-cache-sync':
          App.clearCacheAndSyncWithDataJson();
          break;
        case 'rollback-data':
          App.rollbackDataJson();
          break;
        case 'load-backup-status':
          App.loadBackupStatus();
          break;
        case 'start-discovery':
          App.startDiscovery();
          break;
        case 'start-meeting-crawl':
          if (typeof e.preventDefault === 'function') e.preventDefault();
          App.startMeetingCrawl();
          break;
        case 'stop-meeting-crawl':
          App.stopMeetingCrawl();
          break;
        case 'jump-auto-crawled-meeting':
          App.jumpToAutoCrawledMeetings(meetingId || undefined);
          break;
        case 'sync-pmm-status':
          App.syncPmmStatus();
          break;
        case 'start-pmm-download':
          App.startPmmDownload();
          break;
        case 'save-meetings-direct':
          App.saveMeetingUrlsDirectToDataJson();
          break;
        case 'save-councils-direct':
          App.saveCouncilDirectToDataJson();
          break;
        case 'save-rejected-direct':
          App.saveRejectedCouncilsDirect();
          break;
        case 'export-rejected-json':
          App.exportRejectedJson();
          break;
        case 'save-ministries-direct':
          App.saveDirectToDataJson();
          break;
        case 'export-ministries-json':
          App.exportMinistryJson();
          break;
        case 'load-more-meetings':
          App.loadMoreMeetings();
          break;
        case 'toggle-meeting-lock':
          App.toggleMeetingManualLock(meetingId, actionEl.getAttribute('data-lock-value') === 'true');
          break;
        case 'check-meeting-materials':
          App.checkMeetingMaterials(councilId, meetingId);
          break;
        case 'open-meeting-url':
          App.openMeetingUrl(meetingId);
          break;
        case 'show-all-verdicts': {
          const verdictEl = document.getElementById('filterVerdict');
          if (verdictEl) verdictEl.value = '';
          App.renderCards();
          break;
        }
        case 'open-corrected-url':
          App.openCorrectedUrl(councilId);
          break;
        case 'set-verdict': {
          const rawVerdict = actionEl.getAttribute('data-verdict');
          App.setVerdict(councilId, rawVerdict === 'null' ? null : rawVerdict);
          break;
        }
        case 'toggle-council-lock':
          App.toggleManualLock(councilId, actionEl.getAttribute('data-lock-value') === 'true');
          break;
        case 'open-safe-url':
          App.openSafeUrl(actionEl.getAttribute('data-url') || '');
          break;
        case 'remove-council-material':
          App.removeCouncilMaterial(councilId, parseInt(actionEl.getAttribute('data-mat-idx') || '0', 10));
          break;
        case 'add-council-material':
          App.addCouncilMaterial(councilId);
          break;
        case 'jump-to-meeting-list':
          App.jumpToMeetingList(councilId);
          break;
        case 'revert-rejected-council':
          App.revertRejectedCouncil(councilId);
          break;
        case 'open-ministry-url': {
          const code = actionEl.getAttribute('data-ministry-code') || '';
          const field = actionEl.getAttribute('data-field') || 'officialUrl';
          const idx = parseInt(actionEl.getAttribute('data-idx') || '0', 10);
          App.openMinistryUrl(code, field, idx);
          break;
        }
        case 'add-ministry-council-url':
          App.addMinistryCouncilUrl(actionEl.getAttribute('data-ministry-code') || '');
          break;
        case 'remove-ministry-council-url':
          App.removeMinistryCouncilUrl(
            actionEl.getAttribute('data-ministry-code') || '',
            parseInt(actionEl.getAttribute('data-idx') || '0', 10)
          );
          break;
        default:
          break;
      }
    });

    document.addEventListener('input', (e) => {
      const t = e && e.target;
      if (!t || typeof t.closest !== 'function') return;
      const inputEl = t.closest('[data-input-action]');
      if (!inputEl) return;

      const action = inputEl.getAttribute('data-input-action');
      switch (action) {
        case 'set-corrected-meeting-url':
          App.setCorrectedMeetingUrl(inputEl.getAttribute('data-meeting-id') || '', inputEl.value);
          break;
        case 'set-corrected-url':
          App.setCorrectedUrl(inputEl.getAttribute('data-council-id') || '', inputEl.value);
          break;
        case 'set-corrected-name':
          App.setCorrectedName(inputEl.getAttribute('data-council-id') || '', inputEl.value);
          break;
        case 'update-ministry-official-url':
          App.updateMinistry(inputEl.getAttribute('data-ministry-code') || '', 'officialUrl', inputEl.value, inputEl);
          break;
        case 'update-ministry-council-url':
          App.updateMinistryCouncilUrl(
            inputEl.getAttribute('data-ministry-code') || '',
            parseInt(inputEl.getAttribute('data-idx') || '0', 10),
            inputEl.value,
            inputEl
          );
          break;
        default:
          break;
      }
    });

    document.addEventListener('change', (e) => {
      const t = e && e.target;
      if (!t || typeof t.closest !== 'function') return;
      const changeEl = t.closest('[data-change-action]');
      if (!changeEl) return;

      const action = changeEl.getAttribute('data-change-action');
      switch (action) {
        case 'reload-new-meetings':
          App.loadAndRenderNewMeetings();
          break;
        case 'update-council-material':
          App.updateCouncilMaterial(
            changeEl.getAttribute('data-council-id') || '',
            parseInt(changeEl.getAttribute('data-mat-idx') || '0', 10),
            changeEl.getAttribute('data-field') || 'name',
            changeEl.value
          );
          break;
        case 'set-notes':
          App.setNotes(changeEl.getAttribute('data-council-id') || '', changeEl.value);
          break;
        case 'update-ministry-has-councils':
          App.updateMinistry(changeEl.getAttribute('data-ministry-code') || '', 'hasCouncils', changeEl.checked, changeEl);
          break;
        default:
          break;
      }
    });
  }

  document.addEventListener('DOMContentLoaded', async () => {
    const savedAdminTheme = (typeof localStorage !== 'undefined' && localStorage.getItem('pmhub_theme')) || 'light';
    if (document.documentElement && typeof document.documentElement.setAttribute === 'function') {
      document.documentElement.setAttribute('data-theme', savedAdminTheme);
    }
    const adminThemeToggleBtn = document.getElementById('adminThemeToggleBtn');
    if (adminThemeToggleBtn) {
      adminThemeToggleBtn.addEventListener('click', () => {
        const current = (document.documentElement && document.documentElement.getAttribute('data-theme')) || 'light';
        const next = current === 'dark' ? 'light' : 'dark';
        if (document.documentElement && typeof document.documentElement.setAttribute === 'function') {
          document.documentElement.setAttribute('data-theme', next);
        }
        if (typeof localStorage !== 'undefined') localStorage.setItem('pmhub_theme', next);
      });
    }

    bindAdminDelegatedEvents();

    const st = App.state;
    st.rejectedCouncils = [];
    window.rejectedCouncils = st.rejectedCouncils;

    let data = {
      councils: [],
      meetings: [],
      ministries: {},
      categories: {},
      docTypes: {},
      initialAlertKeywords: [],
      lastCrawlTime: '',
    };
    try {
      let dataRes = await fetch(`/api/admin-data?t=${new Date().getTime()}`).catch(() => null);
      if (!dataRes || !dataRes.ok) {
        dataRes = await fetch(`../docs/data.json?t=${new Date().getTime()}`).catch(() => null);
        if (!dataRes || !dataRes.ok) {
          dataRes = await fetch(`/docs/data.json?t=${new Date().getTime()}`).catch(() => null);
        }
      }
      if (dataRes && dataRes.ok) {
        data = await dataRes.json();
      } else {
        console.error('Failed to load admin-data / data.json');
      }

      const rejRes = await fetch(`/api/rejected-councils?t=${new Date().getTime()}`).catch(() => null);
      if (rejRes && rejRes.ok) {
        const rejJson = await rejRes.json();
        st.rejectedCouncils = Array.isArray(rejJson) ? rejJson : [];
        window.rejectedCouncils = st.rejectedCouncils;
      }

      App.loadPmmStatus();
    } catch (e) {
      console.error('Data loading error:', e);
    }

    st.data = data;
    window.COUNCILS = data.councils || [];
    window.MEETINGS = data.meetings || [];
    window.MINISTRIES = data.ministries || {};
    window.CATEGORIES = data.categories || {};
    window.DOC_TYPES = data.docTypes || {};
    window.INITIAL_ALERT_KEYWORDS = data.initialAlertKeywords || [];
    window.LAST_CRAWL_TIME = data.lastCrawlTime || '';

    st.baseCouncils = Array.isArray(window.COUNCILS) ? window.COUNCILS : [];
    st.meetings = Array.isArray(window.MEETINGS) ? window.MEETINGS : [];
    st.ministries = window.MINISTRIES || {};
    st.categories = window.CATEGORIES || {};

    st.allCouncils = [...st.baseCouncils].filter(c => c && c.id && !App.isRejectedCouncil(c));
    st.allCouncils.forEach(c => {
      if (c.status === 'pending') c.isNew = true;
    });
    window.allCouncils = st.allCouncils;

    st.meetingMap = {};
    st.meetings.forEach(m => {
      if (!st.meetingMap[m.councilId]) st.meetingMap[m.councilId] = [];
      st.meetingMap[m.councilId].push(m);
    });

    const savedVerdicts = App.getSavedVerdicts();
    st.verdicts = {};
    st.urlStatus = {};
    st.matStatus = {};
    st.meetingUrlCorrections = {};
    st.ministryUpdates = {};

    st.allCouncils.forEach(c => {
      const isBase = st.baseCouncils.some(bc => bc.id === c.id);
      let defaultV = isBase ? 'approved' : ((c.isNew === true || App.constants.knownIdSet.has(c.id)) ? null : 'approved');
      if (c.status === 'approved' || c.status === 'rejected') defaultV = c.status;
      const norm = App.normalizeVerdict(savedVerdicts[c.id], defaultV);
      if (isBase && norm.verdict !== 'approved') {
        norm.verdict = 'approved';
      }
      st.verdicts[c.id] = norm;
    });

    App.populateFilterDropdowns();
    App.initRejectedTab();
    App.initMeetingsTab();
    App.initCouncilsTab();
    App.initMinistriesTab();
    App.initCrawlerTab();

    App.renderCards();
    App.renderMeetingsList();
    App.renderRejectedList();
    App.renderMinistryList();

    const initHash = (window.location && window.location.hash ? window.location.hash : '').replace('#', '');
    if (initHash === 'ministries') App.switchTab('tab-ministries');
    else if (initHash === 'meetings') App.switchTab('tab-meetings');
    else if (initHash === 'councils') App.switchTab('tab-councils');
    else if (initHash === 'rejected') App.switchTab('tab-rejected');
    else if (initHash === 'crawler') App.switchTab('tab-crawler');
  });
})(window.AdminApp = window.AdminApp || {});
