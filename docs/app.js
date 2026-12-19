/* ==========================================================================
   政策会議ウォッチ (PM-HUB) - Main Application Core Logic
   ========================================================================== */


if (typeof document !== 'undefined') {
  try {
    const initialTheme = (typeof localStorage !== 'undefined' && localStorage.getItem('pmhub_theme')) || 'light';
    if (document.documentElement && typeof document.documentElement.setAttribute === 'function') {
      document.documentElement.setAttribute('data-theme', initialTheme);
    }
  } catch (e) {}
document.addEventListener('DOMContentLoaded', async () => {
  let dataLastModified = '';
  let loadSuccess = false;
  let loadErrorMessage = '';
  const APP_DATA = {
    councils: [],
    meetings: [],
    ministries: {},
    categories: {},
    docTypes: {},
    initialWatchedCouncilIds: [],
    lastCrawlTime: '',
    dataLastModified: '',
    hasArchive: false,
    archiveFiles: [],
    totalMeetingsCount: 0,
    totalMaterialsCount: 0
  };

  function syncWindowDataGlobals(store) {
    window.COUNCILS = store.councils;
    window.MEETINGS = store.meetings;
    window.MINISTRIES = store.ministries;
    window.CATEGORIES = store.categories;
    window.DOC_TYPES = store.docTypes;
    window.INITIAL_WATCHED_COUNCIL_IDS = store.initialWatchedCouncilIds;
    window.LAST_CRAWL_TIME = store.lastCrawlTime;
    window.DATA_LAST_MODIFIED = store.dataLastModified;
    window.HAS_ARCHIVE = store.hasArchive;
    window.ARCHIVE_FILES = store.archiveFiles;
    window.TOTAL_MEETINGS_COUNT = store.totalMeetingsCount;
    window.TOTAL_MATERIALS_COUNT = store.totalMaterialsCount;
  }

  try {
    const res = await fetch('/data.json', { cache: 'no-cache' });
    if (!res.ok) throw new Error(`HTTP ${res.status}: Failed to load data.json`);
    dataLastModified = (res.headers && typeof res.headers.get === 'function') ? (res.headers.get('Last-Modified') || '') : '';
    const data = await res.json();
    APP_DATA.councils = (data.councils || []).filter(c => c.status !== 'pending');
    APP_DATA.meetings = data.meetings || [];
    APP_DATA.ministries = data.ministries || {};
    APP_DATA.categories = data.categories || {};
    APP_DATA.docTypes = data.docTypes || {};
    APP_DATA.initialWatchedCouncilIds = data.initialWatchedCouncilIds || [];
    APP_DATA.lastCrawlTime = data.lastCrawlTime || '';
    APP_DATA.dataLastModified = dataLastModified;
    APP_DATA.hasArchive = !!data.hasArchive;
    APP_DATA.archiveFiles = Array.isArray(data.archiveFiles) ? data.archiveFiles : (data.hasArchive ? ['data_archive.json'] : []);
    APP_DATA.totalMeetingsCount = typeof data.totalMeetingsCount === 'number' ? data.totalMeetingsCount : APP_DATA.meetings.length;
    APP_DATA.totalMaterialsCount = typeof data.totalMaterialsCount === 'number' ? data.totalMaterialsCount : 0;
    loadSuccess = true;
  } catch(e) {
    console.error('Data loading error:', e);
    loadErrorMessage = e.message || 'データ取得エラー';
  }
  syncWindowDataGlobals(APP_DATA);

  const COUNCILS = APP_DATA.councils;
  const MEETINGS = APP_DATA.meetings;
  const MINISTRIES = APP_DATA.ministries;
  const CATEGORIES = APP_DATA.categories;
  const DOC_TYPES = APP_DATA.docTypes;
  const INITIAL_WATCHED_COUNCIL_IDS = APP_DATA.initialWatchedCouncilIds;
  const LAST_CRAWL_TIME = APP_DATA.lastCrawlTime;
  const DATA_LAST_MODIFIED = APP_DATA.dataLastModified || dataLastModified;
  const validCouncilIdsSet = new Set(COUNCILS.map(c => c.id));

  const DEFAULT_CATEGORY_LABELS = {
    LIAISON: '関係閣僚会議',
    COUNCIL: '審議会',
    ADVISORY: '諮問会議',
    HQ: '推進本部',
    COMMITTEE: '委員会',
    SUBCOMMITTEE: '分科会',
    SECTION: '部会',
    PANEL: '有識者会議',
    STUDY: '検討会',
    STUDY_GROUP: '検討会',
    ROUNDTABLE: '懇談会',
    WORKING_GROUP: '作業部会',
    WG: '作業部会',
    EXPERT_COMMITTEE: '専門調査会',
    SPECIAL_COMMITTEE: '特別委員会',
    TASKFORCE: 'タスクフォース'
  };

  function getCategoryLabel(cat) {
    if (!cat || cat === 'ALL') return '';
    return CATEGORIES[cat] || DEFAULT_CATEGORY_LABELS[cat] || cat;
  }

  // --- STATE MANAGEMENT ---
  const state = {
    currentTab: 'main',
    viewMode: 'BY_COUNCIL',
    expandedCouncilIds: new Set(),
    focusedCouncilId: null,
    searchQuery: '',
    ministryFilter: 'ALL',
    categoryFilter: 'ALL',
    docTypeFilter: 'ALL',
    dateRangeFilter: 'PAST_YEAR',
    watchlistOnly: false,
    newArrivalOnly: false,
    sortBy: 'NEWEST',
    analyticsMetric: 'MEETINGS',
    analyticsFiscalYear: null,
    watchedCouncilIds: new Set(getStoredJson('pmhub_watched', INITIAL_WATCHED_COUNCIL_IDS).filter(id => validCouncilIdsSet.size === 0 || validCouncilIdsSet.has(id))),
    theme: getStoredItem('pmhub_theme', 'light'),
    enableAiSummary: getStoredItem('pmhub_enable_ai_summary', 'false') === 'true', // Default: false (Token cost control)
    activeModalMeeting: null,
    chartsInitialized: false
  };
  let isRestoringFromUrl = false;
  let pendingModalMeetingId = '';
  let pendingFocusCouncilId = '';
  const BASE_PAGE_TITLE = (typeof document !== 'undefined' && document.title)
    ? document.title
    : '政策会議ウォッチ | 日本政府 各種会議 資料集約ポータル';

  // Pre-group meetings by council ID for O(1) lookups
  const meetingsByCouncilMap = new Map();
  const meetingCounts = {};

  function addMeetingsToIndex(meetingsList) {
    for (let i = 0; i < meetingsList.length; i++) {
      const m = meetingsList[i];
      if (!meetingsByCouncilMap.has(m.councilId)) {
        meetingsByCouncilMap.set(m.councilId, []);
      }
      meetingsByCouncilMap.get(m.councilId).push(m);
      meetingCounts[m.councilId] = (meetingCounts[m.councilId] || 0) + 1;
    }
  }

  addMeetingsToIndex(MEETINGS);

  const councilPastYearCountCache = new Map();
  const councilsMap = new Map(COUNCILS.map(c => [c.id, c]));
  const councilsByIdMap = new Map(COUNCILS.map(c => [c.id, c.name]));
  function getMeetingCouncil(meeting) {
    if (!meeting) return null;
    return councilsMap.get(meeting.councilId) || null;
  }
  function getCouncilName(meeting) {
    if (!meeting) return '';
    const parent = getMeetingCouncil(meeting);
    return meeting.councilName || (parent && parent.name) || councilsByIdMap.get(meeting.councilId) || meeting.name || '';
  }
  function getMeetingMinistry(meeting) {
    if (!meeting) return '';
    const parent = getMeetingCouncil(meeting);
    return meeting.ministry || (parent && parent.ministry) || '';
  }
  function getMeetingCategory(meeting) {
    if (!meeting) return '';
    const parent = getMeetingCouncil(meeting);
    return meeting.category || (parent && parent.category) || 'COUNCIL';
  }

  // --- DOM ELEMENTS ---
  const el = {
    body: document.body,
    themeToggleBtn: document.getElementById('themeToggleBtn'),
    copyShareUrlBtn: document.getElementById('copyShareUrlBtn'),
    aiSummaryToggleBtn: document.getElementById('aiSummaryToggleBtn'),
    aiSummaryToggleLabel: document.getElementById('aiSummaryToggleLabel'),
    exportDataBtn: document.getElementById('exportDataBtn'),
    navTabs: document.querySelectorAll('.nav-tab'),
    viewPanels: document.querySelectorAll('.view-panel'),
    brandLogo: document.getElementById('brandLogo'),

    // Stats
    statTrackedCouncils: document.getElementById('statTrackedCouncils'),
    statTotalMeetings: document.getElementById('statTotalMeetings'),
    statTotalDocs: document.getElementById('statTotalDocs'),
    statLastUpdate: document.getElementById('statLastUpdate'),
    watchlistCount: document.getElementById('watchlistCount'),

    // Filter controls
    searchInput: document.getElementById('searchInput'),
    clearSearchBtn: document.getElementById('clearSearchBtn'),
    ministrySelect: document.getElementById('ministrySelect'),
    categorySelect: document.getElementById('categorySelect'),
    docTypeSelect: document.getElementById('docTypeSelect'),
    dateRangeSelect: document.getElementById('dateRangeSelect'),
    newArrivalFilterBtn: document.getElementById('newArrivalFilterBtn'),
    watchlistFilterBtn: document.getElementById('watchlistFilterBtn'),
    watchlistFilterBadge: document.getElementById('watchlistFilterBadge'),
    resetFiltersBtn: document.getElementById('resetFiltersBtn'),
    sortBySelect: document.getElementById('sortBySelect'),
    keywordChips: document.querySelectorAll('.keyword-chip'),
    activeFiltersBar: document.getElementById('activeFiltersBar'),
    activeTagsContainer: document.getElementById('activeTagsContainer'),
    resultsCount: document.getElementById('resultsCount'),

    // Loading & Error states
    loadingState: document.getElementById('loadingState'),
    errorState: document.getElementById('errorState'),
    errorMessage: document.getElementById('errorMessage'),
    retryLoadBtn: document.getElementById('retryLoadBtn'),
    archiveLoadingBanner: document.getElementById('archiveLoadingBanner'),

    // Mode toggle & Single council view
    heroStatsStrip: document.querySelector('.hero-stats-strip'),
    viewModeToggle: document.querySelector('.view-mode-toggle'),
    filterPanel: document.querySelector('.filter-panel'),
    modeByCouncilBtn: document.getElementById('modeByCouncilBtn'),
    modeByDateBtn: document.getElementById('modeByDateBtn'),
    byCouncilView: document.getElementById('byCouncilView'),
    byDateView: document.getElementById('byDateView'),
    singleCouncilBar: document.getElementById('singleCouncilBar'),
    backToAllCouncilsBtn: document.getElementById('backToAllCouncilsBtn'),

    // Timeline (BY_DATE mode)
    timelineFeed: document.getElementById('timelineFeed'),
    noResultsState: document.getElementById('noResultsState'),
    noResultsResetBtn: document.getElementById('noResultsResetBtn'),

    // Councils (BY_COUNCIL mode)
    councilsAccordionList: document.getElementById('councilsAccordionList'),

    // Watchlist
    watchlistActiveCount: document.getElementById('watchlistActiveCount'),
    watchlistItems: document.getElementById('watchlistItems'),
    copyRssBtn: document.getElementById('copyRssBtn'),
    rssUrlInput: document.getElementById('rssUrlInput'),

    // Modal
    documentModalOverlay: document.getElementById('documentModalOverlay'),
    modalCloseBtn: document.getElementById('modalCloseBtn'),
    modalBadges: document.getElementById('modalBadges'),
    modalTitle: document.getElementById('modalTitle'),
    modalMinistry: document.getElementById('modalMinistry'),
    modalDate: document.getElementById('modalDate'),
    modalSummary: document.getElementById('modalSummary'),
    modalAgenda: document.getElementById('modalAgenda'),
    modalDocsList: document.getElementById('modalDocsList'),
    copyCitationBtn: document.getElementById('copyCitationBtn'),
    copyModalShareUrlBtn: document.getElementById('copyModalShareUrlBtn'),
    modalOfficialLinkBtn: document.getElementById('modalOfficialLinkBtn'),

    // Toast
    toastContainer: document.getElementById('toastContainer')
  };

  // --- DYNAMICALLY POPULATE MINISTRY SELECT ---
  function populateMinistrySelect() {
    if (!el.ministrySelect || !window.MINISTRIES) return;
    el.ministrySelect.innerHTML = '';

    const allOption = document.createElement('option');
    allOption.value = 'ALL';
    allOption.textContent = 'すべての省庁・行政機関';
    el.ministrySelect.appendChild(allOption);

    const activeMinistryCodes = new Set();
    COUNCILS.forEach(c => {
      if (c && c.ministry) activeMinistryCodes.add(c.ministry);
    });
    MEETINGS.forEach(m => {
      const min = getMeetingMinistry(m);
      if (min) activeMinistryCodes.add(min);
    });

    const groups = {
      '府・省': [],
      '庁': [],
      '委員会': [],
      'その他': []
    };

    Object.values(window.MINISTRIES).forEach(min => {
      if (!activeMinistryCodes.has(min.code)) return;
      if (min.name.endsWith('府') || min.name.endsWith('省')) {
        groups['府・省'].push(min);
      } else if (min.name.endsWith('庁')) {
        groups['庁'].push(min);
      } else if (min.name.endsWith('委員会')) {
        groups['委員会'].push(min);
      } else {
        groups['その他'].push(min);
      }
    });

    ['府・省', '庁', '委員会', 'その他'].forEach(groupName => {
      if (groups[groupName].length === 0) return;
      const optgroup = document.createElement('optgroup');
      optgroup.label = groupName;
      groups[groupName].forEach(min => {
        const opt = document.createElement('option');
        opt.value = min.code;
        opt.textContent = `${min.name} (${min.code})`;
        optgroup.appendChild(opt);
      });
      el.ministrySelect.appendChild(optgroup);
    });
  }
  populateMinistrySelect();


  // --- PROGRESSIVE LOADING & ARCHIVE MANAGEMENT ---
  let isArchiveLoaded = false;
  let isArchiveLoading = false;

  async function fetchArchiveData(priority = false) {
    if (isArchiveLoaded || isArchiveLoading || !window.HAS_ARCHIVE) return;
    isArchiveLoading = true;
    if (priority && el.archiveLoadingBanner) {
      el.archiveLoadingBanner.classList.remove('hidden');
    }

    try {
      const archiveFiles = (Array.isArray(window.ARCHIVE_FILES) && window.ARCHIVE_FILES.length > 0)
        ? window.ARCHIVE_FILES
        : ['data_archive.json'];
      const shardResults = await Promise.all(archiveFiles.map(async (fname) => {
        const url = String(fname || '').startsWith('/') ? fname : `/${fname}`;
        const res = await fetch(url, { cache: 'no-cache' });
        if (!res.ok) throw new Error(`HTTP ${res.status}: Failed to load ${fname}`);
        const arcData = await res.json();
        return arcData.meetings || [];
      }));
      for (const archivedMeetings of shardResults) {
        if (archivedMeetings.length > 0) {
          MEETINGS.push(...archivedMeetings);
          addMeetingsToIndex(archivedMeetings);
        }
      }
      isArchiveLoaded = true;
    } catch (err) {
      console.warn('Failed to load archive JSON in background:', err);
    } finally {
      isArchiveLoading = false;
      if (el.archiveLoadingBanner) {
        el.archiveLoadingBanner.classList.add('hidden');
      }
      if (pendingModalMeetingId) {
        const resolvedMeeting = MEETINGS.find(m => m && m.id === pendingModalMeetingId);
        if (resolvedMeeting) {
          pendingModalMeetingId = '';
          openModal(resolvedMeeting);
        }
      }
      if (state.dateRangeFilter === 'ALL' || state.dateRangeFilter === 'PREV_YEAR' || pendingFocusCouncilId || isSingleCouncilMode()) {
        if (pendingFocusCouncilId) {
          pendingFocusCouncilId = '';
        }
        renderMainView();
      }
    }
  }

  function getBaseShareUrl() {
    try {
      const loc = window.location;
      if (!loc) return '';
      if (loc.origin && loc.origin !== 'null' && typeof loc.pathname === 'string') {
        return `${loc.origin}${loc.pathname}`;
      }
      if (loc.href) {
        return String(loc.href).split('?')[0].split('#')[0];
      }
    } catch (e) {}
    return '';
  }

  function buildShareUrl(overridePatch = null) {
    const base = getBaseShareUrl();
    const targetState = overridePatch
      ? {
          currentTab: 'main',
          viewMode: 'BY_COUNCIL',
          focusedCouncilId: null,
          expandedCouncilIds: null,
          activeModalMeeting: null,
          focusedMeetingId: null,
          searchQuery: '',
          ministryFilter: 'ALL',
          categoryFilter: 'ALL',
          docTypeFilter: 'ALL',
          dateRangeFilter: 'PAST_YEAR',
          sortBy: 'NEWEST',
          newArrivalOnly: false,
          watchlistOnly: false,
          analyticsMetric: 'MEETINGS',
          analyticsFiscalYear: null,
          ...overridePatch
        }
      : state;
    const query = serializeStateToSearchParams(targetState);
    return `${base}${query}`;
  }

  async function copyTextToClipboard(text) {
    if (!text) return false;
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (e) {}
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      if (ta.style) {
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
      }
      if (document.body && typeof document.body.appendChild === 'function') {
        document.body.appendChild(ta);
        if (typeof ta.select === 'function') ta.select();
        const ok = typeof document.execCommand === 'function' ? document.execCommand('copy') : false;
        if (typeof ta.remove === 'function') ta.remove();
        return ok;
      }
    } catch (e) {}
    return false;
  }

  function updateDocumentTitle() {
    if (typeof document === 'undefined') return;
    let suffix = '';
    if (state.activeModalMeeting) {
      suffix = state.activeModalMeeting.name || '';
    } else if (state.currentTab === 'watchlist') {
      suffix = 'ウォッチリスト';
    } else if (state.currentTab === 'analytics') {
      suffix = '統計';
    } else if (state.currentTab === 'about') {
      suffix = '仕様・収集方針';
    } else if (state.focusedCouncilId && councilsByIdMap.has(state.focusedCouncilId)) {
      suffix = councilsByIdMap.get(state.focusedCouncilId);
    } else if (state.ministryFilter !== 'ALL' && MINISTRIES[state.ministryFilter]) {
      suffix = MINISTRIES[state.ministryFilter].name || state.ministryFilter;
    } else if (state.searchQuery) {
      suffix = `検索: ${state.searchQuery}`;
    }
    document.title = suffix ? `${suffix} | 政策会議ウォッチ (PMHub)` : BASE_PAGE_TITLE;
  }

  function syncUrlWithState() {
    if (isRestoringFromUrl) return;
    updateDocumentTitle();
    try {
      if (typeof window === 'undefined' || !window.history || typeof window.history.replaceState !== 'function') {
        return;
      }
      const query = serializeStateToSearchParams(state);
      const pathName = (window.location && typeof window.location.pathname === 'string') ? window.location.pathname : '';
      const nextUrl = `${pathName}${query}` || './';
      window.history.replaceState(null, '', nextUrl);
    } catch (e) {}
  }

  function syncControlsFromState() {
    if (el.searchInput) el.searchInput.value = state.searchQuery;
    if (el.clearSearchBtn) el.clearSearchBtn.classList.toggle('hidden', state.searchQuery === '');
    if (el.ministrySelect) el.ministrySelect.value = state.ministryFilter;
    if (el.categorySelect) el.categorySelect.value = state.categoryFilter;
    if (el.docTypeSelect) el.docTypeSelect.value = state.docTypeFilter;
    if (el.dateRangeSelect) el.dateRangeSelect.value = state.dateRangeFilter;
    if (el.sortBySelect) el.sortBySelect.value = state.sortBy;
    if (el.newArrivalFilterBtn) el.newArrivalFilterBtn.classList.toggle('active', Boolean(state.newArrivalOnly));
    if (el.watchlistFilterBtn) el.watchlistFilterBtn.classList.toggle('active', Boolean(state.watchlistOnly));
    if (el.modeByCouncilBtn) el.modeByCouncilBtn.classList.toggle('active', state.viewMode === 'BY_COUNCIL');
    if (el.modeByDateBtn) el.modeByDateBtn.classList.toggle('active', state.viewMode === 'BY_DATE');
    if (el.byCouncilView) el.byCouncilView.classList.toggle('hidden', state.viewMode !== 'BY_COUNCIL');
    if (el.byDateView) el.byDateView.classList.toggle('hidden', state.viewMode !== 'BY_DATE');
  }

  function focusCouncilCard(councilId) {
    if (!councilId || typeof document === 'undefined') return;
    const cardEl = document.getElementById(`council-card-${councilId}`);
    if (!cardEl) return;
    if (cardEl.classList && typeof cardEl.classList.add === 'function') {
      cardEl.classList.add('council-card-highlight');
    }
    if (typeof cardEl.scrollIntoView === 'function') {
      try {
        cardEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
      } catch (e) {
        try { cardEl.scrollIntoView(); } catch (e2) {}
      }
    }
  }

  function isSingleCouncilMode() {
    return Boolean(state.currentTab === 'main' && state.focusedCouncilId);
  }

  function syncSingleCouncilModeUI() {
    const active = isSingleCouncilMode();
    if (el.body && el.body.classList) {
      el.body.classList.toggle('single-council-mode', active);
    }
    if (el.heroStatsStrip && el.heroStatsStrip.classList) {
      el.heroStatsStrip.classList.toggle('hidden', active);
    }
    if (el.viewModeToggle && el.viewModeToggle.classList) {
      el.viewModeToggle.classList.toggle('hidden', active);
    }
    if (el.filterPanel && el.filterPanel.classList) {
      el.filterPanel.classList.toggle('hidden', active);
    }
    if (el.singleCouncilBar && el.singleCouncilBar.classList) {
      el.singleCouncilBar.classList.toggle('hidden', !active);
    }
  }

  function exitSingleCouncilMode({ rerender = true } = {}) {
    state.focusedCouncilId = null;
    pendingFocusCouncilId = '';
    state.expandedCouncilIds.clear();
    syncSingleCouncilModeUI();
    if (rerender) {
      renderMainView();
    } else {
      syncUrlWithState();
    }
  }

  function applyUrlStateFromLocation(isInitial = false) {
    const searchStr = (typeof window !== 'undefined' && window.location && window.location.search) ? window.location.search : '';
    const parsed = parseSearchParamsToState(searchStr);

    isRestoringFromUrl = true;
    try {
      state.currentTab = parsed.currentTab;
      state.viewMode = parsed.viewMode;
      state.searchQuery = parsed.searchQuery;
      state.ministryFilter = (parsed.ministryFilter !== 'ALL' && Object.keys(MINISTRIES).length > 0 && !MINISTRIES[parsed.ministryFilter])
        ? 'ALL'
        : parsed.ministryFilter;
      state.categoryFilter = parsed.categoryFilter;
      state.docTypeFilter = parsed.docTypeFilter;
      state.dateRangeFilter = parsed.dateRangeFilter;
      state.sortBy = parsed.sortBy;
      state.newArrivalOnly = parsed.newArrivalOnly;
      state.watchlistOnly = parsed.watchlistOnly;
      state.analyticsMetric = parsed.analyticsMetric;
      if (parsed.analyticsFiscalYear) {
        state.analyticsFiscalYear = parsed.analyticsFiscalYear;
      }

      state.expandedCouncilIds.clear();
      state.focusedCouncilId = null;
      pendingFocusCouncilId = '';
      pendingModalMeetingId = '';

      if (parsed.councilId) {
        state.currentTab = 'main';
        state.viewMode = 'BY_COUNCIL';
        state.focusedCouncilId = parsed.councilId;
        if (councilsMap.has(parsed.councilId)) {
          state.expandedCouncilIds.add(parsed.councilId);
          if (window.HAS_ARCHIVE && !isArchiveLoaded) {
            pendingFocusCouncilId = parsed.councilId;
          }
        }
      }

      syncControlsFromState();
      syncSingleCouncilModeUI();

      if (state.currentTab !== 'main') {
        switchTab(state.currentTab);
      } else if (!isInitial) {
        switchTab('main');
      }

      renderMainView();

      if (parsed.meetingId) {
        const targetMeeting = MEETINGS.find(m => m && m.id === parsed.meetingId);
        if (targetMeeting) {
          openModal(targetMeeting);
        } else if (window.HAS_ARCHIVE && !isArchiveLoaded) {
          pendingModalMeetingId = parsed.meetingId;
        }
      } else if (!isInitial && state.activeModalMeeting) {
        closeModal();
      }
    } finally {
      isRestoringFromUrl = false;
    }
    updateDocumentTitle();
  }

  // --- INITIALIZATION ---
  initTheme();
  if (el.dateRangeSelect) el.dateRangeSelect.value = state.dateRangeFilter;
  if (el.sortBySelect) el.sortBySelect.value = state.sortBy;
  setupEventListeners();

  if (!loadSuccess) {
    if (el.loadingState) el.loadingState.classList.add('hidden');
    if (el.errorState) el.errorState.classList.remove('hidden');
    if (el.errorMessage && loadErrorMessage) {
      el.errorMessage.textContent = `データの取得に失敗しました: ${loadErrorMessage}`;
    }
    if (el.retryLoadBtn) {
      el.retryLoadBtn.addEventListener('click', () => {
        window.location.reload();
      });
    }
  } else {
    if (el.loadingState) el.loadingState.classList.add('hidden');
    if (el.byCouncilView) el.byCouncilView.classList.remove('hidden');
    updateHeroStats();
    applyUrlStateFromLocation(true);
    renderWatchlist();

    const needsPriorityArchive = Boolean(
      pendingModalMeetingId ||
      pendingFocusCouncilId ||
      state.dateRangeFilter === 'ALL' ||
      state.dateRangeFilter === 'PREV_YEAR'
    );

    // Trigger progressive background fetch for archive
    if (window.HAS_ARCHIVE) {
      if (needsPriorityArchive) {
        fetchArchiveData(true);
      } else if (typeof requestIdleCallback === 'function') {
        requestIdleCallback(() => fetchArchiveData(false), { timeout: 2000 });
      } else {
        setTimeout(() => fetchArchiveData(false), 600);
      }
    }
  }

  // --- THEME HANDLER ---
  function initTheme() {
    document.documentElement.setAttribute('data-theme', state.theme);
    el.body.setAttribute('data-theme', state.theme);
  }

  function toggleTheme() {
    state.theme = state.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', state.theme);
    el.body.setAttribute('data-theme', state.theme);
    setStoredItem('pmhub_theme', state.theme);
    if (state.currentTab === 'analytics' && typeof renderCharts === 'function') {
      renderCharts();
    }
    showToast(`テーマを${state.theme === 'dark' ? 'ダーク' : 'ライト'}モードに切り替えました`);
  }

  // --- AI SUMMARY FEATURE FLAG TOGGLE ---
  function toggleAiSummaryFeature() {
    state.enableAiSummary = !state.enableAiSummary;
    setStoredItem('pmhub_enable_ai_summary', String(state.enableAiSummary));
    updateAiSummaryButtonUI();
    renderMainView();
    showToast(`AI要約表示を ${state.enableAiSummary ? 'ON (有効)' : 'OFF (無効 / Tokenコスト制御)'} に切り替えました`);
  }

  function updateAiSummaryButtonUI() {
    if (!el.aiSummaryToggleLabel) return;
    if (state.enableAiSummary) {
      el.aiSummaryToggleLabel.textContent = 'AI要約: ON';
      el.aiSummaryToggleBtn.style.background = 'rgba(16, 185, 129, 0.2)';
      el.aiSummaryToggleBtn.style.borderColor = '#10b981';
      el.aiSummaryToggleBtn.style.color = '#10b981';
    } else {
      el.aiSummaryToggleLabel.textContent = 'AI要約: OFF';
      el.aiSummaryToggleBtn.style.background = 'var(--bg-secondary)';
      el.aiSummaryToggleBtn.style.borderColor = 'var(--border-color)';
      el.aiSummaryToggleBtn.style.color = 'var(--text-secondary)';
    }
  }

  // --- HERO STATS ---
  function updateHeroStats() {
    el.statTrackedCouncils.textContent = COUNCILS.length;
    el.statTotalMeetings.textContent = (typeof window.TOTAL_MEETINGS_COUNT === 'number' && window.TOTAL_MEETINGS_COUNT > 0)
      ? window.TOTAL_MEETINGS_COUNT
      : MEETINGS.length;
    
    const totalDocs = (typeof window.TOTAL_MATERIALS_COUNT === 'number' && window.TOTAL_MATERIALS_COUNT > 0)
      ? window.TOTAL_MATERIALS_COUNT
      : MEETINGS.reduce((sum, m) => sum + (m.materials ? m.materials.length : 0), 0);
    el.statTotalDocs.textContent = totalDocs;
    el.watchlistCount.textContent = state.watchedCouncilIds.size;
    if (el.watchlistActiveCount) {
      el.watchlistActiveCount.textContent = state.watchedCouncilIds.size;
    }

    if (el.statLastUpdate) {
      if (typeof LAST_CRAWL_TIME !== 'undefined' && LAST_CRAWL_TIME) {
        el.statLastUpdate.textContent = formatDate(LAST_CRAWL_TIME);
      } else if (typeof DATA_LAST_MODIFIED !== 'undefined' && DATA_LAST_MODIFIED) {
        el.statLastUpdate.textContent = formatDate(DATA_LAST_MODIFIED);
      } else {
        el.statLastUpdate.textContent = '—';
      }
    }
  }

  // --- EVENT LISTENERS ---
  function copyCouncilShareUrl(cid) {
    if (!cid) return;
    const shareUrl = buildShareUrl({ focusedCouncilId: cid });
    copyTextToClipboard(shareUrl).then((ok) => {
      showToast(ok ? '会議体の直リンクURLをコピーしました 🔗' : 'URLのコピーに失敗しました');
    });
  }

  function copyMeetingShareUrl(mid) {
    if (!mid) return;
    const mObj = MEETINGS.find(m => m && m.id === mid);
    const shareUrl = buildShareUrl({
      focusedCouncilId: (mObj && mObj.councilId) || null,
      focusedMeetingId: mid
    });
    copyTextToClipboard(shareUrl).then((ok) => {
      showToast(ok ? '開催回の直リンクURLをコピーしました 🔗' : 'URLのコピーに失敗しました');
    });
  }

  function bindHeaderAndNavEvents() {
    el.themeToggleBtn.addEventListener('click', toggleTheme);

    if (el.aiSummaryToggleBtn) {
      updateAiSummaryButtonUI();
      el.aiSummaryToggleBtn.addEventListener('click', toggleAiSummaryFeature);
    }

    el.brandLogo.addEventListener('click', () => {
      switchTab('main');
      resetFilters();
    });

    el.navTabs.forEach(tab => {
      tab.addEventListener('click', () => {
        const tabName = tab.getAttribute('data-tab');
        switchTab(tabName);
      });
    });

    if (el.modeByCouncilBtn) {
      el.modeByCouncilBtn.addEventListener('click', () => switchViewMode('BY_COUNCIL'));
    }
    if (el.modeByDateBtn) {
      el.modeByDateBtn.addEventListener('click', () => switchViewMode('BY_DATE'));
    }

    if (el.backToAllCouncilsBtn) {
      el.backToAllCouncilsBtn.addEventListener('click', () => {
        exitSingleCouncilMode({ rerender: true });
      });
    }
  }

  function bindFilterAndSearchEvents() {
    let searchDebounceTimer = null;
    el.searchInput.addEventListener('input', (e) => {
      state.searchQuery = e.target.value.trim();
      el.clearSearchBtn.classList.toggle('hidden', state.searchQuery === '');
      if (e && e.isTrusted) {
        clearTimeout(searchDebounceTimer);
        searchDebounceTimer = setTimeout(() => {
          renderMainView();
        }, 150);
      } else {
        renderMainView();
      }
    });

    el.clearSearchBtn.addEventListener('click', () => {
      clearTimeout(searchDebounceTimer);
      el.searchInput.value = '';
      state.searchQuery = '';
      el.clearSearchBtn.classList.add('hidden');
      renderMainView();
    });

    el.ministrySelect.addEventListener('change', (e) => {
      state.ministryFilter = e.target.value;
      renderMainView();
    });

    el.categorySelect.addEventListener('change', (e) => {
      state.categoryFilter = e.target.value;
      renderMainView();
    });

    el.docTypeSelect.addEventListener('change', (e) => {
      state.docTypeFilter = e.target.value;
      renderMainView();
    });

    el.dateRangeSelect.addEventListener('change', (e) => {
      state.dateRangeFilter = e.target.value;
      if ((state.dateRangeFilter === 'ALL' || state.dateRangeFilter === 'PREV_YEAR') && !isArchiveLoaded) {
        fetchArchiveData(true);
      }
      renderMainView();
    });

    el.resetFiltersBtn.addEventListener('click', resetFilters);
    if (el.noResultsResetBtn) el.noResultsResetBtn.addEventListener('click', resetFilters);

    if (el.newArrivalFilterBtn) {
      el.newArrivalFilterBtn.addEventListener('click', () => {
        state.newArrivalOnly = !state.newArrivalOnly;
        if (state.newArrivalOnly) {
          el.newArrivalFilterBtn.classList.add('active');
          showToast('最新クロールの新着（会議体・開催回）に絞り込みました ✨');
        } else {
          el.newArrivalFilterBtn.classList.remove('active');
          showToast('全件表示に戻しました');
        }
        renderMainView();
      });
    }

    if (el.watchlistFilterBtn) {
      el.watchlistFilterBtn.addEventListener('click', () => {
        state.watchlistOnly = !state.watchlistOnly;
        if (state.watchlistOnly) {
          el.watchlistFilterBtn.classList.add('active');
          if (state.watchedCouncilIds.size === 0) {
            showToast('現在ウォッチ中の会議体がありません。「ウォッチ」ボタンで会議体を登録してください');
          } else {
            showToast(`ウォッチ対象 (${state.watchedCouncilIds.size}件) に絞り込みました ⭐`);
          }
        } else {
          el.watchlistFilterBtn.classList.remove('active');
          showToast('全件表示に戻しました');
        }
        renderMainView();
      });
    }

    el.sortBySelect.addEventListener('change', (e) => {
      state.sortBy = e.target.value;
      renderMainView();
    });

    el.keywordChips.forEach(chip => {
      chip.addEventListener('click', () => {
        const kw = chip.getAttribute('data-keyword');
        if (state.searchQuery === kw) {
          state.searchQuery = '';
          el.searchInput.value = '';
          chip.classList.remove('active');
        } else {
          state.searchQuery = kw;
          el.searchInput.value = kw;
          el.keywordChips.forEach(c => c.classList.remove('active'));
          chip.classList.add('active');
        }
        el.clearSearchBtn.classList.toggle('hidden', state.searchQuery === '');
        renderMainView();
      });
    });
  }

  function bindShareAndExportEvents() {
    el.exportDataBtn.addEventListener('click', exportFilteredData);

    if (el.copyShareUrlBtn) {
      el.copyShareUrlBtn.addEventListener('click', async () => {
        const shareUrl = buildShareUrl();
        const copied = await copyTextToClipboard(shareUrl);
        showToast(copied ? '現在の表示状態のURLをクリップボードにコピーしました 🔗' : 'URLのコピーに失敗しました');
      });
    }

    if (el.copyModalShareUrlBtn) {
      el.copyModalShareUrlBtn.addEventListener('click', async () => {
        if (!state.activeModalMeeting) return;
        const m = state.activeModalMeeting;
        const shareUrl = buildShareUrl({
          councilId: null,
          focusedCouncilId: m.councilId || null,
          activeModalMeeting: m
        });
        const copied = await copyTextToClipboard(shareUrl);
        showToast(copied ? 'この開催回の直リンクURLをコピーしました 🔗' : 'URLのコピーに失敗しました');
      });
    }

    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('popstate', () => {
        applyUrlStateFromLocation(false);
      });
    }

    if (el.copyRssBtn) {
      el.copyRssBtn.addEventListener('click', () => {
        navigator.clipboard.writeText(el.rssUrlInput.value);
        showToast('RSS連携URLをクリップボードにコピーしました');
      });
    }

    if (el.copyCitationBtn) {
      el.copyCitationBtn.addEventListener('click', copyCitationText);
    }
  }

  function bindModalEvents() {
    el.modalCloseBtn.addEventListener('click', closeModal);
    el.documentModalOverlay.addEventListener('click', (e) => {
      if (e.target === el.documentModalOverlay) closeModal();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && el.documentModalOverlay && !el.documentModalOverlay.classList.contains('hidden')) {
        closeModal();
      }
    });
  }

  function bindAnalyticsEvents() {
    const ministryMetricBtnGroup = document.getElementById('ministryMetricBtnGroup');
    if (ministryMetricBtnGroup) {
      ministryMetricBtnGroup.addEventListener('click', (e) => {
        const metricBtn = e.target && e.target.closest ? e.target.closest('.btn-chart-metric[data-metric]') : null;
        if (!metricBtn) return;
        const metric = metricBtn.getAttribute('data-metric');
        if (metric && typeof window.setMinistryChartMetric === 'function') {
          window.setMinistryChartMetric(metric);
        }
      });
    }

    const analyticsFySelect = document.getElementById('analyticsFiscalYearSelect');
    if (analyticsFySelect) {
      analyticsFySelect.addEventListener('change', (e) => {
        if (typeof window.setAnalyticsFiscalYear === 'function') {
          window.setAnalyticsFiscalYear(e.target.value);
        }
      });
    }
  }

  function bindDelegatedDocumentEvents() {
    // Delegated UI interactions (replaces inline onclick/onkeydown handlers for CSP compliance)
    document.addEventListener('click', (e) => {
      const target = e.target;
      if (!target || typeof target.closest !== 'function') return;

      if (target.closest('.inline-link-icon')) {
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        return;
      }

      const exitSingleBtn = target.closest('[data-exit-single-council]');
      if (exitSingleBtn) {
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        exitSingleCouncilMode({ rerender: true });
        return;
      }

      const watchlistBtn = target.closest('[data-watchlist-council-id]');
      if (watchlistBtn) {
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        const cid = watchlistBtn.getAttribute('data-watchlist-council-id');
        if (cid && typeof window.toggleWatchlist === 'function') {
          window.toggleWatchlist(cid);
        }
        return;
      }

      const tagRemoveBtn = target.closest('.active-tag-remove[data-filter-tag-key]');
      if (tagRemoveBtn) {
        const key = tagRemoveBtn.getAttribute('data-filter-tag-key');
        if (key && typeof window.removeFilterTag === 'function') {
          window.removeFilterTag(key);
        }
        return;
      }

      const matToggleBtn = target.closest('.materials-toggle-btn[data-meeting-id]');
      if (matToggleBtn) {
        const mid = matToggleBtn.getAttribute('data-meeting-id');
        if (typeof window.toggleMaterialsAccordion === 'function') {
          window.toggleMaterialsAccordion(matToggleBtn, mid);
        }
        return;
      }

      const shareCouncilBtn = target.closest('[data-share-council-id]');
      if (shareCouncilBtn) {
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        copyCouncilShareUrl(shareCouncilBtn.getAttribute('data-share-council-id'));
        return;
      }

      const shareMeetingBtn = target.closest('[data-share-meeting-id]');
      if (shareMeetingBtn) {
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        copyMeetingShareUrl(shareMeetingBtn.getAttribute('data-share-meeting-id'));
        return;
      }

      const councilHeader = target.closest('.council-accordion-header[data-council-id]');
      if (councilHeader) {
        const cid = councilHeader.getAttribute('data-council-id');
        if (cid && typeof window.toggleCouncilAccordion === 'function') {
          window.toggleCouncilAccordion(cid);
        }
      }
    });

    document.addEventListener('keydown', (e) => {
      const target = e.target;
      if (!target || typeof target.closest !== 'function') return;

      const shareCouncilBtn = target.closest('[data-share-council-id]');
      if (shareCouncilBtn) {
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        copyCouncilShareUrl(shareCouncilBtn.getAttribute('data-share-council-id'));
        return;
      }

      const shareMeetingBtn = target.closest('[data-share-meeting-id]');
      if (shareMeetingBtn) {
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        copyMeetingShareUrl(shareMeetingBtn.getAttribute('data-share-meeting-id'));
        return;
      }

      const councilHeader = target.closest('.council-accordion-header[data-council-id]');
      if (councilHeader) {
        const cid = councilHeader.getAttribute('data-council-id');
        if (cid && typeof window.handleCouncilAccordionKeydown === 'function') {
          window.handleCouncilAccordionKeydown(e, cid);
        }
      }
    });
  }

  function setupEventListeners() {
    bindHeaderAndNavEvents();
    bindFilterAndSearchEvents();
    bindShareAndExportEvents();
    bindModalEvents();
    bindAnalyticsEvents();
    bindDelegatedDocumentEvents();
  }

  // --- TAB SWITCHING ---
  function switchTab(tabName) {
    const wasSingleCouncil = Boolean(state.focusedCouncilId);
    if (!isRestoringFromUrl && wasSingleCouncil) {
      state.focusedCouncilId = null;
      pendingFocusCouncilId = '';
      state.expandedCouncilIds.clear();
    }
    state.currentTab = tabName;
    
    el.navTabs.forEach(t => {
      t.classList.toggle('active', t.getAttribute('data-tab') === tabName);
    });

    el.viewPanels.forEach(panel => {
      panel.classList.remove('active');
    });

    const activePanel = document.getElementById(`view${capitalize(tabName)}`);
    if (activePanel) {
      activePanel.classList.add('active');
    }

    if (tabName === 'analytics') {
      renderCharts();
    }

    if (!isRestoringFromUrl && typeof window.scrollTo === 'function') {
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
    if (!isRestoringFromUrl && wasSingleCouncil) {
      renderMainView();
    } else {
      syncSingleCouncilModeUI();
      syncUrlWithState();
    }
  }

  // --- VIEW MODE SWITCHING ---
  function switchViewMode(mode) {
    if (state.viewMode === mode) return;
    state.viewMode = mode;

    // Toggle mode buttons
    if (el.modeByCouncilBtn) el.modeByCouncilBtn.classList.toggle('active', mode === 'BY_COUNCIL');
    if (el.modeByDateBtn) el.modeByDateBtn.classList.toggle('active', mode === 'BY_DATE');

    // Toggle view containers
    if (el.byCouncilView) el.byCouncilView.classList.toggle('hidden', mode !== 'BY_COUNCIL');
    if (el.byDateView) el.byDateView.classList.toggle('hidden', mode !== 'BY_DATE');

    renderMainView();
  }

  // --- MAIN VIEW DISPATCHER ---
  function renderMainView() {
    syncSingleCouncilModeUI();
    updateFilterOptionsVisibility();
    if (isSingleCouncilMode()) {
      if (el.byCouncilView) el.byCouncilView.classList.remove('hidden');
      if (el.byDateView) el.byDateView.classList.add('hidden');
      renderByCouncilView();
    } else if (state.viewMode === 'BY_COUNCIL') {
      if (el.byCouncilView) el.byCouncilView.classList.remove('hidden');
      if (el.byDateView) el.byDateView.classList.add('hidden');
      renderByCouncilView();
    } else {
      if (el.byCouncilView) el.byCouncilView.classList.add('hidden');
      if (el.byDateView) el.byDateView.classList.remove('hidden');
      renderByDateView();
    }
    syncUrlWithState();
  }


  // --- FILTER & TIMELINE ENGINE ---
  function resetFilters() {
    state.searchQuery = '';
    state.ministryFilter = 'ALL';
    state.categoryFilter = 'ALL';
    state.docTypeFilter = 'ALL';
    state.dateRangeFilter = 'ALL';
    state.watchlistOnly = false;
    state.newArrivalOnly = false;
    state.sortBy = 'NEWEST';
    state.focusedCouncilId = null;
    state.expandedCouncilIds.clear();

    el.searchInput.value = '';
    el.clearSearchBtn.classList.add('hidden');
    el.ministrySelect.value = 'ALL';
    el.categorySelect.value = 'ALL';
    el.docTypeSelect.value = 'ALL';
    el.dateRangeSelect.value = 'ALL';
    el.sortBySelect.value = 'NEWEST';

    if (el.newArrivalFilterBtn) {
      el.newArrivalFilterBtn.classList.remove('active');
    }
    if (el.watchlistFilterBtn) {
      el.watchlistFilterBtn.classList.remove('active');
    }

    el.keywordChips.forEach(c => c.classList.remove('active'));

    renderMainView();
    showToast('検索・絞り込み条件をクリアしました');
  }

  // --- DATE REFERENCE & PAST YEAR HELPERS ---
  function getReferenceDate() {
    // 基準日をユーザーアクセス時の現在時刻とする
    return new Date();
  }

  function getCouncilPastYearCount(council) {
    if (!council || !council.id) return 0;
    if (councilPastYearCountCache.has(council.id)) {
      return councilPastYearCountCache.get(council.id);
    }
    const councilMeetings = meetingsByCouncilMap.get(council.id) || [];
    const meetingsWithDates = councilMeetings.filter(m => m.date && m.date !== '-');
    let count = 0;
    if (meetingsWithDates.length > 0) {
      const refDate = getReferenceDate();
      const oneYearAgo = new Date(refDate);
      oneYearAgo.setFullYear(oneYearAgo.getFullYear() - 1);
      meetingsWithDates.forEach(m => {
        const d = new Date(m.date.replace(/-/g, '/'));
        if (!isNaN(d.getTime()) && d >= oneYearAgo && d <= refDate) {
          count++;
        }
      });
    } else if (typeof council.pastYearCount === 'number') {
      count = council.pastYearCount;
    } else if (typeof council.pastYearCount === 'string') {
      const parsed = parseInt(council.pastYearCount.replace(/[^0-9]/g, ''), 10);
      count = !isNaN(parsed) ? parsed : 0;
    }
    councilPastYearCountCache.set(council.id, count);
    return count;
  }

  function getMeetingSearchText(meeting) {
    if (meeting._searchTextCache !== undefined) {
      return meeting._searchTextCache;
    }
    const cName = councilsByIdMap.get(meeting.councilId) || '';
    const parts = [
      meeting.name || '',
      cName,
      meeting.summary || '',
      (meeting.tags || []).join(' '),
      (meeting.agenda || []).join(' '),
      (meeting.materials || []).map(m => m.name || '').join(' ')
    ];
    const text = normalizeForSearch(parts.join(' '));
    meeting._searchTextCache = text;
    return text;
  }

  function meetingMatchesFilters(meeting, ignoreField = null) {
    // New Arrival filter (Drop 76 / 要件1)
    if (state.newArrivalOnly && !meeting.isNewlyDiscovered) {
      return false;
    }

    // Watchlist filter
    if (state.watchlistOnly && !state.watchedCouncilIds.has(meeting.councilId)) {
      return false;
    }

    // Free word search (Optimized via memoized search index)
    if (state.searchQuery) {
      const queries = normalizeForSearch(state.searchQuery).split(/[\s　]+/).filter(k => k);
      const text = getMeetingSearchText(meeting);
      const match = queries.every(q => text.includes(q));
      if (!match) return false;
    }

    // Ministry filter
    if (ignoreField !== 'ministry' && state.ministryFilter !== 'ALL' && getMeetingMinistry(meeting) !== state.ministryFilter) {
      return false;
    }

    // Category filter
    if (ignoreField !== 'category' && state.categoryFilter !== 'ALL' && getMeetingCategory(meeting) !== state.categoryFilter) {
      return false;
    }

    // Doc Type filter
    if (!meetingMatchesDocType(meeting, state.docTypeFilter)) {
      return false;
    }

    // Date Range filter
    if (state.dateRangeFilter !== 'ALL') {
      const refDate = getReferenceDate();
      if (!isMeetingInDateRange(meeting, state.dateRangeFilter, refDate)) {
        return false;
      }
    }

    return true;
  }

  function filterMeetings() {
    return MEETINGS.filter(meeting => meetingMatchesFilters(meeting));
  }

  function renderByDateView() {
    const filtered = filterMeetings();
    const sorted = sortMeetings(filtered, state.sortBy, meetingCounts);

    // Active Filter Tags Bar update
    renderActiveFilterTags(filtered.length);

    if (sorted.length === 0) {
      el.timelineFeed.innerHTML = '';
      el.noResultsState.classList.remove('hidden');
      return;
    }

    el.noResultsState.classList.add('hidden');
    el.timelineFeed.innerHTML = sorted.map(meeting => createTimelineCardHTML(meeting)).join('');
  }

  function renderActiveFilterTags(count) {
    const activeTags = [];

    if (state.searchQuery) activeTags.push({ label: `検索: "${state.searchQuery}"`, key: 'search' });
    if (state.newArrivalOnly) activeTags.push({ label: '✨ 新着のみ', key: 'newArrivalOnly' });
    if (state.watchlistOnly) activeTags.push({ label: '⭐ ウォッチ対象のみ', key: 'watchlistOnly' });
    if (state.ministryFilter !== 'ALL') activeTags.push({ label: `省庁: ${MINISTRIES[state.ministryFilter]?.name || state.ministryFilter}`, key: 'ministry' });
    if (state.categoryFilter !== 'ALL') activeTags.push({ label: `会議種別: ${getCategoryLabel(state.categoryFilter)}`, key: 'category' });
    if (state.docTypeFilter !== 'ALL') {
      const docTypeLabels = {
        MINUTES: '議事録・要旨あり',
        MATERIALS: '配付資料あり'
      };
      const labelText = docTypeLabels[state.docTypeFilter] || state.docTypeFilter;
      activeTags.push({ label: `資料: ${labelText}`, key: 'docType' });
    }
    if (state.dateRangeFilter !== 'ALL') {
      const dateLabels = {
        'PAST_YEAR': '直近1年間',
        'YEAR': '今年度',
        'PREV_YEAR': '昨年度',
        '7D': '直近7日間',
        '30D': '直近30日間',
        '90D': '直近90日間'
      };
      activeTags.push({ label: `期間: ${dateLabels[state.dateRangeFilter] || state.dateRangeFilter}`, key: 'dateRange' });
    }

    el.activeFiltersBar.classList.remove('hidden');
    el.resultsCount.textContent = `ヒット件数: ${count} 件`;
    if (activeTags.length > 0) {
      el.activeTagsContainer.innerHTML = activeTags.map(tag => `
        <span class="active-tag">
          ${escapeHtml(tag.label)}
          <span class="active-tag-remove" data-filter-tag-key="${escapeHtml(tag.key)}">&times;</span>
        </span>
      `).join('');
    } else {
      el.activeTagsContainer.innerHTML = '<span class="active-tag">条件なし（全表示）</span>';
    }
  }

  window.toggleMaterialsAccordion = function(btn, meetingId) {
    // btn: ボタン DOM 要素（アコーディオン開閉トグル）
    const accordionEl = btn && btn.closest ? btn.closest('.materials-accordion') : null;
    if (!accordionEl) return;

    const contentEl = accordionEl.querySelector('.materials-collapse-content');
    const arrowEl = accordionEl.querySelector('.toggle-arrow');
    if (!contentEl) return;

    const isHidden = contentEl.classList.contains('hidden');
    accordionEl.classList.toggle('expanded', isHidden);
    if (isHidden) {
      contentEl.classList.remove('hidden');
      if (btn && btn.setAttribute) btn.setAttribute('aria-expanded', 'true');
      if (arrowEl) {
        arrowEl.textContent = '▲';
        arrowEl.style.transform = 'rotate(180deg)';
      }
    } else {
      contentEl.classList.add('hidden');
      if (btn && btn.setAttribute) btn.setAttribute('aria-expanded', 'false');
      if (arrowEl) {
        arrowEl.textContent = '▼';
        arrowEl.style.transform = 'rotate(0deg)';
      }
    }
  };

  function renderMaterialsAccordionHTML(materials, meetingId, officialUrl, label = '資料リストを開く', emptyText = '配付資料はありません') {
    // 一次ソースと同じ場所へのリンクを除外
    const filteredMaterials = (materials || []).filter(mat => {
      if (officialUrl && mat.url === officialUrl) return false;
      if (mat.name && (mat.name.includes('一次ソース') || mat.name.includes('公式ポータル') || mat.name.includes('公式ページ'))) return false;
      return true;
    });

    const hasMaterials = filteredMaterials.length > 0;

    const listItems = hasMaterials ? filteredMaterials.map(mat => {
      const isPrivate = Boolean(mat.isPrivate || mat.type === '非公開' || mat.url === '#');
      const docType = mat.type || (mat.url && mat.url.toLowerCase().endsWith('.pdf') ? 'PDF' : (mat.url ? 'HTML' : 'PDF'));
      const icon = isPrivate ? '🔒' : (docType === 'PDF' ? '📄' : '🌐');
      
      return `
        <li class="material-item-row">
          <div class="material-item-left">
            <span class="material-icon">${icon}</span>
            ${isPrivate ? `
              <span class="material-name-link text-muted" style="text-decoration:none;">${escapeHtml(mat.name)}</span>
            ` : `
              <a href="${escapeHtml(sanitizeUrl(mat.url))}" target="_blank" rel="noopener noreferrer" class="material-name-link">
                ${escapeHtml(mat.name)}
              </a>
            `}
          </div>
          <div class="material-item-right">
            ${isPrivate ? `
              <span class="badge-private">非公開</span>
            ` : (mat.size && mat.size !== 'PDF' && mat.size !== '-' && mat.size !== 'HTML' ? `
              <span class="badge-file-size">${escapeHtml(mat.size)}</span>
            ` : '')}
          </div>
        </li>
      `;
    }).join('') : `
      <li class="material-item-empty">
        <span class="text-muted">${emptyText}</span>
      </li>
    `;

    return `
      <div class="materials-accordion">
        <button class="materials-toggle-btn" data-meeting-id="${escapeHtml(meetingId)}" type="button" aria-expanded="false" aria-controls="materials-content-${meetingId}">
          <div class="materials-toggle-left">
            <span>📂 ${escapeHtml(label)}</span>
            <span class="materials-badge-count ${hasMaterials ? '' : 'no-materials'}">${hasMaterials ? `${filteredMaterials.length}件` : '資料なし'}</span>
          </div>
          <span class="toggle-arrow" id="arrow-${meetingId}" aria-hidden="true">▼</span>
        </button>
        <div class="materials-collapse-content hidden" id="materials-content-${meetingId}" role="region" aria-label="${escapeHtml(label)}">
          <ul class="materials-vertical-list">
            ${listItems}
          </ul>
        </div>
      </div>
    `;
  }

  window.removeFilterTag = function(key) {
    if (key === 'search') {
      state.searchQuery = '';
      el.searchInput.value = '';
      el.clearSearchBtn.classList.add('hidden');
      el.keywordChips.forEach(c => c.classList.remove('active'));
    } else if (key === 'ministry') {
      state.ministryFilter = 'ALL';
      el.ministrySelect.value = 'ALL';
    } else if (key === 'category') {
      state.categoryFilter = 'ALL';
      el.categorySelect.value = 'ALL';
    } else if (key === 'docType') {
      state.docTypeFilter = 'ALL';
      el.docTypeSelect.value = 'ALL';
    } else if (key === 'dateRange') {
      state.dateRangeFilter = 'ALL';
      el.dateRangeSelect.value = 'ALL';
    } else if (key === 'newArrivalOnly') {
      state.newArrivalOnly = false;
      if (el.newArrivalFilterBtn) el.newArrivalFilterBtn.classList.remove('active');
    } else if (key === 'watchlistOnly') {
      state.watchlistOnly = false;
      if (el.watchlistFilterBtn) el.watchlistFilterBtn.classList.remove('active');
    }
    renderMainView();
  };

  function createTimelineCardHTML(meeting) {
    const isNew = Boolean(meeting.isNewlyDiscovered);
    const meetingMinistry = getMeetingMinistry(meeting);
    const meetingCategory = getMeetingCategory(meeting);
    const minInfo = MINISTRIES[meetingMinistry] || { name: meetingMinistry, color: '#3b82f6' };
    const categoryName = getCategoryLabel(meetingCategory);

    const docPillsHTML = (meeting.materials || []).map(doc => {
      const docType = doc.type || (doc.url && doc.url.toLowerCase().endsWith('.pdf') ? 'PDF' : (doc.url ? 'HTML' : 'PDF'));
      return `
      <a href="${escapeHtml(sanitizeUrl(doc.url))}" target="_blank" rel="noopener noreferrer" class="doc-pill" title="${escapeHtml(doc.name)}">
        <span class="doc-type-icon">${escapeHtml(docType)}</span>
        <span>${escapeHtml(doc.name)}</span>
      </a>
    `;
    }).join('');

    const tagsHTML = (meeting.tags || []).map(t => `
      <span class="tag-item">#${escapeHtml(t)}</span>
    `).join('');

    return `
      <article class="timeline-card card-glass ${isNew ? 'timeline-card-new' : ''}" id="meeting-${meeting.id}" style="--card-accent-color: ${minInfo.color}">
        <div class="card-top-row">
          <div class="card-badges">
            <span class="badge-ministry ${meetingMinistry}">${minInfo.name}</span>
            <span class="badge-category">${categoryName}</span>
            ${isNew ? '<span class="badge-new-arrival">新着</span>' : ''}
          </div>
          <div class="card-date-badge" title="会議の開催年月日">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>
            <span>開催日: ${formatDate(meeting.date)}</span>
            <button class="btn-share-icon" type="button" data-share-meeting-id="${escapeHtml(meeting.id)}" title="この開催回の直リンクURLをコピー" aria-label="この開催回のURLをコピー">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
            </button>
          </div>
        </div>

        <div class="card-title-block">
          <span class="card-council-name">
            ${escapeHtml(getCouncilName(meeting))}
            <a href="${escapeHtml(sanitizeUrl(meeting.officialUrl))}" target="_blank" rel="noopener noreferrer" class="inline-link-icon" title="公式トップページを開く">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>
            </a>
          </span>
          <h3 class="card-title">
            ${escapeHtml(meeting.name || '')}
            <a href="${escapeHtml(sanitizeUrl(meeting.officialUrl))}" target="_blank" rel="noopener noreferrer" class="inline-link-icon" title="一次ソースを開く">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>
            </a>
          </h3>
        </div>

        ${(state.enableAiSummary && meeting.summary) ? `<div class="card-summary">${escapeHtml(meeting.summary)}</div>` : ''}

        ${renderMaterialsAccordionHTML(meeting.materials, meeting.id, meeting.officialUrl)}

        <div class="card-bottom-row">
          <div class="card-tags">${tagsHTML}</div>
        </div>
      </article>
    `;
  }

  // --- COUNCILS BY-COUNCIL VIEW ENGINE ---
  function getCouncilLatestDate(c) {
    const councilMeetings = (meetingsByCouncilMap.get(c.id) || []).filter(m => m.date && m.date !== '-');
    let dates = councilMeetings.map(m => m.date.replace(/-/g, '/'));
    if (c.latestDate && c.latestDate !== '-') {
      dates.push(c.latestDate.replace(/-/g, '/'));
    }
    if (dates.length === 0) return '-';
    dates.sort((a, b) => b.localeCompare(a));
    return dates[0];
  }

  function formatPastYearCountDisplay(c) {
    if (c.pastYearCount === '-' || c.pastYearCount === null || c.hasTopPageDates === false) {
      return '-';
    }
    const count = getCouncilPastYearCount(c);
    return `${count} 回`;
  }

  function councilMatchesFilters(council, ignoreField = null) {
    // New Arrival filter (Drop 76 / 要件1)
    if (state.newArrivalOnly) {
      const councilMeetings = meetingsByCouncilMap.get(council.id) || [];
      const hasNewMeeting = Boolean(council.isNewlyDiscovered) || councilMeetings.some(m => m.isNewlyDiscovered);
      if (!hasNewMeeting) return false;
    }

    if (state.watchlistOnly && !state.watchedCouncilIds.has(council.id)) return false;
    if (ignoreField !== 'ministry' && state.ministryFilter !== 'ALL' && council.ministry !== state.ministryFilter) return false;
    if (ignoreField !== 'category' && state.categoryFilter !== 'ALL' && council.category !== state.categoryFilter) return false;

    // 開催期間フィルタ（過去1年間に1回以上開催等）
    if (state.dateRangeFilter !== 'ALL') {
      if (state.dateRangeFilter === 'PAST_YEAR') {
        const pastYearCount = getCouncilPastYearCount(council);
        if (pastYearCount <= 0) return false;
      } else {
        const councilMeetings = meetingsByCouncilMap.get(council.id) || [];
        const refDate = getReferenceDate();
        const hasMatchingMeeting = councilMeetings.some(m => isMeetingInDateRange(m, state.dateRangeFilter, refDate));
        if (!hasMatchingMeeting) return false;
      }
    }

    if (state.searchQuery) {
      const queries = normalizeForSearch(state.searchQuery).split(/[\s　]+/).filter(k => k);
      const minName = MINISTRIES[council.ministry]?.name || '';
      const councilMeetings = meetingsByCouncilMap.get(council.id) || [];

      const match = queries.every(q => {
        const matchName = normalizeForSearch(council.name).includes(q);
        const matchMin = normalizeForSearch(minName).includes(q);
        const matchDesc = normalizeForSearch(council.description).includes(q);
        const matchMeetings = councilMeetings.some(m => {
          const mName = m.name || '';
          return normalizeForSearch(mName).includes(q) ||
            (m.summary ? normalizeForSearch(m.summary).includes(q) : false) ||
            (m.tags ? m.tags.some(t => t && normalizeForSearch(t).includes(q)) : false) ||
            (m.materials ? m.materials.some(mat => normalizeForSearch(mat.name).includes(q)) : false);
        });
        return matchName || matchMin || matchDesc || matchMeetings;
      });

      if (!match) return false;
    }
    // If doc type filter is set, only show councils that have matching meetings
    if (state.docTypeFilter !== 'ALL') {
      const councilMeetings = meetingsByCouncilMap.get(council.id) || [];
      const hasMatch = councilMeetings.some(m => meetingMatchesDocType(m, state.docTypeFilter));
      if (!hasMatch) return false;
    }
    return true;
  }

  function filterCouncils() {
    return COUNCILS.filter(council => councilMatchesFilters(council));
  }

  function updateFilterOptionsVisibility() {
    const activeMinistries = new Set();
    const activeCategories = new Set();

    if (state.viewMode === 'BY_COUNCIL') {
      COUNCILS.forEach(c => {
        if (councilMatchesFilters(c, 'ministry') && c.ministry) activeMinistries.add(c.ministry);
        if (councilMatchesFilters(c, 'category') && c.category) activeCategories.add(c.category);
      });
    } else {
      MEETINGS.forEach(m => {
        if (meetingMatchesFilters(m, 'ministry')) {
          const min = getMeetingMinistry(m);
          if (min) activeMinistries.add(min);
        }
        if (meetingMatchesFilters(m, 'category')) {
          const cat = getMeetingCategory(m);
          if (cat) activeCategories.add(cat);
        }
      });
    }

    const syncSelectVisibility = (selectEl, allowedSet, selectedVal) => {
      if (!selectEl) return;
      const collectOptions = (node) => {
        const res = [];
        if (node && Array.isArray(node.children) && node.children.length > 0) {
          node.children.forEach(ch => {
            if (ch.tagName === 'OPTION') res.push(ch);
            else res.push(...collectOptions(ch));
          });
        } else if (node && typeof node.querySelectorAll === 'function') {
          Array.from(node.querySelectorAll('option') || []).forEach(opt => res.push(opt));
        }
        return res;
      };

      collectOptions(selectEl).forEach(opt => {
        const val = opt.value;
        const visible = val === 'ALL' || val === selectedVal || allowedSet.has(val);
        opt.hidden = !visible;
        opt.disabled = !visible;
      });

      if (Array.isArray(selectEl.children)) {
        selectEl.children.forEach(ch => {
          if (ch.tagName === 'OPTGROUP' && Array.isArray(ch.children)) {
            const hasVisibleChild = ch.children.some(opt => !opt.hidden);
            ch.hidden = !hasVisibleChild;
          }
        });
      }
    };

    syncSelectVisibility(el.ministrySelect, activeMinistries, state.ministryFilter);
    syncSelectVisibility(el.categorySelect, activeCategories, state.categoryFilter);
  }

  function buildCouncilCardHTML(c, singleMode) {
    const minInfo = MINISTRIES[c.ministry] || { name: c.ministry };
    const isWatching = state.watchedCouncilIds.has(c.id);
    const pastYearDisplay = formatPastYearCountDisplay(c);
    const latestDateDisplay = getCouncilLatestDate(c);
    const isExpanded = singleMode || state.expandedCouncilIds.has(c.id);
    let councilMeetings = (meetingsByCouncilMap.get(c.id) || []).slice().sort((a, b) => {
      const da = a.date ? a.date.replace(/-/g, '/') : '';
      const db = b.date ? b.date.replace(/-/g, '/') : '';
      return db.localeCompare(da);
    });

    if (!singleMode && state.searchQuery) {
      const queries = normalizeForSearch(state.searchQuery).split(/[\s　]+/).filter(k => k);
      const matchCouncil = queries.every(q => 
        normalizeForSearch(c.name).includes(q) || 
        normalizeForSearch(minInfo.name).includes(q) || 
        normalizeForSearch(c.description).includes(q)
      );
      // If the council itself doesn't match all keywords, filter its meetings so we only show the matching ones
      if (!matchCouncil) {
        councilMeetings = councilMeetings.filter(m => {
          const mName = m.name || '';
          return queries.every(q => {
            return normalizeForSearch(mName).includes(q) ||
              (m.summary ? normalizeForSearch(m.summary).includes(q) : false) ||
              (m.tags ? m.tags.some(t => t && normalizeForSearch(t).includes(q)) : false) ||
              (m.materials ? m.materials.some(mat => normalizeForSearch(mat.name).includes(q)) : false);
          });
        });
      }
    }

    // 会議体カードを展開した際は、その会議体のすべての回の資料を表示（ただし検索キーワードに合致するもののみに絞り込み）
    const meetingsHTML = councilMeetings.length > 0 ? councilMeetings.map(m => {
      const isNew = Boolean(m.isNewlyDiscovered);
      return `
        <div class="meeting-row ${isNew ? 'meeting-row-new' : ''}">
          <div class="meeting-row-header">
            <span class="meeting-row-title">
              ${isNew ? '<span class="badge-new-arrival" style="margin-right: 0.35rem;">新着</span>' : ''}
              ${escapeHtml(m.name || '')}
              <a href="${escapeHtml(sanitizeUrl(m.officialUrl))}" target="_blank" rel="noopener noreferrer" class="inline-link-icon" title="一次ソースを開く">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>
              </a>
            </span>
            <span class="meeting-row-date">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>
              ${formatDate(m.date)}
              <button class="btn-share-icon" type="button" data-share-meeting-id="${escapeHtml(m.id)}" title="この開催回の直リンクURLをコピー" aria-label="この開催回のURLをコピー">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
              </button>
            </span>
          </div>
          ${(state.enableAiSummary && m.summary) ? `<div class="meeting-row-summary">${escapeHtml(m.summary)}</div>` : ''}
          ${renderMaterialsAccordionHTML(m.materials, m.id, m.officialUrl)}
        </div>
      `;
    }).join('') : `<div class="meeting-row-no-data">開催記録はありません</div>`;

    return `
        <div class="council-accordion-card ${isExpanded ? 'expanded' : ''}${singleMode ? ' single-council-card' : ''}" id="council-card-${c.id}">
          <div class="council-accordion-header" data-council-id="${escapeHtml(c.id)}" ${singleMode ? '' : `role="button" tabindex="0" aria-expanded="${isExpanded ? 'true' : 'false'}" aria-controls="council-body-${c.id}"`}>
            <div class="council-header-left">
              <div class="council-header-top-row">
                <span class="badge-ministry ${c.ministry}">${minInfo.name}</span>
                <span class="badge-category">${getCategoryLabel(c.category)}</span>
                ${(Boolean(c.isNewlyDiscovered) || councilMeetings.some(m => m.isNewlyDiscovered)) ? `<span class="badge-new-arrival">新着${councilMeetings.filter(m => m.isNewlyDiscovered).length > 0 ? ` ${councilMeetings.filter(m => m.isNewlyDiscovered).length}件` : ''}</span>` : ''}
                <div class="council-top-actions">
                  <button class="btn-share-inline" type="button" data-share-council-id="${escapeHtml(c.id)}" title="この会議体のURLをコピー">
                    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
                    URL
                  </button>
                  <button class="btn-watchlist-toggle ${isWatching ? 'watching' : ''}" data-watchlist-council-id="${escapeHtml(c.id)}">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="${isWatching ? 'currentColor' : 'none'}" stroke="currentColor" stroke-width="2"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>
                    ${isWatching ? 'ウォッチ中' : 'ウォッチ'}
                  </button>
                </div>
              </div>
              <span class="council-header-title">
                ${escapeHtml(c.name)}
                <a href="${escapeHtml(sanitizeUrl(c.officialUrl))}" target="_blank" rel="noopener noreferrer" class="inline-link-icon" title="公式トップページを開く">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>
                </a>
              </span>
              <span class="council-header-desc">${escapeHtml(c.description)}</span>
            </div>
            <div class="council-header-right">
              <div class="council-header-meta">
                <span>最新開催: <strong>${latestDateDisplay}</strong></span>
                <span>全期間: <strong>${meetingCounts[c.id] || 0}回</strong></span>
                <span>過去1年: <strong style="color: var(--accent-secondary);">${pastYearDisplay}</strong></span>
              </div>
              <span class="council-expand-arrow">▼</span>
            </div>
          </div>
          <div class="council-meetings-body" id="council-body-${c.id}" role="region" aria-label="${escapeHtml(c.name)}">
            ${(Array.isArray(c.materials) && c.materials.length > 0) ? `
              <div class="council-common-materials-wrapper">
                ${renderMaterialsAccordionHTML(c.materials, 'council-' + c.id, c.officialUrl, '会議体の資料リストを開く（構成員名簿・設置根拠等）')}
              </div>
            ` : ''}
            <div class="council-meetings-list">
              ${meetingsHTML}
            </div>
          </div>
        </div>
      `;
  }

  function renderByCouncilView() {
    if (!el.councilsAccordionList) return;

    const singleMode = isSingleCouncilMode();
    let sorted = [];

    if (singleMode) {
      const targetCouncil = councilsMap.get(state.focusedCouncilId);
      if (!targetCouncil) {
        el.councilsAccordionList.innerHTML = `
          <div class="councils-no-results card-glass single-council-not-found">
            <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" style="margin: 0 auto;">
              <circle cx="12" cy="12" r="10" />
              <line x1="12" y1="8" x2="12" y2="12" />
              <line x1="12" y1="16" x2="12.01" y2="16" />
            </svg>
            <h3>指定された会議体が見つかりませんでした</h3>
            <p>URLに指定された会議体は存在しないか、IDが変更された可能性があります。</p>
            <button class="btn-primary" type="button" data-exit-single-council="true">すべての会議体一覧を見る</button>
          </div>
        `;
        return;
      }
      sorted = [targetCouncil];
    } else {
      const list = filterCouncils();
      sorted = sortCouncils(list, state.sortBy, {
        getLatestDate: getCouncilLatestDate,
        meetingsMap: meetingsByCouncilMap,
        counts: meetingCounts
      });

      // Render active filter tags
      renderActiveFilterTags(sorted.length);

      if (sorted.length === 0) {
        el.councilsAccordionList.innerHTML = `
          <div class="councils-no-results card-glass">
            <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" style="margin: 0 auto;">
              <circle cx="11" cy="11" r="8" />
              <line x1="21" y1="21" x2="16.65" y2="16.65" />
            </svg>
            <h3>該当する会議体が見つかりませんでした</h3>
            <p>開催期間や省庁・会議種別などの絞り込み条件を緩和してお試しください。</p>
          </div>
        `;
        return;
      }
    }

    el.councilsAccordionList.innerHTML = sorted.map(c => buildCouncilCardHTML(c, singleMode)).join('');
  }

  window.toggleCouncilAccordion = function(councilId) {
    if (isSingleCouncilMode() && state.focusedCouncilId === councilId) {
      return;
    }
    const cardEl = document.getElementById(`council-card-${councilId}`);
    if (!cardEl) return;
    const headerEl = cardEl.querySelector('.council-accordion-header');
    if (state.expandedCouncilIds.has(councilId)) {
      state.expandedCouncilIds.delete(councilId);
      cardEl.classList.remove('expanded');
      cardEl.classList.remove('council-card-highlight');
      if (headerEl) headerEl.setAttribute('aria-expanded', 'false');
    } else {
      state.expandedCouncilIds.add(councilId);
      cardEl.classList.add('expanded');
      if (headerEl) headerEl.setAttribute('aria-expanded', 'true');
    }
    syncUrlWithState();
  };

  window.handleCouncilAccordionKeydown = function(e, councilId) {
    if (isSingleCouncilMode() && state.focusedCouncilId === councilId) {
      return;
    }
    if (e.key === 'Enter' || e.key === ' ') {
      if (e.target && (e.target.tagName === 'A' || e.target.tagName === 'BUTTON' || (typeof e.target.closest === 'function' && e.target.closest('a, button')))) {
        return;
      }
      e.preventDefault();
      toggleCouncilAccordion(councilId);
    }
  };

  window.toggleWatchlist = function(councilId) {
    const council = COUNCILS.find(c => c.id === councilId);
    if (state.watchedCouncilIds.has(councilId)) {
      state.watchedCouncilIds.delete(councilId);
      showToast(`「${council?.name}」をウォッチリストから解除しました`);
    } else {
      state.watchedCouncilIds.add(councilId);
      showToast(`「${council?.name}」をウォッチリストに追加しました ⭐`);
    }

    setStoredJson('pmhub_watched', Array.from(state.watchedCouncilIds));
    updateHeroStats();
    renderMainView();
    renderWatchlist();
  };


  // --- WATCHLIST & ALERTS VIEW ---
  function renderWatchlist() {
    const watchedList = COUNCILS.filter(c => state.watchedCouncilIds.has(c.id));
    
    if (watchedList.length === 0) {
      el.watchlistItems.innerHTML = `<p class="text-sm">現在登録中の会議体はありません。「会議一覧」の会議体別ビューからお気に入りの会議体を追加してください。</p>`;
      if (el.rssUrlInput) {
        el.rssUrlInput.value = 'https://pm-hub.gov.example/rss/feed.xml';
      }
    } else {
      el.watchlistItems.innerHTML = watchedList.map(c => {
        const minInfo = MINISTRIES[c.ministry] || { name: c.ministry };
        const pastYearDisplay = formatPastYearCountDisplay(c);
        return `
          <div class="watchlist-item-card">
            <div>
              <span class="badge-ministry ${c.ministry}" style="font-size:0.65rem;">${minInfo.name}</span>
              <h4 style="font-weight:700; margin-top:0.3rem;">${escapeHtml(c.name)}</h4>
              <span class="text-sm">過去1年間の開催数: <strong>${pastYearDisplay}</strong></span>
            </div>
            <button class="btn-secondary btn-sm" data-watchlist-council-id="${escapeHtml(c.id)}">解除</button>
          </div>
        `;
      }).join('');

      if (el.rssUrlInput) {
        const idsArray = Array.from(state.watchedCouncilIds).join(',');
        el.rssUrlInput.value = `https://pm-hub.gov.example/rss/feed.xml?ids=${encodeURIComponent(idsArray)}`;
      }
    }
  }

  // --- ANALYTICS CHARTS (CHART.JS) ---
  let ministryChartInstance = null;
  let timelineChartInstance = null;

  function renderCharts() {
    if (typeof Chart === 'undefined') return;
    renderMinistryChart();
    initTimelineFiscalYearSelect();
    renderTimelineChart();
    state.chartsInitialized = true;
  }

  window.setMinistryChartMetric = function(metric) {
    state.analyticsMetric = metric;
    // Update button active state
    const btnGroup = document.getElementById('ministryMetricBtnGroup');
    if (btnGroup) {
      btnGroup.querySelectorAll('.btn-chart-metric').forEach(btn => {
        if (btn.getAttribute('data-metric') === metric) {
          btn.classList.add('active');
        } else {
          btn.classList.remove('active');
        }
      });
    }
    renderMinistryChart();
    syncUrlWithState();
  };

  window.setAnalyticsFiscalYear = function(fy) {
    state.analyticsFiscalYear = parseInt(fy, 10);
    renderTimelineChart();
    syncUrlWithState();
  };

  function renderMinistryChart() {
    const canvas = document.getElementById('ministryChart');
    if (!canvas || typeof Chart === 'undefined') return;
    const ctx = canvas.getContext('2d');

    const metric = state.analyticsMetric || 'MEETINGS';
    const minKeys = Object.keys(MINISTRIES);

    let counts = {};
    minKeys.forEach(k => counts[k] = 0);
    let metricLabel = '';
    let titleText = '';
    let descText = '';

    if (metric === 'COUNCILS') {
      COUNCILS.forEach(c => {
        if (counts[c.ministry] !== undefined) counts[c.ministry]++;
      });
      metricLabel = '所管会議体数 (件)';
      titleText = '省庁別 所管会議体数';
      descText = '各省庁が所管する会議体マスター数 breakdown';
    } else if (metric === 'MATERIALS') {
      MEETINGS.forEach(m => {
        const min = getMeetingMinistry(m);
        if (counts[min] !== undefined) counts[min] += (m.materials ? m.materials.length : 0);
      });
      COUNCILS.forEach(c => {
        if (counts[c.ministry] !== undefined) counts[c.ministry] += (c.materials ? c.materials.length : 0);
      });
      metricLabel = '公開資料点数 (点)';
      titleText = '省庁別 公開資料数';
      descText = '各省庁の会議で公開された配付資料・議事録の総点数 breakdown';
    } else {
      // MEETINGS (default)
      MEETINGS.forEach(m => {
        const min = getMeetingMinistry(m);
        if (counts[min] !== undefined) counts[min]++;
      });
      metricLabel = '会議開催数 (回)';
      titleText = '省庁別 会議の数';
      descText = '各省庁の開催会議数 breakdown';
    }

    // BAN-02: 0件省庁をグラフ表示対象から除外
    const activeMinKeys = minKeys.filter(k => (counts[k] || 0) > 0);
    const dataValues = activeMinKeys.map(k => counts[k]);
    const isDark = state.theme === 'dark';
    const gridColor = isDark ? 'rgba(255,255,255,0.06)' : 'rgba(15,23,42,0.08)';
    const tickColor = isDark ? '#94a3b8' : '#475569';

    const titleEl = document.getElementById('ministryChartTitle');
    const descEl = document.getElementById('ministryChartDesc');
    if (titleEl) titleEl.textContent = titleText;
    if (descEl) descEl.textContent = descText;

    if (ministryChartInstance) {
      try { ministryChartInstance.destroy(); } catch(e) {}
    }

    const palette = ['#3b82f6', '#06b6d4', '#10b981', '#f59e0b', '#f43f5e', '#a855f7', '#ec4899', '#84cc16', '#6366f1', '#14b8a6'];

    ministryChartInstance = new Chart(ctx, {
      type: 'bar',
      data: {
        labels: activeMinKeys.map(k => MINISTRIES[k].name),
        datasets: [{
          label: metricLabel,
          data: dataValues,
          backgroundColor: activeMinKeys.map((_, i) => palette[i % palette.length]),
          borderRadius: 6
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: function(context) {
                return `${context.dataset.label}: ${context.raw.toLocaleString()}`;
              }
            }
          }
        },
        scales: {
          y: {
            beginAtZero: true,
            grid: { color: gridColor },
            ticks: { color: tickColor }
          },
          x: {
            grid: { display: false },
            ticks: { color: tickColor, maxRotation: 45, minRotation: 0 }
          }
        }
      }
    });
  }

  function getAvailableFiscalYears() {
    const fySet = new Set();
    MEETINGS.forEach(m => {
      if (m.date && m.date.length >= 7) {
        const parts = m.date.replace(/-/g, '/').split('/');
        const y = parseInt(parts[0], 10);
        const mon = parseInt(parts[1], 10);
        if (!isNaN(y) && !isNaN(mon) && y >= 1990) {
          const fy = mon >= 4 ? y : y - 1;
          fySet.add(fy);
        }
      }
    });
    return Array.from(fySet).sort((a, b) => b - a);
  }

  function initTimelineFiscalYearSelect() {
    const selectEl = document.getElementById('analyticsFiscalYearSelect');
    if (!selectEl) return;

    const fys = getAvailableFiscalYears();
    if (fys.length === 0) {
      fys.push(new Date().getFullYear());
    }

    if (!state.analyticsFiscalYear || !fys.includes(state.analyticsFiscalYear)) {
      state.analyticsFiscalYear = fys[0]; // 最も新しい年度
    }

    selectEl.innerHTML = fys.map(fy => `
      <option value="${fy}" ${fy === state.analyticsFiscalYear ? 'selected' : ''}>
        ${fy}年度 (${fy}年4月〜${fy + 1}年3月)
      </option>
    `).join('');
  }

  function renderTimelineChart() {
    const canvas = document.getElementById('timelineChart');
    if (!canvas || typeof Chart === 'undefined') return;
    const ctx = canvas.getContext('2d');

    const targetFY = state.analyticsFiscalYear || new Date().getFullYear();

    // 4月〜翌年3月 (12ヶ月)
    const monthLabels = ['4月', '5月', '6月', '7月', '8月', '9月', '10月', '11月', '12月', '1月', '2月', '3月'];
    const meetingCounts = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
    const materialCounts = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];

    MEETINGS.forEach(m => {
      if (m.date && m.date.length >= 7) {
        const parts = m.date.replace(/-/g, '/').split('/');
        const y = parseInt(parts[0], 10);
        const mon = parseInt(parts[1], 10);
        if (!isNaN(y) && !isNaN(mon)) {
          const fy = mon >= 4 ? y : y - 1;
          if (fy === targetFY) {
            const idx = (mon - 4 + 12) % 12;
            meetingCounts[idx]++;
            materialCounts[idx] += (m.materials ? m.materials.length : 0);
          }
        }
      }
    });

    if (timelineChartInstance) {
      try { timelineChartInstance.destroy(); } catch(e) {}
    }

    const isDark = state.theme === 'dark';
    const gridColor = isDark ? 'rgba(255,255,255,0.06)' : 'rgba(15,23,42,0.08)';
    const tickColor = isDark ? '#94a3b8' : '#475569';

    timelineChartInstance = new Chart(ctx, {
      type: 'line',
      data: {
        labels: monthLabels,
        datasets: [
          {
            label: '公開配布資料数 (点)',
            data: materialCounts,
            borderColor: '#06b6d4',
            backgroundColor: 'rgba(6, 182, 212, 0.12)',
            fill: true,
            tension: 0.35,
            pointBackgroundColor: '#06b6d4',
            pointRadius: 4
          },
          {
            label: '会議開催数 (回)',
            data: meetingCounts,
            borderColor: '#3b82f6',
            backgroundColor: 'rgba(59, 130, 246, 0.12)',
            fill: true,
            tension: 0.35,
            pointBackgroundColor: '#3b82f6',
            pointRadius: 4
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            labels: { color: tickColor, font: { weight: '600' } }
          },
          tooltip: {
            callbacks: {
              title: function(items) {
                return `${targetFY}年度 ${items[0].label}`;
              }
            }
          }
        },
        scales: {
          y: {
            beginAtZero: true,
            grid: { color: gridColor },
            ticks: { color: tickColor }
          },
          x: {
            grid: { color: gridColor },
            ticks: { color: tickColor }
          }
        }
      }
    });
  }

  // --- MODAL DIALOG ENGINE ---
  let lastActiveElement = null;

  function handleModalKeyDown(e) {
    if (e.key === 'Escape') {
      closeModal();
    }
  }

  function openModal(meeting) {
    lastActiveElement = document.activeElement;
    state.activeModalMeeting = meeting;
    const meetingMinistry = getMeetingMinistry(meeting);
    const meetingCategory = getMeetingCategory(meeting);
    const minInfo = MINISTRIES[meetingMinistry] || { name: meetingMinistry };

    el.modalBadges.innerHTML = `
      <span class="badge-ministry ${meetingMinistry}">${minInfo.name}</span>
      <span class="badge-category">${getCategoryLabel(meetingCategory)}</span>
    `;

    el.modalTitle.textContent = meeting.name || '';
    el.modalMinistry.textContent = `所管省庁: ${minInfo.name} (${getCouncilName(meeting)})`;
    el.modalDate.textContent = `📅 開催年月日: ${formatDate(meeting.date)}`;
    
    // AI Summary Feature Flag check
    const summaryBox = document.querySelector('.summary-box');
    if (summaryBox) {
      if (state.enableAiSummary) {
        summaryBox.style.display = 'block';
        el.modalSummary.textContent = meeting.summary || '詳細要約準備中';
      } else {
        summaryBox.style.display = 'none';
      }
    }

    // Agenda
    if (meeting.agenda && meeting.agenda.length > 0) {
      el.modalAgenda.innerHTML = meeting.agenda.map(item => `<li>${escapeHtml(item)}</li>`).join('');
    } else {
      el.modalAgenda.innerHTML = '<li>議題情報は登録されていません。</li>';
    }

    // Documents
    if (meeting.materials && meeting.materials.length > 0) {
      el.modalDocsList.innerHTML = meeting.materials.map(doc => {
        const isPrivate = Boolean(doc.isPrivate || doc.type === '非公開' || doc.url === '#');
        if (isPrivate) {
          return `
            <div class="doc-download-item" style="opacity: 0.75; cursor: default;">
              <div>
                <strong>[非公開] ${escapeHtml(doc.name)}</strong>
                <span class="text-sm text-muted" style="display:block; margin-top:0.2rem;">※ 提出資料非公開</span>
              </div>
              <span class="badge-private">非公開</span>
            </div>
          `;
        }
        const docType = doc.type || (doc.url && doc.url.toLowerCase().endsWith('.pdf') ? 'PDF' : (doc.url ? 'HTML' : 'PDF'));
        const sizeInfo = (doc.size && doc.size !== 'PDF' && doc.size !== '-' && doc.size !== 'HTML') ? `<span class="text-sm" style="display:block; margin-top:0.2rem;">ファイルサイズ: ${escapeHtml(doc.size)}</span>` : '';
        return `
          <a href="${escapeHtml(sanitizeUrl(doc.url))}" target="_blank" rel="noopener noreferrer" class="doc-download-item">
            <div>
              <strong>[${escapeHtml(docType)}] ${escapeHtml(doc.name)}</strong>
              ${sizeInfo}
            </div>
            <span class="text-accent text-sm">PDF/HTMLを開く ↗</span>
          </a>
        `;
      }).join('');
    } else {
      el.modalDocsList.innerHTML = '<p class="text-sm">資料リンクは現在登録されていません。</p>';
    }

    el.modalOfficialLinkBtn.href = sanitizeUrl(meeting.officialUrl);
    el.documentModalOverlay.classList.remove('hidden');
    if (el.modalCloseBtn && typeof el.modalCloseBtn.focus === 'function') {
      el.modalCloseBtn.focus();
    }
    document.addEventListener('keydown', handleModalKeyDown);
    syncUrlWithState();
  }

  function closeModal() {
    el.documentModalOverlay.classList.add('hidden');
    state.activeModalMeeting = null;
    document.removeEventListener('keydown', handleModalKeyDown);
    if (lastActiveElement && typeof lastActiveElement.focus === 'function') {
      lastActiveElement.focus();
      lastActiveElement = null;
    }
    syncUrlWithState();
  }

  function copyCitationText() {
    if (!state.activeModalMeeting) return;
    const m = state.activeModalMeeting;
    const mMinistry = getMeetingMinistry(m);
    const minName = MINISTRIES[mMinistry]?.name || mMinistry;
    const citation = `${minName}「${m.name || ''}」（${formatDate(m.date)}開催）政策会議ウォッチ 参照: ${m.officialUrl}`;
    
    navigator.clipboard.writeText(citation);
    showToast('引用形式のテキストをクリップボードにコピーしました 📋');
  }

  // --- DATA EXPORT ENGINE ---

  // Helper to prevent CSV Injection (Formula Injection)
  function sanitizeCsvField(field) {
    if (typeof field !== 'string') return field;
    if (field.startsWith('=') || field.startsWith('+') || field.startsWith('-') || field.startsWith('@')) {
      return "'" + field;
    }
    return field;
  }

  function exportFilteredData() {
    const list = filterMeetings();
    
    // 1. Export JSON
    const jsonStr = "data:text/json;charset=utf-8," + encodeURIComponent(JSON.stringify(list, null, 2));
    const jsonAnchor = document.createElement('a');
    jsonAnchor.setAttribute("href", jsonStr);
    jsonAnchor.setAttribute("download", `pmhub-meetings-${new Date().toISOString().slice(0,10)}.json`);
    document.body.appendChild(jsonAnchor);
    jsonAnchor.click();
    jsonAnchor.remove();

    // 2. Export CSV (with UTF-8 BOM for Excel compatibility)
    const csvHeader = ["開催日", "所管省庁", "会議体名", "会議名", "資料件数", "一次ソースURL", "要約"];
    const csvRows = list.map(m => {
      const mMin = getMeetingMinistry(m);
      return [
        `"${sanitizeCsvField(m.date)}"`,
        `"${sanitizeCsvField(MINISTRIES[mMin]?.name || mMin)}"`,
        `"${sanitizeCsvField(getCouncilName(m).replace(/"/g, '""'))}"`,
        `"${sanitizeCsvField((m.name || '').replace(/"/g, '""'))}"`,
        `"${sanitizeCsvField(m.materials ? String(m.materials.length) : '0')}"`,
        `"${sanitizeCsvField(m.officialUrl)}"`,
        `"${sanitizeCsvField((m.summary || '').replace(/"/g, '""'))}"`
      ].join(',');
    });

    const csvContent = "\uFEFF" + [csvHeader.join(','), ...csvRows].join('\n');
    const csvBlob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const csvUrl = URL.createObjectURL(csvBlob);
    const csvAnchor = document.createElement('a');
    csvAnchor.setAttribute("href", csvUrl);
    csvAnchor.setAttribute("download", `pmhub-meetings-${new Date().toISOString().slice(0,10)}.csv`);
    document.body.appendChild(csvAnchor);
    csvAnchor.click();
    csvAnchor.remove();

    showToast(`検索結果 ${list.length} 件を JSON 及び CSV (Excel対応) で出力しました 📊`);
  }



  // --- TOAST NOTIFICATIONS ---
  function showToast(message) {
    const toast = document.createElement('div');
    toast.className = 'toast-message';
    toast.textContent = message;
    el.toastContainer.appendChild(toast);

    setTimeout(() => {
      toast.style.opacity = '0';
      toast.style.transform = 'translateY(10px)';
      toast.style.transition = '0.3s ease';
      setTimeout(() => toast.remove(), 300);
    }, 2800);
  }

});
}

