/* ==========================================================================
   PMHub Admin Dashboard - TAB 1: Crawler, Discovery, PMM & Backup (tab_crawler.js)
   ========================================================================== */
(function(App) {
  'use strict';

  const { escHtml, escAttr, sanitizeUrl } = App;

  let isRunningDiscovery = false;
  let isRunningMeetingCrawl = false;

  // --- 0. Backup & Rollback Manager ---
  async function loadBackupStatus() {
    const countBadge = document.getElementById('adminBackupCountBadge');
    const timeBadge = document.getElementById('adminLatestBackupTime');
    const rollbackBtn = document.getElementById('adminRollbackBtn');
    try {
      const res = await fetch('/api/backups');
      if (!res.ok) return;
      const data = await res.json();
      const backups = data.backups || [];
      if (countBadge) countBadge.textContent = `${backups.length} 世代保持中`;
      if (backups.length > 0) {
        if (timeBadge) timeBadge.textContent = `${backups[0].createdAt} (${backups[0].filename})`;
        if (rollbackBtn) {
          rollbackBtn.disabled = false;
          rollbackBtn.title = `直前のバックアップ (${backups[0].filename}) にロールバックします`;
        }
      } else {
        if (timeBadge) timeBadge.textContent = 'なし (初期状態)';
        if (rollbackBtn) rollbackBtn.disabled = true;
      }
    } catch (e) {
      console.warn('Failed to load backup status:', e);
      if (countBadge) countBadge.textContent = '取得エラー';
    }
  }

  async function rollbackDataJson() {
    const rollbackBtn = document.getElementById('adminRollbackBtn');
    if (!confirm('【確認】直前世代（1世代前）のバックアップファイルから docs/data.json をロールバック（復元）しますか？\n\n※ 誤操作防止のため、現在の状態も自動で退避バックアップされます。')) {
      return;
    }

    if (rollbackBtn) {
      rollbackBtn.disabled = true;
      rollbackBtn.textContent = '⏳ ロールバック復元中…';
    }

    try {
      const res = await fetch('/api/rollback-data', { method: 'POST' });
      const data = await res.json();
      if (!res.ok || data.status === 'error') {
        throw new Error(data.message || `HTTP ${res.status}`);
      }

      alert(`✅ ロールバック成功！\n\n${data.message}\n・会議体数: ${data.councilsCount} 件\n・会議データ数: ${data.meetingsCount} 件\n・最終クロール日時: ${data.lastCrawlTime}`);

      loadBackupStatus();
      updateDataJsonInspector();
      if (typeof window.loadAndRenderAllData === 'function') {
        await window.loadAndRenderAllData();
      } else {
        location.reload();
      }
    } catch (e) {
      alert(`❌ ロールバック失敗: ${e.message || e}`);
    } finally {
      if (rollbackBtn) {
        rollbackBtn.disabled = false;
        rollbackBtn.textContent = '⏮ 1世代前のバックアップにロールバック';
      }
    }
  }

  // --- 0.5. PMM Local Materials Manager ---
  async function loadPmmStatus() {
    try {
      const res = await fetch('/api/materials/status');
      if (!res.ok) return;
      const data = await res.json();
      if (data.status !== 'success' || !data.summary) return;
      const s = data.summary;
      const totalDownloaded = s.downloadedCount ?? ((s.downloaded_count || 0) + (s.council_downloaded_count || 0));
      const totalPending = s.pendingCount ?? ((s.pending_count || 0) + (s.council_pending_count || 0));
      const totalFailed = s.failedCount ?? ((s.failed_count || 0) + (s.council_failed_count || 0));
      const totalSizeMb = (s.totalSizeBytes ?? ((s.total_size_bytes || 0) + (s.council_total_size_bytes || 0))) / (1024 * 1024);

      const elDownloaded = document.getElementById('statPmmDownloaded');
      const elPending = document.getElementById('statPmmPending');
      const elFailed = document.getElementById('statPmmFailed');
      const elSize = document.getElementById('statPmmSize');

      if (elDownloaded) elDownloaded.textContent = `${totalDownloaded.toLocaleString()} 件`;
      if (elPending) elPending.textContent = `${totalPending.toLocaleString()} 件`;
      if (elFailed) elFailed.textContent = `${totalFailed.toLocaleString()} 件`;
      if (elSize) elSize.textContent = totalSizeMb >= 1024 ? `${(totalSizeMb / 1024).toFixed(2)} GB` : `${totalSizeMb.toFixed(1)} MB`;
    } catch (e) {
      console.warn('Failed to load PMM status:', e);
    }
  }

  async function syncPmmStatus() {
    const btn = document.getElementById('btnSyncPmmStatus');
    if (btn) {
      btn.disabled = true;
      btn.textContent = '⏳ ローカル実体スキャン中…';
    }
    try {
      const res = await fetch('/api/materials/sync-status', { method: 'POST' });
      const data = await res.json();
      if (!res.ok || data.status === 'error') {
        throw new Error(data.message || `HTTP ${res.status}`);
      }
      const st = data.stats || {};
      alert(`✅ ローカル格納状況の同期が完了しました！\n\n・取得済ファイル: ${st.matched?.toLocaleString() || 0} 件\n・未取得ファイル: ${st.pending?.toLocaleString() || 0} 件\n・ローカル総容量: ${st.total_size_gb || 0} GB`);
      loadPmmStatus();
    } catch (e) {
      alert(`❌ 格納状況同期失敗: ${e.message || e}`);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = '🔄 格納状況を再スキャンして同期';
      }
    }
  }

  async function startPmmDownload() {
    const btn = document.getElementById('btnStartPmmDownload');
    if (!confirm('【PMM】未取得の配付資料・会議体資料をローカル（local_docs/）へダウンロードしますか？\n\n※ 省庁ごとに1.0秒間隔で順次安全に取得されます。')) {
      return;
    }
    if (btn) {
      btn.disabled = true;
      btn.textContent = '⏳ ローカル保存処理中…';
    }
    try {
      const res = await fetch('/api/materials/download', { method: 'POST' });
      const data = await res.json();
      if (!res.ok || data.status === 'error') {
        throw new Error(data.message || `HTTP ${res.status}`);
      }
      alert(`⚡ ローカル保存タスクを開始しました。\n\n${data.message || '完了までバックグラウンドで実行されます。'}`);
      loadPmmStatus();
    } catch (e) {
      alert(`❌ ローカル保存開始失敗: ${e.message || e}`);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = '⚡ 未取得資料の一括ローカル保存を開始';
      }
    }
  }

  // --- 1. Council Discovery Engine ---
  async function startDiscovery() {
    if (isRunningDiscovery) return;
    isRunningDiscovery = true;

    const modeSelect = document.getElementById('discoveryModeSelect');
    const ministrySelect = document.getElementById('discoveryMinistrySelect');
    const discMode = modeSelect ? modeSelect.value : 'normal';
    const discMinistry = (ministrySelect && ministrySelect.value !== 'ALL') ? ministrySelect.value : null;

    const modeLabel = discMode === 'ministry_news' ? '【省庁新着検知】' : '【通常一覧巡回】';
    const targetLabel = discMinistry ? `対象省庁: ${discMinistry}` : '対象: 全府省庁 (ALL)';
    alert(`【審議会ディスカバリー開始】${modeLabel} ${targetLabel} の検出巡回を開始します。`);

    const btn = document.getElementById('btnStartDiscovery');
    const fillEl = document.getElementById('discoveryProgressFill');
    const logsEl = document.getElementById('discoveryTerminalLogs');
    const summaryEl = document.getElementById('discoverySummaryBar');
    const resultCountEl = document.getElementById('discoveryResultCount');

    if (btn) {
      btn.disabled = true;
      btn.textContent = '⏳ 検出巡回中 (アクセス検証中)…';
    }
    if (fillEl) fillEl.style.width = '0%';
    if (logsEl) logsEl.innerHTML = '';
    if (summaryEl) summaryEl.style.display = 'none';

    const logLine = (msg, time = new Date().toTimeString().slice(0, 8)) => {
      if (!logsEl) return;
      const line = document.createElement('div');
      line.className = 'crawler-log-line';
      line.innerHTML = `<span class="crawler-log-time" style="color:#60a5fa;">[${time}]</span> <span>${msg}</span>`;
      logsEl.appendChild(line);
      logsEl.scrollTop = logsEl.scrollHeight;
    };

    if (discMode === 'ministry_news') {
      logLine(`各府省庁トップページおよび報道発表ポータルからの新着検知を開始します (${targetLabel})...`);
    } else {
      logLine(`全省庁の審議会等一覧ページ (councilsUrls) の巡回を開始します (${targetLabel})...`);
    }

    try {
      if (fillEl) fillEl.style.width = '5%';
      logLine('サーバー側ディスカバリーエンジン (discover_councils.py) を開始中...');

      const startRes = await fetch('/api/run-discovery', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode: discMode, ministry: discMinistry }),
      });
      if (!startRes.ok) {
        throw new Error('ディスカバリー開始リクエストに失敗しました');
      }

      let lastLogId = 0;
      let isDone = false;

      while (!isDone) {
        await new Promise(r => setTimeout(r, 600));
        try {
          const statusRes = await fetch(`/api/discovery-status?since_id=${lastLogId}`);
          if (statusRes.ok) {
            const statusData = await statusRes.json();

            if (fillEl && statusData.progress !== undefined) {
              fillEl.style.width = `${Math.max(5, statusData.progress)}%`;
            }

            if (statusData.logs && statusData.logs.length > 0) {
              statusData.logs.forEach(item => {
                const lineText = (typeof item === 'object' && item.text) ? item.text : item;
                logLine(lineText);
                if (typeof item === 'object' && item.id) {
                  lastLogId = Math.max(lastLogId, item.id);
                }
              });
              if (statusData.latest_log_id) {
                lastLogId = Math.max(lastLogId, statusData.latest_log_id);
              }
            }

            if (btn && statusData.current_idx && statusData.total_ministries) {
              btn.textContent = `⏳ 検出巡回中 [${statusData.current_idx}/${statusData.total_ministries} 省庁] (検出: ${statusData.discovered_count}件)…`;
            }

            if (!statusData.running) {
              isDone = true;
              if (statusData.error) {
                logLine(`[ERROR] ディスカバリーエラー: ${statusData.error}`);
              } else {
                if (fillEl) fillEl.style.width = '100%';
                const discovered = statusData.result || [];
                logLine(`✅ ディスカバリー完了: 合計 ${discovered.length} 件の新規会議体（正規URL）を検出・保存しました`);

                const addedCount = App.integrateDiscoveredCouncils(discovered);
                if (summaryEl) summaryEl.style.display = 'flex';
                if (resultCountEl) {
                  resultCountEl.textContent = `✨ 新規会議体 ${discovered.length} 件を検出しました！（未レビューとして追加: ${addedCount} 件）`;
                }
              }
              return;
            }
          }
        } catch (pollErr) {
          console.warn('Status poll error:', pollErr);
        }
      }
    } catch (e) {
      logLine(`[WARN] ローカルサーバーAPI接続エラー: ${e}`);
    } finally {
      isRunningDiscovery = false;
      if (btn) {
        btn.disabled = false;
        btn.textContent = '⚡ 実行';
      }
    }

    // Client-side simulation fallback if server is not running
    const ministries = App.state.ministries || {};
    logLine('[WARN] ブラウザ直接巡回シミュレーションを実行します...');
    const targetMinistries = Object.keys(ministries).filter(
      k => ministries[k].hasCouncils !== false && ministries[k].councilsUrls && ministries[k].councilsUrls.length
    );
    let idx = 0;
    const interval = setInterval(() => {
      if (idx < targetMinistries.length) {
        const code = targetMinistries[idx];
        const m = ministries[code];
        idx++;
        const pct = Math.round((idx / targetMinistries.length) * 100);
        if (fillEl) fillEl.style.width = pct + '%';
        logLine(`[${pct}%] 省庁ページ巡回完了: ${m.name} (${code}) - 審議会URL ${m.councilsUrls.length} 件`);
      } else {
        clearInterval(interval);
        if (fillEl) fillEl.style.width = '100%';
        logLine('全省庁の審議会一覧巡回が完了しました。');
        if (btn) {
          btn.disabled = false;
          btn.textContent = '⚡ 実行';
        }
      }
    }, 80);
  }

  // --- 2. Meeting Crawler Engine ---
  async function stopMeetingCrawl() {
    const stopBtn = document.getElementById('adminStopCrawlBtn');
    if (stopBtn) {
      stopBtn.disabled = true;
      stopBtn.textContent = '🛑 停止処理中…';
    }
    try {
      const res = await fetch('/api/stop-crawler', { method: 'POST' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      console.log('Stop response:', data);
    } catch (e) {
      alert(`停止リクエスト失敗: ${e.message || e}`);
      if (stopBtn) stopBtn.disabled = false;
    }
  }

  async function startMeetingCrawl() {
    if (isRunningMeetingCrawl) return;
    isRunningMeetingCrawl = true;

    const btn = document.getElementById('adminStartCrawlBtn');
    const stopBtn = document.getElementById('adminStopCrawlBtn');
    const logInfo = document.getElementById('adminCrawlerLogFileInfo');
    const logPath = document.getElementById('adminCrawlerLogFilePath');
    const progressFill = document.getElementById('adminProgressFill');
    const logs = document.getElementById('adminTerminalLogs');

    const modeSelect = document.getElementById('crawlModeSelect');
    const ministrySelect = document.getElementById('crawlMinistrySelect');
    const recentYearsSelect = document.getElementById('crawlRecentYearsSelect');
    const recheckRecentSelect = document.getElementById('crawlRecheckRecentSelect');
    const fullCheckCheckbox = document.getElementById('crawlFullCheckOption');
    const includeClosedCheckbox = document.getElementById('crawlIncludeClosedOption');

    const crawlOptions = {
      mode: modeSelect ? modeSelect.value : 'normal',
      ministry: (ministrySelect && ministrySelect.value !== 'ALL') ? ministrySelect.value : null,
      recent_years: recentYearsSelect ? recentYearsSelect.value : '2',
      recheck_recent: recheckRecentSelect ? parseInt(recheckRecentSelect.value, 10) : 1,
      full_check: fullCheckCheckbox ? fullCheckCheckbox.checked : false,
      include_closed: includeClosedCheckbox ? includeClosedCheckbox.checked : false,
    };

    if (btn) {
      btn.disabled = true;
      btn.textContent = '⏳ クロール中…';
    }
    if (stopBtn) {
      stopBtn.style.display = 'inline-block';
      stopBtn.disabled = false;
      stopBtn.textContent = '🛑 クロール停止';
    }
    if (progressFill) progressFill.style.width = '0%';
    if (logs) logs.innerHTML = '';
    if (logInfo) logInfo.style.display = 'none';

    const logLine = (msg, time = new Date().toTimeString().slice(0, 8)) => {
      if (!logs) return;
      const line = document.createElement('div');
      line.className = 'crawler-log-line';
      line.innerHTML = `<span class="crawler-log-time" style="color: #60a5fa;">[${time}]</span> <span>${msg}</span>`;
      logs.appendChild(line);
      logs.scrollTop = logs.scrollHeight;
    };

    const modeLabel = crawlOptions.mode === 'ministry_news' ? '【省庁新着検知】' : '【通常個別探索】';
    const targetLabel = crawlOptions.ministry ? `対象: ${crawlOptions.ministry}` : '対象: 全府省庁 (ALL)';
    const yearsLabel = crawlOptions.recent_years === '0'
      ? 'Monthly休眠のみ(Daily・Weekly除外)'
      : (crawlOptions.recent_years === 'all' ? '全期間(除外なし)' : `${crawlOptions.recent_years}年(Daily除外)`);
    logLine('バックエンドの Python クローラー (admin/crawler.py) を起動しています...');
    logLine(`実行設定: ${modeLabel} ${targetLabel} (範囲: ${yearsLabel}, 再検査: ${crawlOptions.recheck_recent}回)`);

    try {
      const res = await fetch('/api/run-crawler', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(crawlOptions),
      });
      if (!res.ok) {
        throw new Error(`サーバーエラー (HTTP ${res.status}): ローカルサーバーが起動しているか確認してください。`);
      }
      const initData = await res.json();
      logLine(`サーバー応答: ${initData.message || 'クロール開始'}`);

      let lastLogId = 0;
      const pollInterval = setInterval(async () => {
        try {
          const statusRes = await fetch(`/api/crawler-status?since_id=${lastLogId}`);
          if (!statusRes.ok) return;
          const data = await statusRes.json();

          if (data.log_file && logInfo && logPath) {
            logInfo.style.display = 'block';
            logPath.textContent = data.log_file;
          }

          if (data.stopping && stopBtn) {
            stopBtn.disabled = true;
            stopBtn.textContent = '🛑 停止処理中…';
          }

          if (data.logs && data.logs.length > 0) {
            data.logs.forEach(item => {
              const lineText = (typeof item === 'object' && item.text) ? item.text : item;
              logLine(lineText);
              if (typeof item === 'object' && item.id) {
                lastLogId = Math.max(lastLogId, item.id);
              }
            });
            if (data.latest_log_id) {
              lastLogId = Math.max(lastLogId, data.latest_log_id);
            }
          }

          if (progressFill && data.progress !== undefined) {
            progressFill.style.width = Math.min(100, Math.max(0, data.progress)) + '%';
          }

          if (btn && data.current_council) {
            btn.textContent = `⏳ クロール中 (${data.current_idx || 0}/${data.total_councils || 0})…`;
          }

          if (!data.running) {
            clearInterval(pollInterval);
            isRunningMeetingCrawl = false;
            if (progressFill) progressFill.style.width = '100%';
            if (btn) {
              btn.disabled = false;
              btn.textContent = '⚡ 実行';
            }
            if (stopBtn) {
              stopBtn.style.display = 'none';
              stopBtn.disabled = false;
              stopBtn.textContent = '🛑 クロール停止';
            }

            if (data.error) {
              logLine(`[ERROR] クローラー実行エラー: ${data.error}`);
              alert(`クローラー実行中にエラーが発生しました: ${data.error}`);
            } else {
              loadAndRenderNewMeetings();
              updateDataJsonInspector();
            }
          }
        } catch (pollErr) {
          console.warn('Crawler status polling error:', pollErr);
        }
      }, 600);
    } catch (e) {
      logLine(`[ERROR] クロール起動に失敗しました: ${e.message || e}`);
      alert(`クロール起動エラー: ${e.message || e}`);
      if (btn) {
        btn.disabled = false;
        btn.textContent = '⚡ 実行';
      }
      if (stopBtn) {
        stopBtn.style.display = 'none';
      }
      isRunningMeetingCrawl = false;
    }
  }

  // --- 2.5. Newly Discovered Meetings Preview ---
  function jumpToAutoCrawledMeetings(meetingId) {
    App.switchTab('tab-meetings');
    const crawlSel = document.getElementById('filterMeetingsCrawlStatus');
    const searchEl = document.getElementById('filterMeetingsSearch');
    if (meetingId && searchEl) {
      if (crawlSel) crawlSel.value = '';
      searchEl.value = meetingId;
    } else if (crawlSel) {
      crawlSel.value = 'auto_unverified';
      if (searchEl) searchEl.value = '';
    }
    if (typeof window.renderMeetingsList === 'function') window.renderMeetingsList();
  }

  async function loadAndRenderNewMeetings() {
    try {
      const daysEl = document.getElementById('newMeetingsDaysSelect');
      const unvEl = document.getElementById('newMeetingsUnverifiedOnly');
      const days = daysEl ? daysEl.value : '7';
      const unv = (unvEl && unvEl.checked) ? '1' : '0';
      const res = await fetch(`/api/new-meetings?days=${encodeURIComponent(days)}&unverified_only=${unv}&limit=100`);
      if (!res.ok) return;
      const data = await res.json();
      const section = document.getElementById('newlyDiscoveredSection');
      const countEl = document.getElementById('newlyDiscoveredCount');
      const container = document.getElementById('newlyDiscoveredListContainer');
      if (!section || !container) return;

      const meets = data.meetings || [];
      const totalCount = data.count !== undefined ? data.count : meets.length;
      section.style.display = 'block';
      if (countEl) countEl.textContent = totalCount;

      if (meets.length === 0) {
        container.innerHTML = '<div style="padding: 1rem; text-align: center; color: var(--text-muted); font-size: 0.85rem;">該当する自動クロール追加・更新データはありません。条件（期間や未補正フィルタ）を変更して確認できます。</div>';
        return;
      }

      const councilsList = App.state.allCouncils || [];
      container.innerHTML = meets.map(m => {
        const matCount = (m.materials || []).length;
        const matPdfCount = (m.materials || []).filter(x => (x.url || '').toLowerCase().endsWith('.pdf')).length;
        const stamp = m.lastUpdatedFromCrawl ? `資料更新: ${m.lastUpdatedFromCrawl}` : (m.discoveredAt ? `新規検知: ${m.discoveredAt}` : '');
        const isLocked = m.manualLock === true;
        const badgeLabel = m.lastUpdatedFromCrawl ? 'UPDATED' : 'AUTO-NEW';
        const badgeColor = m.lastUpdatedFromCrawl ? '#38bdf8' : '#10b981';
        const councilLabel = m.councilName || (councilsList.find(c => c.id === m.councilId)?.name) || m.councilId;
        return `
          <div style="background: var(--bg-secondary); border: 1px solid rgba(16,185,129,0.3); border-radius: var(--radius-md); padding: 0.85rem 1rem;">
            <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 0.5rem; flex-wrap: wrap;">
              <div>
                <span class="badge" style="background: rgba(16,185,129,0.18); color:${badgeColor}; margin-right: 0.4rem; font-size: 0.72rem;">${badgeLabel}</span>
                ${isLocked ? '<span class="badge" style="background: rgba(251,191,36,0.15); color:#fbbf24; margin-right: 0.4rem; font-size: 0.72rem;">🔒 保護済</span>' : '<span class="badge" style="background: rgba(245,158,11,0.15); color:#f59e0b; margin-right: 0.4rem; font-size: 0.72rem;">⏳ 未補正</span>'}
                <span style="font-weight: 600; color: var(--text-primary); font-size: 0.95rem;">${escHtml(m.name || m.id)}</span>
                <span style="color: var(--text-muted); font-size: 0.82rem; margin-left: 0.5rem;">(${escHtml(councilLabel)})</span>
              </div>
              <span style="font-size: 0.8rem; color: #38bdf8; font-weight: 500; white-space: nowrap;">📅 ${escHtml(m.date || '日付未定')}</span>
            </div>
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.5rem; margin-top: 0.5rem; font-size: 0.8rem; color: var(--text-muted);">
              <div>
                <span>ID: <code>${escHtml(m.id)}</code></span>
                <span style="margin-left: 0.8rem;">配布資料: <strong style="color: var(--text-primary);">${matCount}</strong> 件 (PDF: <strong style="color:#10b981;">${matPdfCount}</strong> 件)</span>
                ${stamp ? `<span style="margin-left: 0.8rem; color: #94a3b8;">🕒 ${escHtml(stamp)}</span>` : ''}
              </div>
              <div style="display: flex; align-items: center; gap: 0.5rem;">
                <button type="button" class="btn-secondary" data-action="jump-auto-crawled-meeting" data-meeting-id="${escAttr(m.id)}" style="padding: 0.2rem 0.5rem; font-size: 0.75rem;">📋 詳細・編集</button>
                <button type="button" class="btn-secondary" data-action="toggle-meeting-lock" data-meeting-id="${escAttr(m.id)}" data-lock-value="${!isLocked}" style="padding: 0.2rem 0.5rem; font-size: 0.75rem; color: ${isLocked ? '#fbbf24' : '#10b981'};">${isLocked ? '🔓 保護解除' : '🔒 確認済ロック'}</button>
                ${m.officialUrl ? `<a href="${escAttr(sanitizeUrl(m.officialUrl))}" target="_blank" rel="noopener" style="color: #60a5fa; text-decoration: underline;">公式 ↗</a>` : ''}
              </div>
            </div>
          </div>
        `;
      }).join('');
    } catch (e) {
      console.warn('Failed to load new meetings:', e);
    }
  }

  // --- Data Inspector & Crawl Status Dashboard ---
  function updateDataJsonInspector() {
    const jsonInspector = document.getElementById('adminJsonInspector');
    fetch('../docs/data.json?t=' + new Date().getTime())
      .then(res => res.json())
      .then(data => {
        const summary = {
          lastCrawlTime: data.lastCrawlTime || '未実行',
          crawlerConfig: data.crawlerConfig || { llm_mode: false },
          totalCouncils: (data.councils || []).length,
          totalMeetings: (data.meetings || []).length,
          discoveryKeywordsCount: (data.discoveryKeywords?.commonKeywords || []).length,
          autoBackupsLocation: 'admin/backups/',
        };
        if (jsonInspector) jsonInspector.textContent = JSON.stringify(summary, null, 2);
        loadBackupStatus();
        const syncLabels = document.querySelectorAll('.last-sync-time, #lastSyncTimeLabel');
        syncLabels.forEach(el => {
          el.textContent = data.lastCrawlTime || '未実行';
        });
      })
      .catch(() => {
        if (jsonInspector) jsonInspector.textContent = '// docs/data.json の読み込み完了';
      });
  }

  function renderCrawlStatusDashboard() {
    const councils = window.COUNCILS;
    if (!councils || !Array.isArray(councils)) return;

    let successCount = 0;
    let partialCount = 0;
    let failedCount = 0;
    let neverCount = 0;
    const errorList = [];

    councils.forEach(council => {
      const status = council.crawlStatus || { result: 'never' };
      if (status.result === 'success') {
        successCount++;
      } else if (status.result === 'partial') {
        partialCount++;
      } else if (status.result === 'failed') {
        failedCount++;
        errorList.push({ council, status });
      } else {
        neverCount++;
        errorList.push({
          council,
          status: { result: 'never', lastAttempt: '未取得', failureReason: 'クロール未実行' },
        });
      }
    });

    const elSuccess = document.getElementById('statCrawlSuccess');
    if (elSuccess) elSuccess.textContent = successCount;
    const elPartial = document.getElementById('statCrawlPartial');
    if (elPartial) elPartial.textContent = partialCount;
    const elFailed = document.getElementById('statCrawlFailed');
    if (elFailed) elFailed.textContent = failedCount;
    const elNever = document.getElementById('statCrawlNever');
    if (elNever) elNever.textContent = neverCount;

    const container = document.getElementById('crawlErrorListContainer');
    if (container) {
      if (errorList.length === 0) {
        container.innerHTML = '<div style="padding: 1rem; text-align: center; color: var(--text-muted);">失敗・未実行の会議体はありません。</div>';
      } else {
        container.innerHTML = errorList.map(item => {
          const failuresCount = item.status.consecutiveFailures ? ` (連続失敗: ${item.status.consecutiveFailures}回)` : '';
          return `
            <div class="crawl-error-item">
              <div class="crawl-error-title">${escHtml(item.council.name)}</div>
              <div class="crawl-error-meta">🏢 ${escHtml(item.council.ministry)} | 🕒 最終試行: ${escHtml(item.status.lastAttempt || '未取得')}${failuresCount}</div>
              <div class="crawl-error-reason">⚠️ ${escHtml(item.status.failureReason || '原因不明')}</div>
            </div>
          `;
        }).join('');
      }
    }
  }

  function initDiscoveryOptionsListeners() {
    const modeSelect = document.getElementById('discoveryModeSelect');
    const desc = document.getElementById('discoveryModeDescription');
    if (!modeSelect) return;

    const updateUI = () => {
      const isNews = modeSelect.value === 'ministry_news';
      if (desc) {
        if (isNews) {
          desc.innerHTML = '※ 各府省庁トップページや報道発表・新着情報ポータルを走査し、新設された検討会・懇談会・有識者会議等の新規会議体を自動検知します（<code>--from-ministry-news</code> オプション）。';
        } else {
          desc.innerHTML = '※ 全府省庁の「審議会等ページURL」を自動巡回し、未登録の会議体名称およびトップページURLを自動抽出・検出します。';
        }
      }
    };

    modeSelect.addEventListener('change', updateUI);
    updateUI();
  }

  function initCrawlerOptionsListeners() {
    const modeSelect = document.getElementById('crawlModeSelect');
    const advWrapper = document.getElementById('crawlAdvancedOptionsWrapper');
    const desc = document.getElementById('crawlModeDescription');
    if (!modeSelect) return;

    const updateUI = () => {
      const isNews = modeSelect.value === 'ministry_news';
      if (advWrapper) {
        advWrapper.style.opacity = isNews ? '0.35' : '1';
        advWrapper.style.pointerEvents = isNews ? 'none' : 'auto';
        advWrapper.querySelectorAll('select, input').forEach(el => {
          el.disabled = isNews;
        });
      }
      if (desc) {
        if (isNews) {
          desc.innerHTML = '※ 各府省庁トップページやお知らせ・新着情報（厚労省審議会一覧NEWマーカー等）から最近開催された会議を自動検知して取得します（<code>--from-ministry-news</code> オプション）。';
        } else {
          desc.innerHTML = '※ 承認済みの各会議体トップページURLを巡回し、最新の開催回と配付資料（PDF/HTML）を自動取得・更新します。';
        }
      }
    };

    modeSelect.addEventListener('change', updateUI);
    updateUI();
  }

  // --- Keyword Config, Feature Flags & LLM Config ---
  function initCrawlerTab() {
    let currentKeywords = {
      commonKeywords: [],
      commonExcludeKeywords: [],
      ministryAddKeywords: {},
      ministryExcludeKeywords: {},
    };

    const renderKeywordsUI = () => {
      const commonEl = document.getElementById('kwCommonInput');
      const excludeEl = document.getElementById('kwExcludeInput');
      const selMinEl = document.getElementById('kwMinistrySelect');
      const minAddEl = document.getElementById('kwMinAddInput');
      const minExcEl = document.getElementById('kwMinExcInput');
      if (commonEl) commonEl.value = (currentKeywords.commonKeywords || []).join(', ');
      if (excludeEl) excludeEl.value = (currentKeywords.commonExcludeKeywords || []).join(', ');
      const selMin = selMinEl ? selMinEl.value : '';
      if (selMin) {
        if (minAddEl) minAddEl.value = (currentKeywords.ministryAddKeywords && currentKeywords.ministryAddKeywords[selMin] || []).join(', ');
        if (minExcEl) minExcEl.value = (currentKeywords.ministryExcludeKeywords && currentKeywords.ministryExcludeKeywords[selMin] || []).join(', ');
      } else {
        if (minAddEl) minAddEl.value = '';
        if (minExcEl) minExcEl.value = '';
      }
    };

    const loadKeywordConfig = async () => {
      try {
        const res = await fetch('/api/discovery-keywords');
        if (res.ok) {
          currentKeywords = await res.json();
          renderKeywordsUI();
          return;
        }
      } catch (e) {}
      const saved = localStorage.getItem('pmhub_discovery_keywords');
      if (saved) {
        try {
          currentKeywords = JSON.parse(saved);
        } catch (e) {}
      } else {
        currentKeywords = {
          commonKeywords: ['審議会', '検討会', '委員会', '部会', '分科会', '懇談会', 'ワーキンググループ', 'WG', '研究会', 'プロジェクトチーム', 'タスクフォース', '円卓会議', '会議'],
          commonExcludeKeywords: ['過去', '名簿', '委員名簿', '議事録', '議事要旨', '資料一覧', '配付資料', '法令', '設置根拠', '傍聴', '更新履歴', 'PDF', 'Excel'],
          ministryAddKeywords: {},
          ministryExcludeKeywords: {},
        };
      }
      renderKeywordsUI();
    };

    const kwMinistrySelect = document.getElementById('kwMinistrySelect');
    if (kwMinistrySelect) {
      kwMinistrySelect.addEventListener('change', () => {
        const selMin = kwMinistrySelect.value;
        const minAddEl = document.getElementById('kwMinAddInput');
        const minExcEl = document.getElementById('kwMinExcInput');
        if (selMin) {
          if (minAddEl) minAddEl.value = (currentKeywords.ministryAddKeywords && currentKeywords.ministryAddKeywords[selMin] || []).join(', ');
          if (minExcEl) minExcEl.value = (currentKeywords.ministryExcludeKeywords && currentKeywords.ministryExcludeKeywords[selMin] || []).join(', ');
        }
      });
    }

    const btnSaveKeywords = document.getElementById('btnSaveKeywords');
    if (btnSaveKeywords) {
      btnSaveKeywords.addEventListener('click', async () => {
        const commonKws = (document.getElementById('kwCommonInput')?.value || '').split(',').map(s => s.trim()).filter(Boolean);
        const excKws = (document.getElementById('kwExcludeInput')?.value || '').split(',').map(s => s.trim()).filter(Boolean);
        const selMin = document.getElementById('kwMinistrySelect')?.value || '';
        if (selMin) {
          const addKws = (document.getElementById('kwMinAddInput')?.value || '').split(',').map(s => s.trim()).filter(Boolean);
          const minExcKws = (document.getElementById('kwMinExcInput')?.value || '').split(',').map(s => s.trim()).filter(Boolean);
          if (!currentKeywords.ministryAddKeywords) currentKeywords.ministryAddKeywords = {};
          if (!currentKeywords.ministryExcludeKeywords) currentKeywords.ministryExcludeKeywords = {};
          currentKeywords.ministryAddKeywords[selMin] = addKws;
          currentKeywords.ministryExcludeKeywords[selMin] = minExcKws;
        }
        currentKeywords.commonKeywords = commonKws;
        currentKeywords.commonExcludeKeywords = excKws;

        try {
          const res = await fetch('/api/save-discovery-keywords', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(currentKeywords),
          });
          if (res.ok) {
            alert('キーワード設定を保存しました。');
            return;
          }
        } catch (e) {}
        localStorage.setItem('pmhub_discovery_keywords', JSON.stringify(currentKeywords));
        alert('キーワード設定をブラウザに保存しました。');
      });
    }

    // AI Summary Feature Flag
    const aiToggleBtn = document.getElementById('adminAiToggleBtn');
    const aiToggleLabel = document.getElementById('adminAiToggleLabel');
    let aiEnabled = localStorage.getItem('pmhub_enable_ai_summary') === 'true';

    const updateAiUI = () => {
      if (!aiToggleBtn || !aiToggleLabel) return;
      if (aiEnabled) {
        aiToggleLabel.textContent = '状態: ON (有効)';
        aiToggleBtn.style.background = 'rgba(16, 185, 129, 0.2)';
        aiToggleBtn.style.borderColor = '#10b981';
        aiToggleBtn.style.color = '#10b981';
      } else {
        aiToggleLabel.textContent = '状態: OFF (抑止中)';
        aiToggleBtn.style.background = 'var(--bg-secondary)';
        aiToggleBtn.style.borderColor = 'var(--border-color)';
        aiToggleBtn.style.color = 'var(--text-secondary)';
      }
    };
    updateAiUI();

    if (aiToggleBtn) {
      aiToggleBtn.addEventListener('click', () => {
        aiEnabled = !aiEnabled;
        localStorage.setItem('pmhub_enable_ai_summary', aiEnabled);
        updateAiUI();
        alert(`AI要約機能を ${aiEnabled ? 'ON (有効)' : 'OFF (無効)'} に設定しました。`);
      });
    }

    // LLM Config
    const llmToggleBtn = document.getElementById('adminLlmToggleBtn');
    const llmToggleLabel = document.getElementById('adminLlmToggleLabel');
    const discLlmToggleBtn = document.getElementById('adminDiscoveryLlmToggleBtn');
    const discLlmToggleLabel = document.getElementById('adminDiscoveryLlmToggleLabel');
    let llmEnabled = true;
    let discoveryLlmEnabled = true;
    let llmBudget = { daily: 3, weekly: 10, monthly: 30 };

    const updateLlmUI = () => {
      if (llmToggleBtn && llmToggleLabel) {
        if (llmEnabled) {
          llmToggleLabel.textContent = '状態: ON (LLM抽出)';
          llmToggleBtn.style.background = 'rgba(16, 185, 129, 0.2)';
          llmToggleBtn.style.borderColor = '#10b981';
          llmToggleBtn.style.color = '#10b981';
        } else {
          llmToggleLabel.textContent = '状態: OFF (既存ルール抽出)';
          llmToggleBtn.style.background = 'var(--bg-secondary)';
          llmToggleBtn.style.borderColor = 'var(--border-color)';
          llmToggleBtn.style.color = 'var(--text-secondary)';
        }
      }
      if (discLlmToggleBtn && discLlmToggleLabel) {
        if (discoveryLlmEnabled) {
          discLlmToggleLabel.textContent = '状態: ON (1ファイルLLM判定)';
          discLlmToggleBtn.style.background = 'rgba(16, 185, 129, 0.2)';
          discLlmToggleBtn.style.borderColor = '#10b981';
          discLlmToggleBtn.style.color = '#10b981';
        } else {
          discLlmToggleLabel.textContent = '状態: OFF (決定論ルールのみ)';
          discLlmToggleBtn.style.background = 'var(--bg-secondary)';
          discLlmToggleBtn.style.borderColor = 'var(--border-color)';
          discLlmToggleBtn.style.color = 'var(--text-secondary)';
        }
      }
    };

    const loadLlmConfig = async () => {
      try {
        const res = await fetch('/api/get-crawler-config');
        if (res.ok) {
          const config = await res.json();
          llmEnabled = (config.crawl_llm_mode !== undefined ? config.crawl_llm_mode : config.llm_mode) !== false;
          discoveryLlmEnabled = (config.discovery_llm_mode !== undefined ? config.discovery_llm_mode : config.llm_mode) !== false;
          if (config.llm_budget) llmBudget = config.llm_budget;
        }
      } catch (e) {
        console.warn('Could not load crawler config', e);
      }
      updateLlmUI();
    };

    const saveCombinedCrawlerConfig = async (changedLabel) => {
      const res = await fetch('/api/save-crawler-config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          llm_mode: llmEnabled,
          crawl_llm_mode: llmEnabled,
          discovery_llm_mode: discoveryLlmEnabled,
          llm_budget: llmBudget,
        }),
      });
      if (!res.ok) throw new Error('Network error');
      alert(`${changedLabel}設定を保存しました。次回実行時から適用されます。`);
    };

    if (llmToggleBtn) {
      llmToggleBtn.addEventListener('click', async () => {
        llmEnabled = !llmEnabled;
        updateLlmUI();
        try {
          await saveCombinedCrawlerConfig(`開催回クロールLLM抽出モード (${llmEnabled ? 'ON' : 'OFF'}) `);
        } catch (e) {
          alert('設定の保存に失敗しました。ローカルサーバーが起動しているか確認してください。');
          llmEnabled = !llmEnabled;
          updateLlmUI();
        }
      });
    }

    if (discLlmToggleBtn) {
      discLlmToggleBtn.addEventListener('click', async () => {
        discoveryLlmEnabled = !discoveryLlmEnabled;
        updateLlmUI();
        try {
          await saveCombinedCrawlerConfig(`ディスカバリー1ファイルLLM判定モード (${discoveryLlmEnabled ? 'ON' : 'OFF'}) `);
        } catch (e) {
          alert('設定の保存に失敗しました。ローカルサーバーが起動しているか確認してください。');
          discoveryLlmEnabled = !discoveryLlmEnabled;
          updateLlmUI();
        }
      });
    }

    // Crawl Error List Accordion
    const toggleErrorBtn = document.getElementById('toggleCrawlErrorList');
    const toggleErrorIcon = document.getElementById('toggleCrawlErrorIcon');
    const errorContainer = document.getElementById('crawlErrorListContainer');
    if (toggleErrorBtn && errorContainer && toggleErrorIcon) {
      toggleErrorBtn.addEventListener('click', () => {
        const accordion = typeof toggleErrorBtn.closest === 'function'
          ? toggleErrorBtn.closest('.crawl-error-accordion')
          : toggleErrorBtn.parentElement;
        const currentlyExpanded = accordion
          ? accordion.classList.contains('expanded')
          : errorContainer.style.display === 'block';
        const willExpand = !currentlyExpanded;
        if (accordion && accordion.classList) {
          accordion.classList.toggle('expanded', willExpand);
        }
        errorContainer.style.display = willExpand ? 'block' : 'none';
        toggleErrorBtn.setAttribute('aria-expanded', willExpand ? 'true' : 'false');
        toggleErrorIcon.innerHTML = willExpand
          ? '<polyline points="18 15 12 9 6 15"/>'
          : '<polyline points="6 9 12 15 18 9"/>';
      });
    }

    loadKeywordConfig();
    loadLlmConfig();
    updateDataJsonInspector();
    loadBackupStatus();
    renderCrawlStatusDashboard();
    initDiscoveryOptionsListeners();
    initCrawlerOptionsListeners();
    loadAndRenderNewMeetings();
  }

  Object.assign(App, {
    loadBackupStatus,
    rollbackDataJson,
    loadPmmStatus,
    syncPmmStatus,
    startPmmDownload,
    startDiscovery,
    stopMeetingCrawl,
    startMeetingCrawl,
    jumpToAutoCrawledMeetings,
    loadAndRenderNewMeetings,
    updateDataJsonInspector,
    renderCrawlStatusDashboard,
    initCrawlerTab,
  });

  window.loadBackupStatus = loadBackupStatus;
  window.rollbackDataJson = rollbackDataJson;
  window.loadPmmStatus = loadPmmStatus;
  window.syncPmmStatus = syncPmmStatus;
  window.startPmmDownload = startPmmDownload;
  window.startDiscovery = startDiscovery;
  window.stopMeetingCrawl = stopMeetingCrawl;
  window.startMeetingCrawl = startMeetingCrawl;
  window.jumpToAutoCrawledMeetings = jumpToAutoCrawledMeetings;
  window.loadAndRenderNewMeetings = loadAndRenderNewMeetings;
})(window.AdminApp = window.AdminApp || {});
