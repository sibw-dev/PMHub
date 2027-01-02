/* ==========================================================================
   政策会議ウォッチ (PM-HUB) - Pure Utility & URL State Helpers
   ========================================================================== */

(function (global) {
  'use strict';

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

  // --- DATE & TEXT HELPERS ---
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
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  function sanitizeUrl(url) {
    if (!url) return '#';
    const trimmed = String(url).trim();
    // Remove control characters to prevent bypasses
    const sanitizedUrl = trimmed.replace(/[\u0000-\u001F\u007F-\u009F]/g, '');
    const lowerUrl = sanitizedUrl.toLowerCase();

    // Whitelist safe protocols and relative paths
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

  function sanitizeCsvField(field) {
    if (typeof field !== 'string') return field;
    if (
      field.startsWith('=') ||
      field.startsWith('+') ||
      field.startsWith('-') ||
      field.startsWith('@')
    ) {
      return "'" + field;
    }
    return field;
  }

  function capitalize(str) {
    if (!str) return '';
    return str.charAt(0).toUpperCase() + str.slice(1);
  }

  function getReferenceDate() {
    return new Date();
  }

  // --- FILTERING & SORTING HELPERS ---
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

  function sortMeetings(list, sortBy = 'NEWEST', counts = {}) {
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

  function sortCouncils(list, sortBy = 'NEWEST', options = {}) {
    const {
      getLatestDate = (c => (c && c.latestDate) || '-'),
      meetingsMap = new Map(),
      counts = {}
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

  // --- URL SEARCH PARAMS SERIALIZATION ---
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

  const PMHubUtils = {
    getFiscalYear,
    formatDate,
    escapeHtml,
    sanitizeUrl,
    sanitizeCsvField,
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
  };

  if (global) {
    global.PMHubUtils = PMHubUtils;
  }
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = PMHubUtils;
  }
})(typeof window !== 'undefined' ? window : globalThis);
