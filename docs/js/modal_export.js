/* ==========================================================================
   政策会議ウォッチ (PM-HUB) - Modal, Export, Share & Toast Module
   ========================================================================== */

(function (global) {
  'use strict';

  function createModalAndExport(ctx) {
    const { state, el, getData, helpers, syncUrlWithState } = ctx;
    const { escapeHtml, sanitizeUrl, sanitizeCsvField, formatDate } = helpers.utils;
    let lastActiveElement = null;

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

    function handleModalKeyDown(e) {
      if (e.key === 'Escape') {
        closeModal();
      }
    }

    function openModal(meeting) {
      const { MINISTRIES } = getData();
      lastActiveElement = document.activeElement;
      state.activeModalMeeting = meeting;
      const meetingMinistry = helpers.getMeetingMinistry(meeting);
      const meetingCategory = helpers.getMeetingCategory(meeting);
      const minInfo = MINISTRIES[meetingMinistry] || { name: meetingMinistry };

      el.modalBadges.innerHTML = `
        <span class="badge-ministry ${meetingMinistry}">${minInfo.name}</span>
        <span class="badge-category">${helpers.getCategoryLabel(meetingCategory)}</span>
      `;

      el.modalTitle.textContent = meeting.name || '';
      el.modalMinistry.textContent = `所管省庁: ${minInfo.name} (${helpers.getCouncilName(meeting)})`;
      el.modalDate.textContent = `📅 開催年月日: ${formatDate(meeting.date)}`;

      const summaryBox = document.querySelector('.summary-box');
      if (summaryBox) {
        if (state.enableAiSummary) {
          summaryBox.style.display = 'block';
          el.modalSummary.textContent = meeting.summary || '詳細要約準備中';
        } else {
          summaryBox.style.display = 'none';
        }
      }

      if (meeting.agenda && meeting.agenda.length > 0) {
        el.modalAgenda.innerHTML = meeting.agenda.map(item => `<li>${escapeHtml(item)}</li>`).join('');
      } else {
        el.modalAgenda.innerHTML = '<li>議題情報は登録されていません。</li>';
      }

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
          const sizeInfo = (doc.size && doc.size !== 'PDF' && doc.size !== '-' && doc.size !== 'HTML')
            ? `<span class="text-sm" style="display:block; margin-top:0.2rem;">ファイルサイズ: ${escapeHtml(doc.size)}</span>`
            : '';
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
      const { MINISTRIES } = getData();
      const m = state.activeModalMeeting;
      const mMinistry = helpers.getMeetingMinistry(m);
      const minName = MINISTRIES[mMinistry]?.name || mMinistry;
      const citation = `${minName}「${m.name || ''}」（${formatDate(m.date)}開催）政策会議ウォッチ 参照: ${m.officialUrl}`;

      if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        navigator.clipboard.writeText(citation);
      }
      showToast('引用形式のテキストをクリップボードにコピーしました 📋');
    }

    function exportFilteredData() {
      const { MINISTRIES } = getData();
      const list = helpers.filterMeetings();

      // 1. Export JSON
      const jsonStr = 'data:text/json;charset=utf-8,' + encodeURIComponent(JSON.stringify(list, null, 2));
      const jsonAnchor = document.createElement('a');
      jsonAnchor.setAttribute('href', jsonStr);
      jsonAnchor.setAttribute('download', `pmhub-meetings-${new Date().toISOString().slice(0, 10)}.json`);
      document.body.appendChild(jsonAnchor);
      jsonAnchor.click();
      jsonAnchor.remove();

      // 2. Export CSV (with UTF-8 BOM for Excel compatibility)
      const csvHeader = ['開催日', '所管省庁', '会議体名', '会議名', '資料件数', '一次ソースURL', '要約'];
      const csvRows = list.map(m => {
        const mMin = helpers.getMeetingMinistry(m);
        return [
          `"${sanitizeCsvField(m.date)}"`,
          `"${sanitizeCsvField(MINISTRIES[mMin]?.name || mMin)}"`,
          `"${sanitizeCsvField(helpers.getCouncilName(m).replace(/"/g, '""'))}"`,
          `"${sanitizeCsvField((m.name || '').replace(/"/g, '""'))}"`,
          `"${sanitizeCsvField(m.materials ? String(m.materials.length) : '0')}"`,
          `"${sanitizeCsvField(m.officialUrl)}"`,
          `"${sanitizeCsvField((m.summary || '').replace(/"/g, '""'))}"`
        ].join(',');
      });

      const csvContent = '\uFEFF' + [csvHeader.join(','), ...csvRows].join('\n');
      const csvBlob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
      const csvUrl = URL.createObjectURL(csvBlob);
      const csvAnchor = document.createElement('a');
      csvAnchor.setAttribute('href', csvUrl);
      csvAnchor.setAttribute('download', `pmhub-meetings-${new Date().toISOString().slice(0, 10)}.csv`);
      document.body.appendChild(csvAnchor);
      csvAnchor.click();
      csvAnchor.remove();

      showToast(`検索結果 ${list.length} 件を JSON 及び CSV (Excel対応) で出力しました 📊`);
    }

    return {
      copyTextToClipboard,
      showToast,
      openModal,
      closeModal,
      copyCitationText,
      exportFilteredData
    };
  }

  if (global) {
    global.PMHubModal = { createModalAndExport };
  }
})(typeof window !== 'undefined' ? window : globalThis);