// --- STORAGE SAFE HELPERS ---
function getStoredJson(key, defaultValue) {
  try {
    if (typeof localStorage === 'undefined') return defaultValue;
    const val = localStorage.getItem(key);
    if (!val) return defaultValue;
    return JSON.parse(val);
  } catch (e) {
    if (typeof console !== 'undefined' && console.warn) {
      console.warn(`Failed to read ${key} from localStorage:`, e);
    }
    return defaultValue;
  }
}

function setStoredJson(key, value) {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.setItem(key, JSON.stringify(value));
  } catch (e) {
    if (typeof console !== 'undefined' && console.warn) {
      console.warn(`Failed to write ${key} to localStorage:`, e);
    }
  }
}

function getStoredItem(key, defaultValue) {
  try {
    if (typeof localStorage === 'undefined') return defaultValue;
    const val = localStorage.getItem(key);
    return val !== null ? val : defaultValue;
  } catch (e) {
    if (typeof console !== 'undefined' && console.warn) {
      console.warn(`Failed to read ${key} from localStorage:`, e);
    }
    return defaultValue;
  }
}

function setStoredItem(key, value) {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.setItem(key, value);
  } catch (e) {
    if (typeof console !== 'undefined' && console.warn) {
      console.warn(`Failed to write ${key} to localStorage:`, e);
    }
  }
}

