/* ==========================================================================
   政策会議ウォッチ (PM-HUB) - Main Application Coordinator
   Modules: /js/utils.js, /js/render_cards.js, /js/analytics.js, /js/modal_export.js
   ========================================================================== */

const _pmUtils = (typeof window !== 'undefined' && window.PMHubUtils)
  ? window.PMHubUtils
  : (typeof require === 'function' ? require('./js/utils.js') : {});

const {
  getFiscalYear,
  formatDate,
  escapeHtml,
  sanitizeUrl,
  capitalize,
  getStoredJson,
  setStoredJson,
  getStoredItem,
  setStoredItem,
  meetingMatchesDocType,
  isMeetingInDateRange,
  sortMeetings,
  sortCouncils,
  normalizeForSearch,
  getReferenceDate,
  serializeStateToSearchParams,
  parseSearchParamsToState
} = _pmUtils;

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
    } catch (e) {
      console.error('Data loading error:', e);
      loadErrorMessage = e.message || 'データ取得エラー';
    }
    syncWindowDataGlobals(APP_DATA);

    const COUNCILS = APP_DATA.councils;
    const MEETINGS = APP_DATA.meetings;
    const MINISTRIES = APP_DATA.ministries;
    const CATEGORIES = APP_DATA.categories;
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
      watchedCouncilIds: new Set(
        getStoredJson('pmhub_watched', INITIAL_WATCHED_COUNCIL_IDS)
          .filter(id => validCouncilIdsSet.size === 0 || validCouncilIdsSet.has(id))
      ),
      theme: getStoredItem('pmhub_theme', 'light'),
      enableAiSummary: getStoredItem('pmhub_enable_ai_summary', 'false') === 'true',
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

      statTrackedCouncils: document.getElementById('statTrackedCouncils'),
      statTotalMeetings: document.getElementById('statTotalMeetings'),
      statTotalDocs: document.getElementById('statTotalDocs'),
      statLastUpdate: document.getElementById('statLastUpdate'),
      watchlistCount: document.getElementById('watchlistCount'),

      searchInput: document.getElementById('searchInput'),
      clearSearchBtn: document.getElementById('clearSearchBtn'),
      ministrySelect: document.getElementById('ministrySelect'),
      categorySelect: document.getElementById('categorySelect'),
      docTypeSelect: document.getElementById('docTypeSelect'),
      dateRangeSelect: document.getElementById('dateRangeSelect'),
      newArrivalFilterBtn: document.getElementById('newArrivalFilterBtn'),
      watchlistFilterBtn: document.getElementById('watchlistFilterBtn'),
      resetFiltersBtn: document.getElementById('resetFiltersBtn'),
      sortBySelect: document.getElementById('sortBySelect'),
      keywordChips: document.querySelectorAll('.keyword-chip'),
      activeFiltersBar: document.getElementById('activeFiltersBar'),
      activeTagsContainer: document.getElementById('activeTagsContainer'),
      resultsCount: document.getElementById('resultsCount'),

      loadingState: document.getElementById('loadingState'),
      errorState: document.getElementById('errorState'),
      errorMessage: document.getElementById('errorMessage'),
      retryLoadBtn: document.getElementById('retryLoadBtn'),
      archiveLoadingBanner: document.getElementById('archiveLoadingBanner'),

      heroStatsStrip: document.querySelector('.hero-stats-strip'),
      viewModeToggle: document.querySelector('.view-mode-toggle'),
      filterPanel: document.querySelector('.filter-panel'),
      modeByCouncilBtn: document.getElementById('modeByCouncilBtn'),
      modeByDateBtn: document.getElementById('modeByDateBtn'),
      byCouncilView: document.getElementById('byCouncilView'),
      byDateView: document.getElementById('byDateView'),
      singleCouncilBar: document.getElementById('singleCouncilBar'),
      backToAllCouncilsBtn: document.getElementById('backToAllCouncilsBtn'),

      timelineFeed: document.getElementById('timelineFeed'),
      noResultsState: document.getElementById('noResultsState'),
      noResultsResetBtn: document.getElementById('noResultsResetBtn'),
      councilsAccordionList: document.getElementById('councilsAccordionList'),

      watchlistActiveCount: document.getElementById('watchlistActiveCount'),
      watchlistItems: document.getElementById('watchlistItems'),
      copyRssBtn: document.getElementById('copyRssBtn'),
      rssUrlInput: document.getElementById('rssUrlInput'),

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

      toastContainer: document.getElementById('toastContainer')
    };

    // --- FILTER HELPERS ---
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

    function getCouncilLatestDate(c) {
      const councilMeetings = (meetingsByCouncilMap.get(c.id) || []).filter(m => m.date && m.date !== '-');
      const dates = councilMeetings.map(m => m.date.replace(/-/g, '/'));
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
      return `${getCouncilPastYearCount(c)} 回`;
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
      if (state.newArrivalOnly && !meeting.isNewlyDiscovered) return false;
      if (state.watchlistOnly && !state.watchedCouncilIds.has(meeting.councilId)) return false;

      if (state.searchQuery) {
        const queries = normalizeForSearch(state.searchQuery).split(/[\s　]+/).filter(k => k);
        const text = getMeetingSearchText(meeting);
        if (!queries.every(q => text.includes(q))) return false;
      }

      if (ignoreField !== 'ministry' && state.ministryFilter !== 'ALL' && getMeetingMinistry(meeting) !== state.ministryFilter) {
        return false;
      }
      if (ignoreField !== 'category' && state.categoryFilter !== 'ALL' && getMeetingCategory(meeting) !== state.categoryFilter) {
        return false;
      }
      if (!meetingMatchesDocType(meeting, state.docTypeFilter)) return false;

      if (state.dateRangeFilter !== 'ALL') {
        if (!isMeetingInDateRange(meeting, state.dateRangeFilter, getReferenceDate())) return false;
      }
      return true;
    }

    function filterMeetings() {
      return MEETINGS.filter(meeting => meetingMatchesFilters(meeting));
    }

    function councilMatchesFilters(council, ignoreField = null) {
      if (state.newArrivalOnly) {
        const councilMeetings = meetingsByCouncilMap.get(council.id) || [];
        if (!Boolean(council.isNewlyDiscovered) && !councilMeetings.some(m => m.isNewlyDiscovered)) return false;
      }
      if (state.watchlistOnly && !state.watchedCouncilIds.has(council.id)) return false;
      if (ignoreField !== 'ministry' && state.ministryFilter !== 'ALL' && council.ministry !== state.ministryFilter) return false;
      if (ignoreField !== 'category' && state.categoryFilter !== 'ALL' && council.category !== state.categoryFilter) return false;

      if (state.dateRangeFilter !== 'ALL') {
        if (state.dateRangeFilter === 'PAST_YEAR') {
          if (getCouncilPastYearCount(council) <= 0) return false;
        } else {
          const councilMeetings = meetingsByCouncilMap.get(council.id) || [];
          const refDate = getReferenceDate();
          if (!councilMeetings.some(m => isMeetingInDateRange(m, state.dateRangeFilter, refDate))) return false;
        }
      }

      if (state.searchQuery) {
        const queries = normalizeForSearch(state.searchQuery).split(/[\s　]+/).filter(k => k);
        const minName = MINISTRIES[council.ministry]?.name || '';
        const councilMeetings = meetingsByCouncilMap.get(council.id) || [];
        const match = queries.every(q =>
          normalizeForSearch(council.name).includes(q) ||
          normalizeForSearch(minName).includes(q) ||
          normalizeForSearch(council.description).includes(q) ||
          councilMeetings.some(m =>
            normalizeForSearch(m.name || '').includes(q) ||
            (m.summary ? normalizeForSearch(m.summary).includes(q) : false) ||
            (m.tags ? m.tags.some(t => t && normalizeForSearch(t).includes(q)) : false) ||
            (m.materials ? m.materials.some(mat => normalizeForSearch(mat.name).includes(q)) : false)
          )
        );
        if (!match) return false;
      }

      if (state.docTypeFilter !== 'ALL') {
        const councilMeetings = meetingsByCouncilMap.get(council.id) || [];
        if (!councilMeetings.some(m => meetingMatchesDocType(m, state.docTypeFilter))) return false;
      }
      return true;
    }

    function filterCouncils() {
      return COUNCILS.filter(council => councilMatchesFilters(council));
    }

    function isSingleCouncilMode() {
      return Boolean(state.currentTab === 'main' && state.focusedCouncilId);
    }

    // --- URL STATE & DOCUMENT TITLE ---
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
      return `${base}${serializeStateToSearchParams(targetState)}`;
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
        window.history.replaceState(null, '', `${pathName}${query}` || './');
      } catch (e) {}
    }

    // --- INITIALIZE SUB-MODULES ---
    const getData = () => ({
      COUNCILS,
      MEETINGS,
      MINISTRIES,
      meetingsByCouncilMap,
      meetingCounts,
      councilsMap,
      councilsByIdMap
    });
    const sharedHelpers = {
      utils: _pmUtils,
      getCategoryLabel,
      getMeetingMinistry,
      getMeetingCategory,
      getCouncilName,
      getCouncilPastYearCount,
      getCouncilLatestDate,
      formatPastYearCountDisplay,
      filterMeetings,
      filterCouncils,
      meetingMatchesFilters,
      councilMatchesFilters,
      isSingleCouncilMode
    };

    const renderer = window.PMHubRender.createRenderer({
      state,
      el,
      getData,
      helpers: sharedHelpers
    });
    const analytics = window.PMHubAnalytics.createAnalytics({
      state,
      getData,
      getMeetingMinistry,
      syncUrlWithState
    });
    const modal = window.PMHubModal.createModalAndExport({
      state,
      el,
      getData,
      helpers: sharedHelpers,
      syncUrlWithState
    });

    const { renderByDateView, renderByCouncilView, renderWatchlist, updateFilterOptionsVisibility } = renderer;
    const { renderCharts } = analytics;
    const { openModal, closeModal, copyCitationText, exportFilteredData, showToast, copyTextToClipboard } = modal;

    // Expose public handlers used by delegated events & tests
    window.toggleMaterialsAccordion = renderer.toggleMaterialsAccordion;
    window.setMinistryChartMetric = analytics.setMinistryChartMetric;
    window.setAnalyticsFiscalYear = analytics.setAnalyticsFiscalYear;

    // --- DYNAMICALLY POPULATE MINISTRY SELECT ---
    function populateMinistrySelect() {
      if (!el.ministrySelect || !window.MINISTRIES) return;
      el.ministrySelect.innerHTML = '';

      const allOption = document.createElement('option');
      allOption.value = 'ALL';
      allOption.textContent = 'すべての省庁・行政機関';
      el.ministrySelect.appendChild(allOption);

      const activeMinistryCodes = new Set();
      COUNCILS.forEach(c => { if (c && c.ministry) activeMinistryCodes.add(c.ministry); });
      MEETINGS.forEach(m => {
        const min = getMeetingMinistry(m);
        if (min) activeMinistryCodes.add(min);
      });

      const groups = { '府・省': [], '庁': [], '委員会': [], 'その他': [] };
      Object.values(window.MINISTRIES).forEach(min => {
        if (!activeMinistryCodes.has(min.code)) return;
        if (min.name.endsWith('府') || min.name.endsWith('省')) groups['府・省'].push(min);
        else if (min.name.endsWith('庁')) groups['庁'].push(min);
        else if (min.name.endsWith('委員会')) groups['委員会'].push(min);
        else groups['その他'].push(min);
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

    // --- PROGRESSIVE ARCHIVE LOADING ---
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
        if (el.archiveLoadingBanner) el.archiveLoadingBanner.classList.add('hidden');
        if (pendingModalMeetingId) {
          const resolvedMeeting = MEETINGS.find(m => m && m.id === pendingModalMeetingId);
          if (resolvedMeeting) {
            pendingModalMeetingId = '';
            openModal(resolvedMeeting);
          }
        }
        if (state.dateRangeFilter === 'ALL' || state.dateRangeFilter === 'PREV_YEAR' || pendingFocusCouncilId || isSingleCouncilMode()) {
          if (pendingFocusCouncilId) pendingFocusCouncilId = '';
          renderMainView();
        }
      }
    }

    // --- VIEW & CONTROL SYNC ---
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

    function syncSingleCouncilModeUI() {
      const active = isSingleCouncilMode();
      if (el.body && el.body.classList) el.body.classList.toggle('single-council-mode', active);
      if (el.heroStatsStrip && el.heroStatsStrip.classList) el.heroStatsStrip.classList.toggle('hidden', active);
      if (el.viewModeToggle && el.viewModeToggle.classList) el.viewModeToggle.classList.toggle('hidden', active);
      if (el.filterPanel && el.filterPanel.classList) el.filterPanel.classList.toggle('hidden', active);
      if (el.singleCouncilBar && el.singleCouncilBar.classList) el.singleCouncilBar.classList.toggle('hidden', !active);
    }

    function exitSingleCouncilMode({ rerender = true } = {}) {
      state.focusedCouncilId = null;
      pendingFocusCouncilId = '';
      state.expandedCouncilIds.clear();
      syncSingleCouncilModeUI();
      if (rerender) renderMainView();
      else syncUrlWithState();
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
        if (parsed.analyticsFiscalYear) state.analyticsFiscalYear = parsed.analyticsFiscalYear;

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
            if (window.HAS_ARCHIVE && !isArchiveLoaded) pendingFocusCouncilId = parsed.councilId;
          }
        }

        syncControlsFromState();
        syncSingleCouncilModeUI();

        if (state.currentTab !== 'main') switchTab(state.currentTab);
        else if (!isInitial) switchTab('main');

        renderMainView();

        if (parsed.meetingId) {
          const targetMeeting = MEETINGS.find(m => m && m.id === parsed.meetingId);
          if (targetMeeting) openModal(targetMeeting);
          else if (window.HAS_ARCHIVE && !isArchiveLoaded) pendingModalMeetingId = parsed.meetingId;
        } else if (!isInitial && state.activeModalMeeting) {
          closeModal();
        }
      } finally {
        isRestoringFromUrl = false;
      }
      updateDocumentTitle();
    }

    function initTheme() {
      document.documentElement.setAttribute('data-theme', state.theme);
      el.body.setAttribute('data-theme', state.theme);
    }

    function toggleTheme() {
      state.theme = state.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', state.theme);
      el.body.setAttribute('data-theme', state.theme);
      setStoredItem('pmhub_theme', state.theme);
      if (state.currentTab === 'analytics') renderCharts();
      showToast(`テーマを${state.theme === 'dark' ? 'ダーク' : 'ライト'}モードに切り替えました`);
    }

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
      if (el.watchlistActiveCount) el.watchlistActiveCount.textContent = state.watchedCouncilIds.size;

      if (el.statLastUpdate) {
        if (LAST_CRAWL_TIME) el.statLastUpdate.textContent = formatDate(LAST_CRAWL_TIME);
        else if (DATA_LAST_MODIFIED) el.statLastUpdate.textContent = formatDate(DATA_LAST_MODIFIED);
        else el.statLastUpdate.textContent = '—';
      }
    }

    function switchTab(tabName) {
      const wasSingleCouncil = Boolean(state.focusedCouncilId);
      if (!isRestoringFromUrl && wasSingleCouncil) {
        state.focusedCouncilId = null;
        pendingFocusCouncilId = '';
        state.expandedCouncilIds.clear();
      }
      state.currentTab = tabName;
      el.navTabs.forEach(t => t.classList.toggle('active', t.getAttribute('data-tab') === tabName));
      el.viewPanels.forEach(panel => panel.classList.remove('active'));
      const activePanel = document.getElementById(`view${capitalize(tabName)}`);
      if (activePanel) activePanel.classList.add('active');
      if (tabName === 'analytics') renderCharts();
      if (!isRestoringFromUrl && typeof window.scrollTo === 'function') {
        window.scrollTo({ top: 0, behavior: 'smooth' });
      }
      if (!isRestoringFromUrl && wasSingleCouncil) renderMainView();
      else {
        syncSingleCouncilModeUI();
        syncUrlWithState();
      }
    }

    function switchViewMode(mode) {
      if (state.viewMode === mode) return;
      state.viewMode = mode;
      if (el.modeByCouncilBtn) el.modeByCouncilBtn.classList.toggle('active', mode === 'BY_COUNCIL');
      if (el.modeByDateBtn) el.modeByDateBtn.classList.toggle('active', mode === 'BY_DATE');
      if (el.byCouncilView) el.byCouncilView.classList.toggle('hidden', mode !== 'BY_COUNCIL');
      if (el.byDateView) el.byDateView.classList.toggle('hidden', mode !== 'BY_DATE');
      renderMainView();
    }

    function renderMainView() {
      syncSingleCouncilModeUI();
      updateFilterOptionsVisibility();
      if (isSingleCouncilMode() || state.viewMode === 'BY_COUNCIL') {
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
      if (el.newArrivalFilterBtn) el.newArrivalFilterBtn.classList.remove('active');
      if (el.watchlistFilterBtn) el.watchlistFilterBtn.classList.remove('active');
      el.keywordChips.forEach(c => c.classList.remove('active'));
      renderMainView();
      showToast('検索・絞り込み条件をクリアしました');
    }

    window.removeFilterTag = function (key) {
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

    window.toggleCouncilAccordion = function (councilId) {
      if (isSingleCouncilMode() && state.focusedCouncilId === councilId) return;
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

    window.handleCouncilAccordionKeydown = function (e, councilId) {
      if (isSingleCouncilMode() && state.focusedCouncilId === councilId) return;
      if (e.key === 'Enter' || e.key === ' ') {
        if (e.target && (e.target.tagName === 'A' || e.target.tagName === 'BUTTON' || (typeof e.target.closest === 'function' && e.target.closest('a, button')))) {
          return;
        }
        e.preventDefault();
        window.toggleCouncilAccordion(councilId);
      }
    };

    window.toggleWatchlist = function (councilId) {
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

    // --- EVENT LISTENERS ---
    function copyCouncilShareUrl(cid) {
      if (!cid) return;
      copyTextToClipboard(buildShareUrl({ focusedCouncilId: cid })).then(ok => {
        showToast(ok ? '会議体の直リンクURLをコピーしました 🔗' : 'URLのコピーに失敗しました');
      });
    }

    function copyMeetingShareUrl(mid) {
      if (!mid) return;
      const mObj = MEETINGS.find(m => m && m.id === mid);
      copyTextToClipboard(buildShareUrl({ focusedCouncilId: (mObj && mObj.councilId) || null, focusedMeetingId: mid })).then(ok => {
        showToast(ok ? '開催回の直リンクURLをコピーしました 🔗' : 'URLのコピーに失敗しました');
      });
    }

    function setupEventListeners() {
      el.themeToggleBtn.addEventListener('click', toggleTheme);
      if (el.aiSummaryToggleBtn) {
        updateAiSummaryButtonUI();
        el.aiSummaryToggleBtn.addEventListener('click', toggleAiSummaryFeature);
      }
      el.brandLogo.addEventListener('click', () => { switchTab('main'); resetFilters(); });
      el.navTabs.forEach(tab => tab.addEventListener('click', () => switchTab(tab.getAttribute('data-tab'))));
      if (el.modeByCouncilBtn) el.modeByCouncilBtn.addEventListener('click', () => switchViewMode('BY_COUNCIL'));
      if (el.modeByDateBtn) el.modeByDateBtn.addEventListener('click', () => switchViewMode('BY_DATE'));
      if (el.backToAllCouncilsBtn) el.backToAllCouncilsBtn.addEventListener('click', () => exitSingleCouncilMode({ rerender: true }));

      let searchDebounceTimer = null;
      el.searchInput.addEventListener('input', e => {
        state.searchQuery = e.target.value.trim();
        el.clearSearchBtn.classList.toggle('hidden', state.searchQuery === '');
        if (e && e.isTrusted) {
          clearTimeout(searchDebounceTimer);
          searchDebounceTimer = setTimeout(() => renderMainView(), 150);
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
      el.ministrySelect.addEventListener('change', e => { state.ministryFilter = e.target.value; renderMainView(); });
      el.categorySelect.addEventListener('change', e => { state.categoryFilter = e.target.value; renderMainView(); });
      el.docTypeSelect.addEventListener('change', e => { state.docTypeFilter = e.target.value; renderMainView(); });
      el.dateRangeSelect.addEventListener('change', e => {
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
          el.newArrivalFilterBtn.classList.toggle('active', state.newArrivalOnly);
          showToast(state.newArrivalOnly ? '最新クロールの新着（会議体・開催回）に絞り込みました ✨' : '全件表示に戻しました');
          renderMainView();
        });
      }
      if (el.watchlistFilterBtn) {
        el.watchlistFilterBtn.addEventListener('click', () => {
          state.watchlistOnly = !state.watchlistOnly;
          el.watchlistFilterBtn.classList.toggle('active', state.watchlistOnly);
          if (state.watchlistOnly) {
            showToast(state.watchedCouncilIds.size === 0
              ? '現在ウォッチ中の会議体がありません。「ウォッチ」ボタンで会議体を登録してください'
              : `ウォッチ対象 (${state.watchedCouncilIds.size}件) に絞り込みました ⭐`);
          } else {
            showToast('全件表示に戻しました');
          }
          renderMainView();
        });
      }
      el.sortBySelect.addEventListener('change', e => { state.sortBy = e.target.value; renderMainView(); });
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

      el.exportDataBtn.addEventListener('click', exportFilteredData);
      if (el.copyShareUrlBtn) {
        el.copyShareUrlBtn.addEventListener('click', async () => {
          const copied = await copyTextToClipboard(buildShareUrl());
          showToast(copied ? '現在の表示状態のURLをクリップボードにコピーしました 🔗' : 'URLのコピーに失敗しました');
        });
      }
      if (el.copyModalShareUrlBtn) {
        el.copyModalShareUrlBtn.addEventListener('click', async () => {
          if (!state.activeModalMeeting) return;
          const m = state.activeModalMeeting;
          const copied = await copyTextToClipboard(buildShareUrl({ councilId: null, focusedCouncilId: m.councilId || null, activeModalMeeting: m }));
          showToast(copied ? 'この開催回の直リンクURLをコピーしました 🔗' : 'URLのコピーに失敗しました');
        });
      }
      if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
        window.addEventListener('popstate', () => applyUrlStateFromLocation(false));
      }
      if (el.copyRssBtn) {
        el.copyRssBtn.addEventListener('click', () => {
          navigator.clipboard.writeText(el.rssUrlInput.value);
          showToast('RSS連携URLをクリップボードにコピーしました');
        });
      }
      if (el.copyCitationBtn) el.copyCitationBtn.addEventListener('click', copyCitationText);

      el.modalCloseBtn.addEventListener('click', closeModal);
      el.documentModalOverlay.addEventListener('click', e => {
        if (e.target === el.documentModalOverlay) closeModal();
      });
      document.addEventListener('keydown', e => {
        if (e.key === 'Escape' && el.documentModalOverlay && !el.documentModalOverlay.classList.contains('hidden')) {
          closeModal();
        }
      });

      const ministryMetricBtnGroup = document.getElementById('ministryMetricBtnGroup');
      if (ministryMetricBtnGroup) {
        ministryMetricBtnGroup.addEventListener('click', e => {
          const metricBtn = e.target && e.target.closest ? e.target.closest('.btn-chart-metric[data-metric]') : null;
          if (!metricBtn) return;
          const metric = metricBtn.getAttribute('data-metric');
          if (metric) analytics.setMinistryChartMetric(metric);
        });
      }
      const analyticsFySelect = document.getElementById('analyticsFiscalYearSelect');
      if (analyticsFySelect) {
        analyticsFySelect.addEventListener('change', e => analytics.setAnalyticsFiscalYear(e.target.value));
      }

      document.addEventListener('click', e => {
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
          if (cid) window.toggleWatchlist(cid);
          return;
        }
        const tagRemoveBtn = target.closest('.active-tag-remove[data-filter-tag-key]');
        if (tagRemoveBtn) {
          const key = tagRemoveBtn.getAttribute('data-filter-tag-key');
          if (key) window.removeFilterTag(key);
          return;
        }
        const matToggleBtn = target.closest('.materials-toggle-btn[data-meeting-id]');
        if (matToggleBtn) {
          renderer.toggleMaterialsAccordion(matToggleBtn, matToggleBtn.getAttribute('data-meeting-id'));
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
          if (cid) window.toggleCouncilAccordion(cid);
        }
      });

      document.addEventListener('keydown', e => {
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
          if (cid) window.handleCouncilAccordionKeydown(e, cid);
        }
      });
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
        el.retryLoadBtn.addEventListener('click', () => window.location.reload());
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
  });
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
