#!/usr/bin/env node
/**
 * 政策会議ウォッチ (PM-HUB) - UI Structure, No-Leakage & JavaScript Runtime Crash Validator
 * 
 * 1. 公開ポータル (docs/index.html) および 管理ダッシュボード (admin/admin_dashboard.html) の
 *    必須DOMコンテナ構造および管理画面リンク非露出（No Leakage）を検証します。
 * 2. 公開ポータル (docs/app.js) および 管理ダッシュボードの JavaScript が、
 *    実際のデータをロードして初期化・描画を行う際に TDZ、ReferenceError、TypeError 等の
 *    例外で停止（クラッシュ）しないかを自動検証します。
 */

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const PROJECT_ROOT = path.resolve(__dirname, '..');
const DATA_JSON_PATH = path.join(PROJECT_ROOT, 'docs', 'data.json');
const REJECTED_JSON_PATH = path.join(PROJECT_ROOT, 'admin', 'rejected_councils.json');
const INDEX_HTML_PATH = path.join(PROJECT_ROOT, 'docs', 'index.html');
const STYLES_CSS_PATH = path.join(PROJECT_ROOT, 'docs', 'styles.css');
const APP_JS_PATH = path.join(PROJECT_ROOT, 'docs', 'app.js');
const ADMIN_HTML_PATH = path.join(PROJECT_ROOT, 'admin', 'admin_dashboard.html');
const ADMIN_CSS_PATH = path.join(PROJECT_ROOT, 'admin', 'admin_dashboard.css');

function logPass(msg) {
  console.log(`  [PASS] ${msg}`);
}
function logFail(msg) {
  console.error(`  [FAIL] ${msg}`);
}

