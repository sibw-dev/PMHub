/* ==========================================================================
   政策会議ウォッチ (PM-HUB) - Analytics Charts (Chart.js) Module
   ========================================================================== */

(function (global) {
  'use strict';

  function createAnalytics(ctx) {
    const { state, getData, getMeetingMinistry, syncUrlWithState } = ctx;
    let ministryChartInstance = null;
    let timelineChartInstance = null;

    function getAvailableFiscalYears() {
      const { MEETINGS } = getData();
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
        state.analyticsFiscalYear = fys[0];
      }

      selectEl.innerHTML = fys.map(fy => `
        <option value="${fy}" ${fy === state.analyticsFiscalYear ? 'selected' : ''}>
          ${fy}年度 (${fy}年4月〜${fy + 1}年3月)
        </option>
      `).join('');
    }

    function renderMinistryChart() {
      const canvas = document.getElementById('ministryChart');
      if (!canvas || typeof Chart === 'undefined') return;
      const chartCtx = canvas.getContext('2d');
      const { COUNCILS, MEETINGS, MINISTRIES } = getData();

      const metric = state.analyticsMetric || 'MEETINGS';
      const minKeys = Object.keys(MINISTRIES);

      const counts = {};
      minKeys.forEach(k => { counts[k] = 0; });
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
        try { ministryChartInstance.destroy(); } catch (e) {}
      }

      const palette = ['#3b82f6', '#06b6d4', '#10b981', '#f59e0b', '#f43f5e', '#a855f7', '#ec4899', '#84cc16', '#6366f1', '#14b8a6'];

      ministryChartInstance = new Chart(chartCtx, {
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
                label: function (context) {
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

    function renderTimelineChart() {
      const canvas = document.getElementById('timelineChart');
      if (!canvas || typeof Chart === 'undefined') return;
      const chartCtx = canvas.getContext('2d');
      const { MEETINGS } = getData();

      const targetFY = state.analyticsFiscalYear || new Date().getFullYear();

      const monthLabels = ['4月', '5月', '6月', '7月', '8月', '9月', '10月', '11月', '12月', '1月', '2月', '3月'];
      const monthlyMeetingCounts = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
      const monthlyMaterialCounts = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];

      MEETINGS.forEach(m => {
        if (m.date && m.date.length >= 7) {
          const parts = m.date.replace(/-/g, '/').split('/');
          const y = parseInt(parts[0], 10);
          const mon = parseInt(parts[1], 10);
          if (!isNaN(y) && !isNaN(mon)) {
            const fy = mon >= 4 ? y : y - 1;
            if (fy === targetFY) {
              const idx = (mon - 4 + 12) % 12;
              monthlyMeetingCounts[idx]++;
              monthlyMaterialCounts[idx] += (m.materials ? m.materials.length : 0);
            }
          }
        }
      });

      if (timelineChartInstance) {
        try { timelineChartInstance.destroy(); } catch (e) {}
      }

      const isDark = state.theme === 'dark';
      const gridColor = isDark ? 'rgba(255,255,255,0.06)' : 'rgba(15,23,42,0.08)';
      const tickColor = isDark ? '#94a3b8' : '#475569';

      timelineChartInstance = new Chart(chartCtx, {
        type: 'line',
        data: {
          labels: monthLabels,
          datasets: [
            {
              label: '公開配布資料数 (点)',
              data: monthlyMaterialCounts,
              borderColor: '#06b6d4',
              backgroundColor: 'rgba(6, 182, 212, 0.12)',
              fill: true,
              tension: 0.35,
              pointBackgroundColor: '#06b6d4',
              pointRadius: 4
            },
            {
              label: '会議開催数 (回)',
              data: monthlyMeetingCounts,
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
                title: function (items) {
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

    function renderCharts() {
      if (typeof Chart === 'undefined') return;
      renderMinistryChart();
      initTimelineFiscalYearSelect();
      renderTimelineChart();
      state.chartsInitialized = true;
    }

    function setMinistryChartMetric(metric) {
      state.analyticsMetric = metric;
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
    }

    function setAnalyticsFiscalYear(fy) {
      state.analyticsFiscalYear = parseInt(fy, 10);
      renderTimelineChart();
      syncUrlWithState();
    }

    return {
      renderCharts,
      setMinistryChartMetric,
      setAnalyticsFiscalYear,
      renderMinistryChart,
      renderTimelineChart,
      getAvailableFiscalYears,
      initTimelineFiscalYearSelect
    };
  }

  if (global) {
    global.PMHubAnalytics = { createAnalytics };
  }
})(typeof window !== 'undefined' ? window : globalThis);