// Helper function
function getFiscalYear(dateInput) {
  if (!dateInput) return null;
  let date;
  if (dateInput instanceof Date) {
    date = dateInput;
  } else if (typeof dateInput === 'string') {
    date = new Date(dateInput.replace(/-/g, '/'));
  } else {
    return null;
  }
  if (isNaN(date.getTime())) return null;
  const y = date.getFullYear();
  const m = date.getMonth() + 1;
  return m >= 4 ? y : y - 1;
}

function formatDate(str) {
  if (!str) return '';
  const normalized = str.replace(/-/g, '/');
  if (normalized === '2099/01/01' || normalized.startsWith('2099/')) {
    return '開催日不明（要確認）';
  }
  return normalized;
}

function normalizeForSearch(str) {
  if (!str) return '';
  return String(str).normalize('NFKC').toLowerCase();
}

function escapeHtml(str) {
  if (!str) return '';
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function sanitizeUrl(url) {
  if (!url) return '#';
  url = String(url).trim();
  // Remove control characters to prevent bypasses
  const sanitizedUrl = url.replace(/[\u0000-\u001F\u007F-\u009F]/g, '');
  const lowerUrl = sanitizedUrl.toLowerCase();

  // Whitelist safe protocols and relative paths
  if (lowerUrl.startsWith('http://') ||
      lowerUrl.startsWith('https://') ||
      lowerUrl.startsWith('/') ||
      lowerUrl.startsWith('.') ||
      lowerUrl.startsWith('?') ||
      lowerUrl.startsWith('#')) {
    return sanitizedUrl;
  }
  return '#';
}

function capitalize(str) {
  if (!str) return '';
  return str.charAt(0).toUpperCase() + str.slice(1);
}

function meetingMatchesDocType(meeting, docTypeFilter) {
  if (!docTypeFilter || docTypeFilter === 'ALL') return true;
  if (!meeting) return false;
  if (docTypeFilter === 'MINUTES') return Boolean(meeting.hasMinutes);
  if (docTypeFilter === 'MATERIALS') return Boolean(meeting.materials && meeting.materials.length > 0);
  return true;
}

function isMeetingInDateRange(meeting, dateRangeFilter, refDate = new Date()) {
  if (!dateRangeFilter || dateRangeFilter === 'ALL') return true;
  if (!meeting || !meeting.date || meeting.date === '-') return false;
  const meetingDate = new Date(meeting.date.replace(/-/g, '/'));
  if (isNaN(meetingDate.getTime())) return false;
  const reference = refDate instanceof Date ? refDate : new Date(refDate);
  const diffDays = (reference - meetingDate) / (1000 * 60 * 60 * 24);

  if (dateRangeFilter === '7D') return diffDays >= 0 && diffDays <= 7;
  if (dateRangeFilter === '30D') return diffDays >= 0 && diffDays <= 30;
  if (dateRangeFilter === '90D') return diffDays >= 0 && diffDays <= 90;
  if (dateRangeFilter === 'PAST_YEAR') return diffDays >= 0 && diffDays <= 365;
  if (dateRangeFilter === 'YEAR') return getFiscalYear(meetingDate) === getFiscalYear(reference);
  if (dateRangeFilter === 'PREV_YEAR') return getFiscalYear(meetingDate) === (getFiscalYear(reference) - 1);
  return true;
}

function sortMeetings(list, sortBy = (typeof state !== 'undefined' ? state.sortBy : 'NEWEST'), counts = (typeof meetingCounts !== 'undefined' ? meetingCounts : {})) {
  const mapped = (list || []).map(item => ({
    item,
    time: item.date ? new Date(item.date.replace(/-/g, '/')).getTime() : 0
  }));

  mapped.sort((a, b) => {
    if (sortBy === 'NEWEST') {
      return b.time - a.time;
    } else if (sortBy === 'OLDEST') {
      return a.time - b.time;
    } else if (sortBy === 'DOCS_DESC') {
      return (b.item.materials ? b.item.materials.length : 0) - (a.item.materials ? a.item.materials.length : 0);
    } else if (sortBy === 'DOCS_ASC') {
      return (a.item.materials ? a.item.materials.length : 0) - (b.item.materials ? b.item.materials.length : 0);
    } else if (sortBy === 'MEETINGS_DESC') {
      return (counts[b.item.councilId] || 0) - (counts[a.item.councilId] || 0);
    } else if (sortBy === 'MEETINGS_ASC') {
      return (counts[a.item.councilId] || 0) - (counts[b.item.councilId] || 0);
    }
    return 0;
  });

  return mapped.map(x => x.item);
}

function sortCouncils(list, sortBy = (typeof state !== 'undefined' ? state.sortBy : 'NEWEST'), options = {}) {
  const {
    getLatestDate = (typeof getCouncilLatestDate === 'function' ? getCouncilLatestDate : c => (c && c.latestDate) || '-'),
    meetingsMap = (typeof meetingsByCouncilMap !== 'undefined' ? meetingsByCouncilMap : new Map()),
    counts = (typeof meetingCounts !== 'undefined' ? meetingCounts : {})
  } = options;

  const mapped = (list || []).map(c => {
    const councilMeetings = meetingsMap instanceof Map ? (meetingsMap.get(c.id) || []) : (meetingsMap[c.id] || []);
    const docsCount = councilMeetings.reduce((sum, m) => sum + (m && m.materials ? m.materials.length : 0), 0);
    const latestDate = typeof getLatestDate === 'function' ? getLatestDate(c) : (c && c.latestDate) || '-';
    const meetingCount = counts[c.id] || 0;
    return {
      council: c,
      docsCount,
      latestDate: latestDate || '-',
      meetingCount,
      name: (c && c.name) || ''
    };
  });

  mapped.sort((a, b) => {
    if (sortBy === 'NEWEST' || sortBy === 'OLDEST') {
      const dateA = a.latestDate;
      const dateB = b.latestDate;
      if (dateA !== '-' && dateB !== '-') {
        const cmp = sortBy === 'NEWEST' ? dateB.localeCompare(dateA) : dateA.localeCompare(dateB);
        if (cmp !== 0) return cmp;
      } else if (dateA !== '-') {
        return -1;
      } else if (dateB !== '-') {
        return 1;
      }
      return a.name.localeCompare(b.name, 'ja');
    } else if (sortBy === 'DOCS_DESC') {
      return b.docsCount - a.docsCount;
    } else if (sortBy === 'DOCS_ASC') {
      return a.docsCount - b.docsCount;
    } else if (sortBy === 'MEETINGS_DESC') {
      return b.meetingCount - a.meetingCount;
    } else if (sortBy === 'MEETINGS_ASC') {
      return a.meetingCount - b.meetingCount;
    }
    return 0;
  });

  return mapped.map(x => x.council);
}

function getReferenceDate() {
  return new Date();
}

const VALID_URL_TABS = new Set(['main', 'watchlist', 'analytics', 'about']);
const VALID_URL_MODES = new Set(['BY_COUNCIL', 'BY_DATE']);
const VALID_URL_DOC_TYPES = new Set(['ALL', 'MINUTES', 'MATERIALS']);
const VALID_URL_RANGES = new Set(['PAST_YEAR', 'ALL', '7D', '30D', '90D', 'YEAR', 'PREV_YEAR']);
const VALID_URL_SORTS = new Set(['NEWEST', 'OLDEST', 'DOCS_DESC', 'DOCS_ASC', 'MEETINGS_DESC', 'MEETINGS_ASC']);
const VALID_URL_METRICS = new Set(['COUNCILS', 'MEETINGS', 'MATERIALS']);

function serializeStateToSearchParams(s = {}) {
  const params = new URLSearchParams();
  const tab = VALID_URL_TABS.has(s.currentTab) ? s.currentTab : 'main';
  if (tab !== 'main') params.set('tab', tab);

  const mode = VALID_URL_MODES.has(s.viewMode) ? s.viewMode : 'BY_COUNCIL';
  if (mode !== 'BY_COUNCIL') params.set('mode', mode);

  if (tab === 'main') {
    const councilId = typeof s.focusedCouncilId === 'string' ? s.focusedCouncilId.trim() : '';
    if (councilId) params.set('council', councilId);
  }

  const meetingId = (s.activeModalMeeting && s.activeModalMeeting.id)
    ? String(s.activeModalMeeting.id).trim()
    : (typeof s.focusedMeetingId === 'string' ? s.focusedMeetingId.trim() : '');
  if (meetingId) params.set('meeting', meetingId);

  const q = typeof s.searchQuery === 'string' ? s.searchQuery.trim() : '';
  if (q) params.set('q', q);

  if (s.ministryFilter && s.ministryFilter !== 'ALL') {
    params.set('ministry', String(s.ministryFilter));
  }
  if (s.categoryFilter && s.categoryFilter !== 'ALL') {
    params.set('category', String(s.categoryFilter));
  }
  if (s.docTypeFilter && s.docTypeFilter !== 'ALL' && VALID_URL_DOC_TYPES.has(s.docTypeFilter)) {
    params.set('docType', s.docTypeFilter);
  }
  if (s.dateRangeFilter && s.dateRangeFilter !== 'PAST_YEAR' && VALID_URL_RANGES.has(s.dateRangeFilter)) {
    params.set('range', s.dateRangeFilter);
  }
  if (s.sortBy && s.sortBy !== 'NEWEST' && VALID_URL_SORTS.has(s.sortBy)) {
    params.set('sort', s.sortBy);
  }
  if (s.newArrivalOnly) params.set('new', '1');
  if (s.watchlistOnly) params.set('watched', '1');

  if (tab === 'analytics') {
    if (s.analyticsMetric && s.analyticsMetric !== 'MEETINGS' && VALID_URL_METRICS.has(s.analyticsMetric)) {
      params.set('metric', s.analyticsMetric);
    }
    if (s.analyticsFiscalYear) {
      params.set('fy', String(s.analyticsFiscalYear));
    }
  }

  const qs = params.toString();
  return qs ? `?${qs}` : '';
}

function parseSearchParamsToState(searchStr = '') {
  const raw = typeof searchStr === 'string' ? searchStr : '';
  const params = new URLSearchParams(raw.startsWith('?') ? raw.slice(1) : raw);

  const rawTab = params.get('tab') || '';
  const currentTab = VALID_URL_TABS.has(rawTab) ? rawTab : 'main';

  const rawMode = params.get('mode') || '';
  const viewMode = VALID_URL_MODES.has(rawMode) ? rawMode : 'BY_COUNCIL';

  const councilId = (params.get('council') || '').trim();
  const meetingId = (params.get('meeting') || '').trim();
  const searchQuery = (params.get('q') || '').trim();
  const ministryFilter = (params.get('ministry') || '').trim() || 'ALL';
  const categoryFilter = (params.get('category') || '').trim() || 'ALL';

  const rawDocType = params.get('docType') || '';
  const docTypeFilter = VALID_URL_DOC_TYPES.has(rawDocType) ? rawDocType : 'ALL';

  const rawRange = params.get('range') || '';
  const hasExplicitRange = VALID_URL_RANGES.has(rawRange);
  const dateRangeFilter = hasExplicitRange ? rawRange : 'PAST_YEAR';

  const rawSort = params.get('sort') || '';
  const sortBy = VALID_URL_SORTS.has(rawSort) ? rawSort : 'NEWEST';

  const newArrivalOnly = params.get('new') === '1' || params.get('new') === 'true';
  const watchlistOnly = params.get('watched') === '1' || params.get('watched') === 'true';

  const rawMetric = params.get('metric') || '';
  const analyticsMetric = VALID_URL_METRICS.has(rawMetric) ? rawMetric : 'MEETINGS';

  const rawFy = params.get('fy') || '';
  const analyticsFiscalYear = /^\d{4}$/.test(rawFy) ? parseInt(rawFy, 10) : null;

  return {
    currentTab,
    viewMode,
    councilId,
    meetingId,
    searchQuery,
    ministryFilter,
    categoryFilter,
    docTypeFilter,
    dateRangeFilter,
    hasExplicitRange,
    sortBy,
    newArrivalOnly,
    watchlistOnly,
    analyticsMetric,
    analyticsFiscalYear
  };
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    getFiscalYear,
    formatDate,
    escapeHtml,
    sanitizeUrl,
    capitalize,
    getStoredJson,
    setStoredJson,
    meetingMatchesDocType,
    isMeetingInDateRange,
    sortMeetings,
    sortCouncils,
    normalizeForSearch,
    getReferenceDate,
    serializeStateToSearchParams,
    parseSearchParamsToState
  };
}