function testUiDomStructureAndNoLeakage() {
  console.log("--------------------------------------------------");
  console.log(" [UI構造検証 1/3] 公開ポータル＆管理コンソール DOM構造・ローカル専用化検証");
  console.log("--------------------------------------------------");

  const htmlText = fs.readFileSync(INDEX_HTML_PATH, 'utf8');
  const adminText = fs.readFileSync(ADMIN_HTML_PATH, 'utf8');

  const requiredPortalElements = ['id="timelineFeed"', 'id="councilsAccordionList"', 'id="dateRangeSelect"'];
  for (const elem of requiredPortalElements) {
    if (!htmlText.includes(elem)) {
      logFail(`公開ポータル表示用HTML要素 (${elem}) が不足しています`);
      return false;
    }
  }
  logPass("公開ポータルの主要コンテナ (timelineFeed, councilsAccordionList, dateRangeSelect) を検証完了");

  if (htmlText.includes('admin_dashboard.html') || htmlText.includes('管理コンソール')) {
    logFail("公開ポータル (docs/index.html) に管理コンソール (admin_dashboard.html) へのリンクが露出しています");
    return false;
  }
  logPass("公開ポータルからの管理画面リンク露出ゼロ (ローカル専用化) を検証完了");

  const adminTabIds = ['tab-crawler', 'tab-meetings', 'tab-councils', 'tab-rejected', 'tab-ministries'];
  for (const tid of adminTabIds) {
    if (!adminText.includes(`id="${tid}"`)) {
      logFail(`管理ダッシュボードのタブコンテナ (${tid}) が不足しています`);
      return false;
    }
  }

  const adminContainers = ['id="councilList"', 'id="meetingsList"', 'id="rejectedList"', 'id="ministryListContainer"'];
  for (const cid of adminContainers) {
    if (!adminText.includes(cid)) {
      logFail(`管理ダッシュボードの描画先コンテナ (${cid}) が不足しています`);
      return false;
    }
  }

  if (!adminText.includes('id="pmmStatusSummary"') || !adminText.includes('id="btnStartPmmDownload"')) {
    logFail("管理ダッシュボードの PMM 要素 (pmmStatusSummary / btnStartPmmDownload) が不足しています");
    return false;
  }
  logPass("管理ダッシュボードの全5タブ、描画先コンテナおよび PMM 要素を検証完了");

  // Design Quality Gate: BAN-09 インライン <style> 禁止 & 外部 CSS 分離
  if (/<style\b/i.test(htmlText)) {
    logFail("BAN-09違反: docs/index.html にインライン <style> タグが存在します");
    return false;
  }
  if (/<style\b/i.test(adminText)) {
    logFail("BAN-09違反: admin/admin_dashboard.html にインライン <style> タグが存在します");
    return false;
  }
  if (!adminText.includes('admin_dashboard.css') || !fs.existsSync(ADMIN_CSS_PATH)) {
    logFail("admin/admin_dashboard.html の外部 CSS (admin/admin_dashboard.css) 分離が確認できません");
    return false;
  }
  if (/\sstyle\s*=/i.test(htmlText)) {
    logFail("RF-7違反: docs/index.html にインライン style 属性が残存しています");
    return false;
  }
  if (/\sstyle\s*=/i.test(adminText)) {
    logFail("RF-7違反: admin/admin_dashboard.html にインライン style 属性が残存しています");
    return false;
  }
  logPass("Design Quality Gate (BAN-09 / RF-7): 公開・管理HTMLにインライン <style>・style 属性ともに 0件・外部 CSS 分離を検証完了");

  // Design Quality Gate: Design.md §1.1 Light/Dark テーマトークン & §1.2 tabular-nums & §1.4-3 .expanded
  const stylesCss = fs.readFileSync(STYLES_CSS_PATH, 'utf8');
  const adminCss = fs.readFileSync(ADMIN_CSS_PATH, 'utf8');

  const rootMatch = stylesCss.match(/:root\s*,\s*\[data-theme="light"\]\s*\{([\s\S]*?)\}/);
  const darkMatch = stylesCss.match(/\[data-theme="dark"\]\s*\{([\s\S]*?)\}/);
  if (!rootMatch || !darkMatch) {
    logFail("docs/styles.css に :root, [data-theme=\"light\"] および [data-theme=\"dark\"] ブロックが定義されていません");
    return false;
  }
  const lightTokens = ['--bg-primary: #f8fafc', '--text-primary: #0f172a', '--accent-primary: #2563eb', '--color-success:', '--color-warning:', '--color-danger:', '--color-info:'];
  for (const tok of lightTokens) {
    if (!rootMatch[1].includes(tok)) {
      logFail(`docs/styles.css の Light 標準トークンが不足しています: ${tok}`);
      return false;
    }
  }
  const darkTokens = ['--bg-primary: #0f172a', '--text-primary: #f8fafc', '--accent-primary: #3b82f6'];
  for (const tok of darkTokens) {
    if (!darkMatch[1].includes(tok)) {
      logFail(`docs/styles.css の Dark 標準トークンが不足しています: ${tok}`);
      return false;
    }
  }
  if (!stylesCss.includes('font-variant-numeric: tabular-nums') || !adminCss.includes('font-variant-numeric: tabular-nums')) {
    logFail("CSS に数値桁揃え用 font-variant-numeric: tabular-nums が定義されていません");
    return false;
  }
  if (!stylesCss.includes('.materials-accordion.expanded') || !stylesCss.includes('.council-accordion-card.expanded') || !adminCss.includes('.crawl-error-accordion.expanded')) {
    logFail("アコーディオンの親要素 .expanded 連動セレクタが CSS に定義されていません");
    return false;
  }
  logPass("Design Quality Gate (Design.md §1.1/§1.2/§1.4-3): Lightデフォルト/Darkトークン・tabular-nums・.expanded連動を検証完了");

  // Security Quality Gate (Drop 148 / Drop 168): 厳格CSP(script-src/connect-src 'self'のみ・style-src/font-srcはGoogle Fonts許可)・Chart.js自社同梱SHA-384 & MITライセンス検証・欧文/等幅システムフォント・Noto Sans JP CDNのみ許可・インラインJS/イベント排除・ZAP rules.tsv
  const cspMatch = htmlText.match(/<meta\s+http-equiv=["']Content-Security-Policy["'][^>]*\bcontent=(?:"([^"]+)"|'([^']+)')/i);
  if (!cspMatch) {
    logFail("Security Gate違反: docs/index.html に Content-Security-Policy <meta> タグが設定されていません");
    return false;
  }
  const cspContent = cspMatch[1] || cspMatch[2] || '';
  const scriptSrcMatch = cspContent.match(/(?:^|;\s*)script-src\s+([^;]+)/i);
  const styleSrcMatch = cspContent.match(/(?:^|;\s*)style-src\s+([^;]+)/i);
  const fontSrcMatch = cspContent.match(/(?:^|;\s*)font-src\s+([^;]+)/i);
  const connectSrcMatch = cspContent.match(/(?:^|;\s*)connect-src\s+([^;]+)/i);
  if (!cspContent.includes("default-src 'self'") || !scriptSrcMatch || !styleSrcMatch || !fontSrcMatch || !connectSrcMatch || !cspContent.includes("object-src 'none'")) {
    logFail(`Security Gate違反: CSP ポリシーの必須ディレクティブが不足しています: ${cspContent}`);
    return false;
  }
  if (!scriptSrcMatch[1].includes("'self'") || /'unsafe-inline'|'unsafe-eval'|cdn\.jsdelivr\.net/i.test(scriptSrcMatch[1])) {
    logFail(`Security Gate違反: CSP script-src に不正または不十分な指定があります: ${scriptSrcMatch[1]}`);
    return false;
  }
  if (/cdn\.jsdelivr\.net/i.test(connectSrcMatch[1]) || !styleSrcMatch[1].includes("https://fonts.googleapis.com") || !fontSrcMatch[1].includes("https://fonts.gstatic.com")) {
    logFail(`Security Gate違反: CSP のフォント/接続指定が方針と一致しません: ${cspContent}`);
    return false;
  }

  const extScriptMatches = [...htmlText.matchAll(/<script\b[^>]*\bsrc=["'](https?:\/\/[^"']+)["'][^>]*>/gi)];
  if (extScriptMatches.length > 0) {
    logFail(`Security Gate違反: docs/index.html に外部 <script> 参照が残存しています: ${extScriptMatches.map(m => m[1]).join(', ')}`);
    return false;
  }
  if (htmlText.includes('cdn.jsdelivr.net') || adminText.includes('cdn.jsdelivr.net')) {
    logFail("Security Gate違反: HTML に cdn.jsdelivr.net 参照が残存しています");
    return false;
  }
  for (const [label, text] of [['docs/index.html', htmlText], ['admin/admin_dashboard.html', adminText]]) {
    const gfLinks = [...text.matchAll(/https:\/\/fonts\.googleapis\.com\/css2\?[^"']+/gi)].map(m => m[0]);
    if (gfLinks.length !== 1 || !gfLinks[0].includes('Noto+Sans+JP') || /Inter|JetBrains\+Mono/i.test(gfLinks[0])) {
      logFail(`Security Gate違反: ${label} の Google Fonts 参照が Noto Sans JP のみの方針と一致しません: ${gfLinks.join(', ')}`);
      return false;
    }
  }
  if (!htmlText.includes('src="/vendor/chartjs/chart.umd.min.js"')) {
    logFail('Security Gate違反: docs/index.html に自社同梱 Chart.js (src="/vendor/chartjs/chart.umd.min.js") の参照がありません');
    return false;
  }
  const chartJsPath = path.join(PROJECT_ROOT, 'docs', 'vendor', 'chartjs', 'chart.umd.min.js');
  const chartLicensePath = path.join(PROJECT_ROOT, 'docs', 'vendor', 'chartjs', 'LICENSE.txt');
  const thirdPartyLicensesPath = path.join(PROJECT_ROOT, 'docs', 'vendor', 'THIRD_PARTY_LICENSES.txt');
  if (!fs.existsSync(chartJsPath)) {
    logFail("Security Gate違反: docs/vendor/chartjs/chart.umd.min.js が存在しません");
    return false;
  }
  const expectedChartSha384 = 'T/4KgSWuZEPozpPz7rnnp/5lDSnpY1VPJCojf1S81uTHS1E38qgLfMgVsAeRCWc4';
  const actualChartSha384 = crypto.createHash('sha384').update(fs.readFileSync(chartJsPath)).digest('base64');
  if (actualChartSha384 !== expectedChartSha384) {
    logFail(`Security Gate違反: Chart.js の SHA-384 が一致しません (expected=${expectedChartSha384}, actual=${actualChartSha384})`);
    return false;
  }
  if (!fs.existsSync(chartLicensePath) || !fs.existsSync(thirdPartyLicensesPath)) {
    logFail("Security Gate違反: Chart.js の LICENSE.txt または docs/vendor/THIRD_PARTY_LICENSES.txt が存在しません");
    return false;
  }
  if (!fs.readFileSync(chartLicensePath, 'utf8').includes('MIT License') || !fs.readFileSync(thirdPartyLicensesPath, 'utf8').includes('MIT License')) {
    logFail("Security Gate違反: 同梱ライセンスファイルに 'MIT License' の記載がありません");
    return false;
  }

  const forbiddenWebFonts = ["'Inter'", "'JetBrains Mono'"];
  for (const fontName of forbiddenWebFonts) {
    if (stylesCss.includes(fontName) || adminCss.includes(fontName)) {
      logFail(`Security Gate違反: CSS に旧欧文/等幅Webフォント指定 (${fontName}) が残存しています`);
      return false;
    }
  }
  if (!stylesCss.includes("'Noto Sans JP'")) {
    logFail("Security Gate違反: docs/styles.css に 'Noto Sans JP' が含まれていません");
    return false;
  }

  const inlineScriptMatches = [...htmlText.matchAll(/<script(?![^>]*\bsrc=)[^>]*>/gi)];
  if (inlineScriptMatches.length > 0) {
    logFail(`Security Gate違反: docs/index.html にインライン <script> が ${inlineScriptMatches.length} 件残存しています`);
    return false;
  }

  const appJsText = fs.readFileSync(APP_JS_PATH, 'utf8');
  const docsJsDir = path.join(PROJECT_ROOT, 'docs', 'js');
  const docsJsFiles = fs.existsSync(docsJsDir)
    ? fs.readdirSync(docsJsDir).filter(f => f.endsWith('.js')).map(f => path.join(docsJsDir, f))
    : [];
  const inlineEventRegex = /\bon(?:click|change|keydown|keyup|keypress|input|submit|load|error)\s*=/i;
  if (inlineEventRegex.test(htmlText) || inlineEventRegex.test(appJsText)) {
    logFail("Security Gate違反: docs/index.html または docs/app.js にインラインイベントハンドラ属性が残存しています");
    return false;
  }
  for (const jf of docsJsFiles) {
    if (inlineEventRegex.test(fs.readFileSync(jf, 'utf8'))) {
      logFail(`Security Gate違反: ${path.relative(PROJECT_ROOT, jf)} にインラインイベントハンドラ属性が残存しています`);
      return false;
    }
  }

  const zapRulesPath = path.join(PROJECT_ROOT, '.zap', 'rules.tsv');
  if (!fs.existsSync(zapRulesPath)) {
    logFail("Security Gate違反: .zap/rules.tsv が存在しません");
    return false;
  }
  const zapIgnored = new Set();
  const zapLines = fs.readFileSync(zapRulesPath, 'utf8').split(/\r?\n/);
  for (let i = 0; i < zapLines.length; i++) {
    const raw = zapLines[i];
    const trimmed = raw.trim();
    if (!trimmed || trimmed.startsWith('#')) continue;
    const cols = raw.split('\t');
    if (cols.length < 2 || !/^\d+$/.test(cols[0].trim()) || !['IGNORE', 'WARN', 'FAIL', 'OUTOFSCOPE'].includes(cols[1].trim().toUpperCase())) {
      logFail(`Security Gate違反: .zap/rules.tsv L${i + 1} の TAB 区切り形式が不正です`);
      return false;
    }
    if (cols[1].trim().toUpperCase() === 'IGNORE') {
      zapIgnored.add(cols[0].trim());
    }
  }
  if (!zapIgnored.has('10036') || !zapIgnored.has('10017')) {
    logFail("Security Gate違反: .zap/rules.tsv の IGNORE に 10036 または 10017 が含まれていません");
    return false;
  }
  logPass("Security Quality Gate (Drop 148 / Drop 168): CSP(script/connect 'self'・style/font Google Fonts)・cdn.jsdelivr 0件・欧文/等幅システムフォント・Noto Sans JP CDNのみ・Chart.js自社同梱(SHA-384 & MIT)・インラインJS/イベント0件・rules.tsv検証完了");

  // OGP / Twitter Card / 静的OGP画像 / フッターポートフォリオ導線 / Cloudflare Pages _headers 検証 (Drop 156 / Drop 159)
  const requiredOgpPatterns = [
    /<link\s+rel=["']canonical["']\s+href=["']https:\/\/pmhub\.sibw\.dev\/["']/i,
    /<meta\s+property=["']og:type["']\s+content=["']website["']/i,
    /<meta\s+property=["']og:title["']\s+content=["'][^"']+["']/i,
    /<meta\s+property=["']og:description["']/i,
    /<meta\s+property=["']og:url["']\s+content=["']https:\/\/pmhub\.sibw\.dev\/["']/i,
    /<meta\s+property=["']og:image["']\s+content=["']https:\/\/pmhub\.sibw\.dev\/ogp\.png["']/i,
    /<meta\s+name=["']twitter:card["']\s+content=["']summary_large_image["']/i,
    /<meta\s+name=["']twitter:image["']\s+content=["']https:\/\/pmhub\.sibw\.dev\/ogp\.png["']/i
  ];
  for (const pat of requiredOgpPatterns) {
    if (!pat.test(htmlText)) {
      logFail(`OGP/Twitter Card 検証失敗: 必須メタタグ (${pat}) が docs/index.html に存在しません`);
      return false;
    }
  }

  // ルートパス (/) 基準のアセット参照および _headers 検証 (Drop 159)
  const requiredRootAssets = ['href="/favicon.svg"', 'href="/styles.css', 'src="/app.js'];
  for (const assetRef of requiredRootAssets) {
    if (!htmlText.includes(assetRef)) {
      logFail(`ルートパス検証失敗: docs/index.html にルート基準参照 (${assetRef}) が見つかりません`);
      return false;
    }
  }
  const headersPath = path.join(PROJECT_ROOT, 'docs', '_headers');
  if (!fs.existsSync(headersPath)) {
    logFail("Cloudflare Pages 用 docs/_headers が存在しません");
    return false;
  }
  const headersText = fs.readFileSync(headersPath, 'utf8');
  if (!headersText.includes('https://:project.pages.dev/*') || !headersText.includes('X-Robots-Tag: noindex')) {
    logFail("docs/_headers に :project.pages.dev インデックス防止設定 (X-Robots-Tag: noindex) が含まれていません");
    return false;
  }

  const ogpPngPath = path.join(PROJECT_ROOT, 'docs', 'ogp.png');
  if (!fs.existsSync(ogpPngPath)) {
    logFail("静的OGP画像 (docs/ogp.png) が存在しません");
    return false;
  }
  const ogpBuf = fs.readFileSync(ogpPngPath);
  const pngSig = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
  if (ogpBuf.length < 24 || !ogpBuf.subarray(0, 8).equals(pngSig)) {
    logFail("docs/ogp.png が有効な PNG フォーマットではありません");
    return false;
  }
  const ogpWidth = ogpBuf.readUInt32BE(16);
  const ogpHeight = ogpBuf.readUInt32BE(20);
  if (ogpWidth !== 1200 || ogpHeight !== 630) {
    logFail(`docs/ogp.png の画像サイズが 1200x630 ではありません (${ogpWidth}x${ogpHeight})`);
    return false;
  }

  const requiredFooterLinks = [
    'https://sibw.dev',
    'https://github.com/m03k0103',
    'https://giin.sibw.dev/',
    'https://blocs.sibw.dev/',
    'https://fundmesh.sibw.dev/'
  ];
  for (const href of requiredFooterLinks) {
    if (!htmlText.includes(`href="${href}"`) || !htmlText.includes('rel="noopener noreferrer"')) {
      logFail(`フッター導線検証失敗: 必須リンク (${href}) が見つかりません`);
      return false;
    }
  }
  if (!htmlText.includes('id="copyShareUrlBtn"') || !htmlText.includes('id="copyModalShareUrlBtn"')) {
    logFail("URL共有コピーボタン (copyShareUrlBtn / copyModalShareUrlBtn) が不足しています");
    return false;
  }
  logPass(`OGP / Twitter Card (summary_large_image, ogp.png ${ogpWidth}x${ogpHeight})・URLコピーUI・フッター導線検証完了`);

  // License Consistency Gate (Drop 169 / Track [Compliance] C-01)
  const licensePath = path.join(PROJECT_ROOT, 'LICENSE');
  if (!fs.existsSync(licensePath)) {
    logFail("ライセンス検証失敗: ルート LICENSE ファイルが存在しません");
    return false;
  }
  const licenseText = fs.readFileSync(licensePath, 'utf8');
  if (!licenseText.includes('MIT License') || !licenseText.includes('Copyright (c) 2026 Kozzy (sibw.dev)')) {
    logFail("ライセンス検証失敗: LICENSE に 'MIT License' または 'Copyright (c) 2026 Kozzy (sibw.dev)' が含まれていません");
    return false;
  }
  const pkgPath = path.join(PROJECT_ROOT, 'package.json');
  const pkgJson = JSON.parse(fs.readFileSync(pkgPath, 'utf8'));
  if (pkgJson.license !== 'MIT') {
    logFail(`ライセンス検証失敗: package.json の license が 'MIT' ではありません (${pkgJson.license})`);
    return false;
  }
  const readmePath = path.join(PROJECT_ROOT, 'README.md');
  const readmeText = fs.readFileSync(readmePath, 'utf8');
  if (!readmeText.includes('MIT License') || !readmeText.includes('CC BY 4.0')) {
    logFail("ライセンス検証失敗: README.md に 'MIT License' または 'CC BY 4.0' の表記がありません");
    return false;
  }
  if (!htmlText.includes('MIT License') || !htmlText.includes('CC BY 4.0')) {
    logFail("ライセンス検証失敗: docs/index.html に 'MIT License' または 'CC BY 4.0' の表記がありません");
    return false;
  }
  logPass("License Consistency Gate (Drop 169 / C-01): LICENSE (MIT / Kozzy (sibw.dev))・package.json・README.md・docs/index.html (CC BY 4.0) 整合性検証完了");

  return true;
}

function createMockDOM(sampleData, sampleRejected) {
  const elements = {};

  const matchesSingleSelector = (node, sel) => {
    if (!node || !sel) return false;
    const s = sel.trim();
    if (s.startsWith('#')) return node.id === s.slice(1);
    if (s.startsWith('.')) return node.classList && node.classList.contains(s.slice(1));
    return node.tagName && node.tagName.toLowerCase() === s.toLowerCase();
  };

  const matchesSelector = (node, sel) => {
    if (!sel) return false;
    return String(sel).split(',').some(part => matchesSingleSelector(node, part));
  };

  const createMockElement = (id = '', tagName = 'div') => {
    const elListeners = {};
    const el = {
      id,
      tagName: tagName.toUpperCase(),
      value: '',
      innerHTML: '',
      textContent: '',
      hidden: false,
      disabled: false,
      parentElement: null,
      style: {},
      children: [],
      classList: {
        _classes: new Set(),
        add(...cls) { cls.forEach(c => this._classes.add(c)); },
        remove(...cls) { cls.forEach(c => this._classes.delete(c)); },
        contains(c) { return this._classes.has(c); },
        toggle(c, force) {
          if (typeof force === 'boolean') {
            if (force) this.add(c);
            else this.remove(c);
            return force;
          }
          if (this.contains(c)) {
            this.remove(c);
            return false;
          }
          this.add(c);
          return true;
        }
      },
      attributes: {},
      setAttribute(k, v) { this.attributes[k] = v; },
      getAttribute(k) { return this.attributes[k] || (k === 'data-tab' ? id : ''); },
      removeAttribute(k) { delete this.attributes[k]; },
      addEventListener(evt, cb) {
        if (!elListeners[evt]) elListeners[evt] = [];
        elListeners[evt].push(cb);
      },
      removeEventListener(evt, cb) {
        if (!elListeners[evt]) return;
        elListeners[evt] = elListeners[evt].filter(fn => fn !== cb);
      },
      appendChild(child) {
        if (child) child.parentElement = this;
        this.children.push(child);
        return child;
      },
      insertBefore(node) {
        if (node) node.parentElement = this;
        this.children.unshift(node);
        return node;
      },
      removeChild(child) {
        const idx = this.children.indexOf(child);
        if (idx >= 0) {
          if (this.children[idx]) this.children[idx].parentElement = null;
          this.children.splice(idx, 1);
        }
      },
      closest(sel) {
        let cur = this;
        while (cur) {
          if (matchesSelector(cur, sel)) return cur;
          cur = cur.parentElement || null;
        }
        return null;
      },
      querySelectorAll(sel) {
        const results = [];
        const walk = (nodes) => {
          for (const ch of nodes) {
            if (!ch) continue;
            if (matchesSelector(ch, sel)) results.push(ch);
            if (Array.isArray(ch.children) && ch.children.length > 0) walk(ch.children);
          }
        };
        walk(this.children);
        return results;
      },
      querySelector(sel) {
        return this.querySelectorAll(sel)[0] || null;
      },
      dispatchEvent(evt) {
        const type = typeof evt === 'string' ? evt : evt.type;
        const eventObj = (evt && typeof evt === 'object') ? { target: el, ...evt } : { type, target: el };
        if (elListeners[type]) {
          elListeners[type].forEach(cb => cb(eventObj));
        }
        return true;
      },
      focus: () => {},
      blur: () => {},
      scrollIntoView: () => {}
    };
    return el;
  };

  const getElementById = (id) => {
    if (!elements[id]) {
      elements[id] = createMockElement(id);
    }
    return elements[id];
  };

  const listeners = {};

  const mockDoc = {
    body: createMockElement('body', 'body'),
    documentElement: createMockElement('html', 'html'),
    getElementById,
    createElement: (tag) => createMockElement('', tag),
    querySelectorAll: (sel) => [createMockElement('mock-item')],
    querySelector: (sel) => (sel && sel.startsWith('.') ? getElementById(sel) : createMockElement('mock-item')),
    addEventListener: (evt, cb) => {
      if (!listeners[evt]) listeners[evt] = [];
      listeners[evt].push(cb);
    },
    removeEventListener: () => {},
    dispatchEvent: (evt) => {
      const type = typeof evt === 'string' ? evt : evt.type;
      if (listeners[type]) {
        listeners[type].forEach(cb => cb(evt));
      }
    }
  };

  const mockStorage = {
    _data: {},
    getItem(k) { return this._data[k] || null; },
    setItem(k, v) { this._data[k] = String(v); },
    removeItem(k) { delete this._data[k]; },
    clear() { this._data = {}; }
  };

  const mockWin = {
    document: mockDoc,
    localStorage: mockStorage,
    sessionStorage: mockStorage,
    location: {
      hash: '',
      pathname: '/admin/admin_dashboard.html',
      search: '',
      href: 'http://localhost:8000/admin/admin_dashboard.html',
      reload: () => {}
    },
    history: { replaceState: () => {}, pushState: () => {} },
    addEventListener: (evt, cb) => mockDoc.addEventListener(evt, cb),
    removeEventListener: () => {},
    alert: () => {},
    confirm: () => true,
    fetch: async (url) => {
      if (url.includes('rejected-councils')) {
        return {
          ok: true,
          status: 200,
          headers: { get: () => 'Wed, 29 Aug 2026 07:00:00 GMT' },
          json: async () => sampleRejected
        };
      }
      if (url.includes('data_archive')) {
        return {
          ok: true,
          status: 200,
          headers: { get: () => 'Wed, 29 Aug 2026 07:00:00 GMT' },
          json: async () => ({ meetings: [] })
        };
      }
      return {
        ok: true,
        status: 200,
        headers: { get: () => 'Wed, 29 Aug 2026 07:00:00 GMT' },
        json: async () => sampleData
      };
    },
    Chart: function() { return { destroy: () => {}, update: () => {} }; },
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval
  };

  return { mockDoc, mockWin, elements };
}

function getPortalScriptEntries() {
  const htmlText = fs.readFileSync(INDEX_HTML_PATH, 'utf8');
  const matches = [...htmlText.matchAll(/<script\b[^>]*\bsrc=["'](\/[^"'?]+)(?:\?[^"']*)?["'][^>]*>/gi)];
  const entries = [];
  for (const m of matches) {
    const rel = m[1].replace(/^\/+/, '');
    if (rel.startsWith('vendor/')) continue;
    const absPath = path.join(PROJECT_ROOT, 'docs', rel);
    if (!fs.existsSync(absPath)) {
      throw new Error(`docs/index.html で参照されているスクリプトが存在しません: ${m[1]}`);
    }
    entries.push({ src: m[1], code: fs.readFileSync(absPath, 'utf8') });
  }
  return entries;
}

function evalPortalScripts(entries) {
  for (const entry of entries) {
    eval(entry.code);
  }
}

async function testPublicPortalRuntime(sampleData) {
  console.log("\n--------------------------------------------------");
  console.log(" [ランタイム検証 2/3] 公開ポータル (docs/js/* + docs/app.js) 実行時クラッシュ検証");
  console.log("--------------------------------------------------");

  const { mockDoc, mockWin, elements } = createMockDOM(sampleData, []);
  
  global.document = mockDoc;
  global.window = mockWin;
  global.localStorage = mockWin.localStorage;
  global.fetch = mockWin.fetch;
  global.alert = mockWin.alert;
  global.confirm = mockWin.confirm;
  global.Chart = mockWin.Chart;

  let portalScripts;
  let executionError = null;
  try {
    portalScripts = getPortalScriptEntries();
    if (portalScripts.length < 2) {
      throw new Error(`公開ポータルのスクリプト本数が不足しています: ${portalScripts.length}`);
    }
    evalPortalScripts(portalScripts);
  } catch (err) {
    executionError = err;
  }

  if (executionError) {
    logFail(`公開ポータルJS ロード時にスクリプトがクラッシュしました: ${executionError.stack || executionError.message}`);
    return false;
  }
  logPass(`公開ポータル外部スクリプト ${portalScripts.length} 本を順番にロード完了 (${portalScripts.map(s => s.src).join(', ')})`);

  try {
    await mockDoc.dispatchEvent({ type: 'DOMContentLoaded' });
    await new Promise(r => setTimeout(r, 60));
  } catch (err) {
    logFail(`app.js DOMContentLoaded 実行中に例外（TDZ/クラッシュ）が発生しました: ${err.stack || err.message}`);
    return false;
  }

  if (elements['timelineFeed'] && elements['councilsAccordionList']) {
    logPass(`app.js 初期化＆描画完了 (COUNCILS: ${mockWin.COUNCILS?.length || 0} 件, MEETINGS: ${mockWin.MEETINGS?.length || 0} 件)`);
  } else {
    logFail("app.js 必須描画コンテナへの出力が確認できませんでした");
    return false;
  }

  const testKeywords = ['年金', 'デジタル', '令和', '労働', 'AI', '審議会', 'xyznonexistent'];
  for (const kw of testKeywords) {
    try {
      if (elements['searchInput']) {
        elements['searchInput'].value = kw;
        elements['searchInput'].dispatchEvent({ type: 'input', target: { value: kw } });
      }
      logPass(`app.js フリーワード検索実行成功 (クエリ: "${kw}")`);
    } catch (err) {
      logFail(`app.js フリーワード検索実行時に例外発生 (クエリ: "${kw}"): ${err.stack || err.message}`);
      return false;
    }
  }

  try {
    if (elements['clearSearchBtn']) {
      elements['clearSearchBtn'].dispatchEvent({ type: 'click' });
    }
    logPass("app.js 検索クリアボタン実行成功");
  } catch (err) {
    logFail(`app.js 検索クリア時に例外発生: ${err.stack || err.message}`);
    return false;
  }

  // Design Quality Gate 実行時検証 1: BAN-02（0件省庁をセレクトボックスから除外）
  try {
    const activeSet = new Set();
    (mockWin.COUNCILS || []).forEach(c => { if (c.ministry) activeSet.add(c.ministry); });
    (mockWin.MEETINGS || []).forEach(m => { if (m.ministry) activeSet.add(m.ministry); });
    const zeroMinistries = Object.keys(mockWin.MINISTRIES || {}).filter(code => !activeSet.has(code));
    const renderedOptions = elements['ministrySelect'] ? elements['ministrySelect'].querySelectorAll('option') : [];
    const renderedValues = renderedOptions.map(o => o.value);
    if (!renderedValues.includes('ALL') || (activeSet.has('CAO') && !renderedValues.includes('CAO'))) {
      logFail("BAN-02検証: ministrySelect に実在省庁オプション (ALL / CAO) が描画されていません");
      return false;
    }
    const leakedZero = zeroMinistries.filter(code => renderedValues.includes(code));
    if (leakedZero.length > 0) {
      logFail(`BAN-02違反: 会議体・開催回が0件の省庁 (${leakedZero.join(', ')}) が ministrySelect に露出しています`);
      return false;
    }
    logPass(`Design Quality Gate (BAN-02): 0件省庁 ${zeroMinistries.length}件をフィルタ選択肢から完全除外確認`);
  } catch (err) {
    logFail(`BAN-02 検証中に例外発生: ${err.stack || err.message}`);
    return false;
  }

  // Design Quality Gate 実行時検証 2: モーダル閉鎖 3経路（×ボタン / 背景クリック / Escapeキー）
  try {
    const overlay = elements['documentModalOverlay'];
    const closeBtn = elements['modalCloseBtn'];
    if (!overlay || !closeBtn) {
      logFail("モーダル検証用 DOM 要素が見つかりません");
      return false;
    }
    overlay.classList.remove('hidden');
    closeBtn.dispatchEvent({ type: 'click' });
    if (!overlay.classList.contains('hidden')) {
      logFail("モーダル閉鎖経路①（×ボタンクリック）で hidden クラスが付与されませんでした");
      return false;
    }

    overlay.classList.remove('hidden');
    overlay.dispatchEvent({ type: 'click', target: overlay });
    if (!overlay.classList.contains('hidden')) {
      logFail("モーダル閉鎖経路②（背景オーバーレイクリック）で hidden クラスが付与されませんでした");
      return false;
    }

    overlay.classList.remove('hidden');
    mockDoc.dispatchEvent({ type: 'keydown', key: 'Escape' });
    if (!overlay.classList.contains('hidden')) {
      logFail("モーダル閉鎖経路③（Escape キー押下）で hidden クラスが付与されませんでした");
      return false;
    }
    logPass("Design Quality Gate (Design.md §1.4-3): モーダル閉鎖 3経路（×ボタン / 背景 / Escape）すべて合格");
  } catch (err) {
    logFail(`モーダル閉鎖 3経路検証中に例外発生: ${err.stack || err.message}`);
    return false;
  }

  // Design Quality Gate 実行時検証 3: アコーディオン .expanded 親クラス連動
  try {
    if (typeof mockWin.toggleMaterialsAccordion !== 'function') {
      logFail("window.toggleMaterialsAccordion が定義されていません");
      return false;
    }
    const acc = mockDoc.createElement('div');
    acc.classList.add('materials-accordion');
    const btn = mockDoc.createElement('button');
    const content = mockDoc.createElement('div');
    content.classList.add('materials-collapse-content');
    content.classList.add('hidden');
    const arrow = mockDoc.createElement('span');
    arrow.classList.add('toggle-arrow');
    btn.appendChild(arrow);
    acc.appendChild(btn);
    acc.appendChild(content);

    mockWin.toggleMaterialsAccordion(btn, 'test-accordion-1');
    if (!acc.classList.contains('expanded') || content.classList.contains('hidden')) {
      logFail("アコーディオン展開時に親 .materials-accordion へ .expanded が付与されませんでした");
      return false;
    }
    mockWin.toggleMaterialsAccordion(btn, 'test-accordion-1');
    if (acc.classList.contains('expanded') || !content.classList.contains('hidden')) {
      logFail("アコーディオン格納時に親 .materials-accordion から .expanded が除去されませんでした");
      return false;
    }
    logPass("Design Quality Gate (Design.md §1.4-3): アコーディオン親要素 .expanded クラス連動開閉を検証完了");
  } catch (err) {
    logFail(`アコーディオン .expanded 検証中に例外発生: ${err.stack || err.message}`);
    return false;
  }

  // URLパラメータ直リンク復元検証 (Drop 156 / Drop 158): フィルタ復元＋単一会議体表示＋未存在案内
  try {
    const sampleCouncilId = (sampleData.councils && sampleData.councils[0] && sampleData.councils[0].id) || '';
    if (!sampleCouncilId) {
      logFail("URLパラメータ復元検証用のサンプル会議体IDが取得できません");
      return false;
    }
    const { mockDoc: urlDoc, mockWin: urlWin, elements: urlEls } = createMockDOM(sampleData, []);
    let replacedUrl = '';
    urlWin.location.search = `?ministry=FSA&q=AI&mode=BY_DATE`;
    urlWin.location.pathname = '/';
    urlWin.location.href = `http://localhost:8000/${urlWin.location.search}`;
    urlWin.history.replaceState = (_, __, nextUrl) => { replacedUrl = nextUrl; };

    global.document = urlDoc;
    global.window = urlWin;
    global.localStorage = urlWin.localStorage;
    global.fetch = urlWin.fetch;
    global.Chart = urlWin.Chart;

    evalPortalScripts(portalScripts);
    await urlDoc.dispatchEvent({ type: 'DOMContentLoaded' });
    await new Promise(r => setTimeout(r, 40));

    if (urlEls['ministrySelect'].value !== 'FSA' || urlEls['searchInput'].value !== 'AI') {
      logFail(`URLパラメータによるフィルタ復元に失敗しました (ministry=${urlEls['ministrySelect'].value}, q=${urlEls['searchInput'].value})`);
      return false;
    }
    if (!urlEls['byDateView'] || urlEls['byDateView'].classList.contains('hidden')) {
      logFail("URLパラメータ (?mode=BY_DATE) による会議別タイムライン表示への切り替えに失敗しました");
      return false;
    }

    // replaceState 同期の疎通確認
    urlEls['searchInput'].value = 'DX';
    urlEls['searchInput'].dispatchEvent({ type: 'input', target: { value: 'DX' } });
    if (!replacedUrl.includes('q=DX') || !replacedUrl.includes('ministry=FSA')) {
      logFail(`状態変更時の history.replaceState 同期が期待通りではありません (${replacedUrl})`);
      return false;
    }
    logPass(`URLパラメータ初期化復元 (?ministry=FSA&q=AI&mode=BY_DATE) およびリアルタイム URL 同期を検証完了`);

    // 単一会議体表示モード検証 (Drop 158): 有効な ?council={id}
    const { mockDoc: singleDoc, mockWin: singleWin, elements: singleEls } = createMockDOM(sampleData, []);
    let singleReplacedUrl = '';
    singleWin.location.search = `?council=${encodeURIComponent(sampleCouncilId)}`;
    singleWin.location.pathname = '/';
    singleWin.location.href = `http://localhost:8000/${singleWin.location.search}`;
    singleWin.history.replaceState = (_, __, nextUrl) => { singleReplacedUrl = nextUrl; };

    global.document = singleDoc;
    global.window = singleWin;
    global.localStorage = singleWin.localStorage;
    global.fetch = singleWin.fetch;
    global.Chart = singleWin.Chart;

    evalPortalScripts(portalScripts);
    await singleDoc.dispatchEvent({ type: 'DOMContentLoaded' });
    await new Promise(r => setTimeout(r, 40));

    const singleHtml = (singleEls['councilsAccordionList'] && singleEls['councilsAccordionList'].innerHTML) || '';
    const cardCount = (singleHtml.match(/class="council-accordion-card /g) || []).length;
    if (
      !singleDoc.body.classList.contains('single-council-mode') ||
      cardCount !== 1 ||
      !singleHtml.includes('single-council-card') ||
      !singleHtml.includes(`council-card-${sampleCouncilId}`) ||
      !singleEls['singleCouncilBar'] ||
      singleEls['singleCouncilBar'].classList.contains('hidden') ||
      !singleEls['.hero-stats-strip']?.classList.contains('hidden') ||
      !singleEls['.filter-panel']?.classList.contains('hidden')
    ) {
      logFail(`単一会議体表示モード (?council=${sampleCouncilId}) の描画・表示制御が期待通りではありません (cardCount=${cardCount})`);
      return false;
    }

    // 戻りボタン押下で通常一覧へ復帰し、URLから ?council= が消えること
    singleEls['backToAllCouncilsBtn'].dispatchEvent({ type: 'click' });
    if (
      singleDoc.body.classList.contains('single-council-mode') ||
      !singleEls['singleCouncilBar'].classList.contains('hidden') ||
      singleReplacedUrl.includes('council=')
    ) {
      logFail(`単一会議体表示モードからの一覧復帰が期待通りではありません (replacedUrl=${singleReplacedUrl})`);
      return false;
    }
    logPass(`単一会議体表示モード (?council=${sampleCouncilId}) の1件限定表示・常時展開・一覧復帰を検証完了`);

    // 存在しない会議体ID指定時の案内カード検証 (Drop 158)
    const { mockDoc: missingDoc, mockWin: missingWin, elements: missingEls } = createMockDOM(sampleData, []);
    missingWin.location.search = '?council=nonexistent-council-999';
    missingWin.location.pathname = '/';
    missingWin.location.href = `http://localhost:8000/${missingWin.location.search}`;

    global.document = missingDoc;
    global.window = missingWin;
    global.localStorage = missingWin.localStorage;
    global.fetch = missingWin.fetch;
    global.Chart = missingWin.Chart;

    evalPortalScripts(portalScripts);
    await missingDoc.dispatchEvent({ type: 'DOMContentLoaded' });
    await new Promise(r => setTimeout(r, 40));

    const missingHtml = (missingEls['councilsAccordionList'] && missingEls['councilsAccordionList'].innerHTML) || '';
    if (!missingHtml.includes('指定された会議体が見つかりませんでした') || !missingHtml.includes('data-exit-single-council')) {
      logFail("存在しない会議体ID指定時の案内カード・一覧復帰ボタンが描画されていません");
      return false;
    }
    logPass("存在しない会議体ID (?council=nonexistent-council-999) の案内カード表示を検証完了");
  } catch (err) {
    logFail(`URLパラメータ復元検証中に例外発生: ${err.stack || err.message}`);
    return false;
  }

  return true;
}

async function testAdminDashboardRuntime(sampleData, sampleRejected) {
  console.log("\n--------------------------------------------------");
  console.log(" [ランタイム検証 3/3] 管理コンソール (admin_dashboard.html) 実行時クラッシュ検証");
  console.log("--------------------------------------------------");

  const { mockDoc, mockWin, elements } = createMockDOM(sampleData, sampleRejected);

  global.document = mockDoc;
  global.window = mockWin;
  global.localStorage = mockWin.localStorage;
  global.fetch = mockWin.fetch;
  global.alert = mockWin.alert;
  global.confirm = mockWin.confirm;
  global.Chart = mockWin.Chart;

  const adminHtml = fs.readFileSync(ADMIN_HTML_PATH, 'utf8');
  const srcMatches = [...adminHtml.matchAll(/<script[^>]*src=["']([^"']+)["'][^>]*>/gi)];
  const inlineMatches = [...adminHtml.matchAll(/<script(?![^>]*src=)>([\s\S]*?)<\/script>/gi)];

  if (srcMatches.length === 0 && inlineMatches.length === 0) {
    logFail("admin_dashboard.html 内に <script> が見つかりません");
    return false;
  }

  const adminInlineEventRegex = /\bon(?:click|change|input|submit|keydown|keyup)\s*=/i;
  if (adminInlineEventRegex.test(adminHtml)) {
    logFail("admin_dashboard.html にインラインイベントハンドラ属性が残存しています");
    return false;
  }

  let executionError = null;
  for (const sm of srcMatches) {
    const srcPath = path.resolve(path.dirname(ADMIN_HTML_PATH), sm[1]);
    if (fs.existsSync(srcPath)) {
      try {
        const srcCode = fs.readFileSync(srcPath, 'utf8');
        if (adminInlineEventRegex.test(srcCode)) {
          logFail(`${sm[1]} にインラインイベントハンドラ属性が残存しています`);
          return false;
        }
        if (/file:\/\/|apply_report\.py/i.test(srcCode)) {
          logFail(`${sm[1]} に旧 file:// / apply_report.py フォールバック記述が残存しています`);
          return false;
        }
        eval(srcCode);
      } catch (err) {
        executionError = err;
        break;
      }
    } else {
      logFail(`admin_dashboard.html で指定された外部スクリプトが見つかりません: ${sm[1]}`);
      return false;
    }
  }
  logPass(`管理コンソール静的品質ガード: 外部JS ${srcMatches.length}本・インラインイベント0件・旧file://案内0件を検証完了`);

  if (!executionError) {
    for (const m of inlineMatches) {
      try {
        eval(m[1]);
      } catch (err) {
        executionError = err;
        break;
      }
    }
  }

  if (executionError) {
    logFail(`admin_dashboard.html スクリプト実行時にクラッシュしました: ${executionError.stack || executionError.message}`);
    return false;
  }

  try {
    await mockDoc.dispatchEvent({ type: 'DOMContentLoaded' });
    await new Promise(r => setTimeout(r, 60));
  } catch (err) {
    logFail(`admin_dashboard.html DOMContentLoaded 実行中に例外（TDZ/クラッシュ）が発生しました: ${err.stack || err.message}`);
    return false;
  }

  let allTabsPassed = true;

  // 1. 会議体データ管理タブ (renderCards)
  try {
    if (typeof mockWin.renderCards === 'function') {
      elements['filterVerdict'].value = '';
      mockWin.renderCards();
      const count = elements['councilList']?.innerHTML?.length || 0;
      if (count > 0) {
        logPass(`[TAB 3] 会議体データ管理 (renderCards) 描画成功 (出力: ${count} bytes)`);
      } else {
        logFail("[TAB 3] 会議体データ管理 (renderCards) の出力が空です");
        allTabsPassed = false;
      }
    } else {
      logFail("window.renderCards 関数が定義されていません");
      allTabsPassed = false;
    }
  } catch (err) {
    logFail(`[TAB 3] 会議体データ管理 (renderCards) 実行時にクラッシュ: ${err.stack || err.message}`);
    allTabsPassed = false;
  }

  // 2. 会議データ管理タブ (renderMeetingsList)
  try {
    if (typeof mockWin.renderMeetingsList === 'function') {
      mockWin.renderMeetingsList();
      const count = elements['meetingsList']?.innerHTML?.length || 0;
      if (count > 0) {
        logPass(`[TAB 2] 会議データ管理 (renderMeetingsList) 描画成功 (出力: ${count} bytes)`);
      } else {
        logFail("[TAB 2] 会議データ管理 (renderMeetingsList) の出力が空です");
        allTabsPassed = false;
      }
    } else {
      logFail("window.renderMeetingsList 関数が定義されていません");
      allTabsPassed = false;
    }
  } catch (err) {
    logFail(`[TAB 2] 会議データ管理 (renderMeetingsList) 実行時にクラッシュ: ${err.stack || err.message}`);
    allTabsPassed = false;
  }

  // 3. 却下会議体管理タブ (renderRejectedList)
  try {
    if (typeof mockWin.renderRejectedList === 'function') {
      mockWin.renderRejectedList();
      const count = elements['rejectedList']?.innerHTML?.length || 0;
      if (count > 0) {
        logPass(`[TAB 4] 却下会議体管理 (renderRejectedList) 描画成功 (出力: ${count} bytes)`);
      } else {
        logFail("[TAB 4] 却下会議体管理 (renderRejectedList) の出力が空です");
        allTabsPassed = false;
      }
    } else {
      logFail("window.renderRejectedList 関数が定義されていません");
      allTabsPassed = false;
    }
  } catch (err) {
    logFail(`[TAB 4] 却下会議体管理 (renderRejectedList) 実行時にクラッシュ: ${err.stack || err.message}`);
    allTabsPassed = false;
  }

  // 4. 省庁メタデータ管理タブ (renderMinistryList)
  try {
    if (typeof mockWin.renderMinistryList === 'function') {
      mockWin.renderMinistryList();
      const count = elements['ministryListContainer']?.innerHTML?.length || 0;
      if (count > 0) {
        logPass(`[TAB 5] 省庁メタデータ管理 (renderMinistryList) 描画成功 (出力: ${count} bytes)`);
      } else {
        logFail("[TAB 5] 省庁メタデータ管理 (renderMinistryList) の出力が空です");
        allTabsPassed = false;
      }
    } else {
      logFail("window.renderMinistryList 関数が定義されていません");
      allTabsPassed = false;
    }
  } catch (err) {
    logFail(`[TAB 5] 省庁メタデータ管理 (renderMinistryList) 実行時にクラッシュ: ${err.stack || err.message}`);
    allTabsPassed = false;
  }

  // 描画済みHTMLにもインラインイベント属性が含まれないことを検証
  const renderedAdminHtml = [
    elements['councilList']?.innerHTML || '',
    elements['meetingsList']?.innerHTML || '',
    elements['rejectedList']?.innerHTML || '',
    elements['ministryListContainer']?.innerHTML || '',
  ].join('\n');
  if (adminInlineEventRegex.test(renderedAdminHtml)) {
    logFail("管理コンソールの描画結果HTMLにインラインイベントハンドラ属性が残存しています");
    allTabsPassed = false;
  } else {
    logPass("管理コンソール全4一覧タブ描画HTMLにインラインイベント属性0件を検証完了");
  }

  return allTabsPassed;
}

async function run() {
  console.log("==================================================");
  console.log(" UI Structure & JavaScript Runtime Validation");
  console.log("==================================================");

  const domOk = testUiDomStructureAndNoLeakage();
  if (!domOk) {
    process.exit(1);
  }

  let sampleData = { councils: [], meetings: [], ministries: {}, categories: {} };
  let sampleRejected = [];

  if (fs.existsSync(DATA_JSON_PATH)) {
    sampleData = JSON.parse(fs.readFileSync(DATA_JSON_PATH, 'utf8'));
  }
  if (fs.existsSync(REJECTED_JSON_PATH)) {
    sampleRejected = JSON.parse(fs.readFileSync(REJECTED_JSON_PATH, 'utf8'));
  }

  const portalOk = await testPublicPortalRuntime(sampleData);
  const adminOk = await testAdminDashboardRuntime(sampleData, sampleRejected);

  console.log("\n==================================================");
  if (domOk && portalOk && adminOk) {
    console.log(" 【結果】UI構造・ローカル専用化・全JavaScriptランタイム検証に合格しました（クラッシュ0件）。");
    process.exit(0);
  } else {
    console.error(" 【結果】UI構造またはJavaScriptランタイムエラーが検知されました。");
    process.exit(1);
  }
}

run().catch(err => {
  console.error("予期せぬテスト実行時エラー:", err);
  process.exit(1);
});
