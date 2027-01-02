/* ==========================================================================
   政策会議ウォッチ (PM-HUB) - Card & List Rendering Module
   ========================================================================== */

(function (global) {
  'use strict';

  function createRenderer(ctx) {
    const { state, el, getData, helpers } = ctx;
    const {
      escapeHtml,
      sanitizeUrl,
      formatDate,
      normalizeForSearch,
      sortMeetings,
      sortCouncils
    } = helpers.utils;

    function toggleMaterialsAccordion(btn, meetingId) {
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
    }

    function renderMaterialsAccordionHTML(materials, meetingId, officialUrl, label = '資料リストを開く', emptyText = '配付資料はありません') {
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

    function renderActiveFilterTags(count) {
      const { MINISTRIES } = getData();
      const activeTags = [];

      if (state.searchQuery) activeTags.push({ label: `検索: "${state.searchQuery}"`, key: 'search' });
      if (state.newArrivalOnly) activeTags.push({ label: '✨ 新着のみ', key: 'newArrivalOnly' });
      if (state.watchlistOnly) activeTags.push({ label: '⭐ ウォッチ対象のみ', key: 'watchlistOnly' });
      if (state.ministryFilter !== 'ALL') activeTags.push({ label: `省庁: ${MINISTRIES[state.ministryFilter]?.name || state.ministryFilter}`, key: 'ministry' });
      if (state.categoryFilter !== 'ALL') activeTags.push({ label: `会議種別: ${helpers.getCategoryLabel(state.categoryFilter)}`, key: 'category' });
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
          PAST_YEAR: '直近1年間',
          YEAR: '今年度',
          PREV_YEAR: '昨年度',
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

    function createTimelineCardHTML(meeting) {
      const { MINISTRIES } = getData();
      const isNew = Boolean(meeting.isNewlyDiscovered);
      const meetingMinistry = helpers.getMeetingMinistry(meeting);
      const meetingCategory = helpers.getMeetingCategory(meeting);
      const minInfo = MINISTRIES[meetingMinistry] || { name: meetingMinistry, color: '#3b82f6' };
      const categoryName = helpers.getCategoryLabel(meetingCategory);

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
              ${escapeHtml(helpers.getCouncilName(meeting))}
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

    function renderByDateView() {
      const { meetingCounts } = getData();
      const filtered = helpers.filterMeetings();
      const sorted = sortMeetings(filtered, state.sortBy, meetingCounts);

      renderActiveFilterTags(filtered.length);

      if (sorted.length === 0) {
        el.timelineFeed.innerHTML = '';
        el.noResultsState.classList.remove('hidden');
        return;
      }

      el.noResultsState.classList.add('hidden');
      el.timelineFeed.innerHTML = sorted.map(meeting => createTimelineCardHTML(meeting)).join('');
    }

    function updateFilterOptionsVisibility() {
      const { COUNCILS, MEETINGS } = getData();
      const activeMinistries = new Set();
      const activeCategories = new Set();

      if (state.viewMode === 'BY_COUNCIL') {
        COUNCILS.forEach(c => {
          if (helpers.councilMatchesFilters(c, 'ministry') && c.ministry) activeMinistries.add(c.ministry);
          if (helpers.councilMatchesFilters(c, 'category') && c.category) activeCategories.add(c.category);
        });
      } else {
        MEETINGS.forEach(m => {
          if (helpers.meetingMatchesFilters(m, 'ministry')) {
            const min = helpers.getMeetingMinistry(m);
            if (min) activeMinistries.add(min);
          }
          if (helpers.meetingMatchesFilters(m, 'category')) {
            const cat = helpers.getMeetingCategory(m);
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
      const { MINISTRIES, meetingsByCouncilMap, meetingCounts } = getData();
      const minInfo = MINISTRIES[c.ministry] || { name: c.ministry };
      const isWatching = state.watchedCouncilIds.has(c.id);
      const pastYearDisplay = helpers.formatPastYearCountDisplay(c);
      const latestDateDisplay = helpers.getCouncilLatestDate(c);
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
        if (!matchCouncil) {
          councilMeetings = councilMeetings.filter(m => {
            const mName = m.name || '';
            return queries.every(q =>
              normalizeForSearch(mName).includes(q) ||
              (m.summary ? normalizeForSearch(m.summary).includes(q) : false) ||
              (m.tags ? m.tags.some(t => t && normalizeForSearch(t).includes(q)) : false) ||
              (m.materials ? m.materials.some(mat => normalizeForSearch(mat.name).includes(q)) : false)
            );
          });
        }
      }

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
                <span class="badge-category">${helpers.getCategoryLabel(c.category)}</span>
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
      const { councilsMap, meetingsByCouncilMap, meetingCounts } = getData();

      const singleMode = helpers.isSingleCouncilMode();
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
        const list = helpers.filterCouncils();
        sorted = sortCouncils(list, state.sortBy, {
          getLatestDate: helpers.getCouncilLatestDate,
          meetingsMap: meetingsByCouncilMap,
          counts: meetingCounts
        });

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

    function renderWatchlist() {
      const { COUNCILS, MINISTRIES } = getData();
      const watchedList = COUNCILS.filter(c => state.watchedCouncilIds.has(c.id));

      if (watchedList.length === 0) {
        el.watchlistItems.innerHTML = `<p class="text-sm">現在登録中の会議体はありません。「会議一覧」の会議体別ビューからお気に入りの会議体を追加してください。</p>`;
        if (el.rssUrlInput) {
          el.rssUrlInput.value = 'https://pm-hub.gov.example/rss/feed.xml';
        }
      } else {
        el.watchlistItems.innerHTML = watchedList.map(c => {
          const minInfo = MINISTRIES[c.ministry] || { name: c.ministry };
          const pastYearDisplay = helpers.formatPastYearCountDisplay(c);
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

    return {
      toggleMaterialsAccordion,
      renderMaterialsAccordionHTML,
      renderActiveFilterTags,
      createTimelineCardHTML,
      renderByDateView,
      updateFilterOptionsVisibility,
      buildCouncilCardHTML,
      renderByCouncilView,
      renderWatchlist
    };
  }

  if (global) {
    global.PMHubRender = { createRenderer };
  }
})(typeof window !== 'undefined' ? window : globalThis);
