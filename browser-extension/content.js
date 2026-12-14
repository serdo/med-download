(() => {
  if (window.__medDownloadOverlayLoaded) return;
  window.__medDownloadOverlayLoaded = true;

  let detectedStreams = [];
  let activeVideo = null;
  let dismissedForPage = false;
  let lastPageUrl = window.location.href;

  // Shadow DOM ile sayfa CSS'inden bağımsız yüzen IDM kutucuğu
  const host = document.createElement("div");
  host.id = "med-download-idm-overlay-host";
  host.style.cssText = [
    "position: fixed",
    "z-index: 2147483647",
    "display: none",
    "pointer-events: auto",
    "font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif"
  ].join(";");

  const shadow = host.attachShadow({ mode: "open" });
  shadow.innerHTML = `
    <style>
      .med-bar {
        display: inline-flex;
        align-items: center;
        background: linear-gradient(135deg, #1864ab 0%, #1c7ed6 100%);
        color: #ffffff;
        border-radius: 6px;
        box-shadow: 0 4px 14px rgba(0, 0, 0, 0.38);
        border: 1px solid rgba(255, 255, 255, 0.25);
        font-size: 12px;
        line-height: 1;
        user-select: none;
        overflow: hidden;
      }
      .med-main-btn {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        background: transparent;
        border: none;
        color: #ffffff;
        padding: 7px 10px;
        font-size: 12px;
        font-weight: 600;
        cursor: pointer;
      }
      .med-main-btn:hover {
        background: rgba(255, 255, 255, 0.14);
      }
      .med-badge {
        background: rgba(0, 0, 0, 0.28);
        padding: 2px 5px;
        border-radius: 4px;
        font-size: 10px;
        font-weight: 700;
      }
      .med-drop-btn {
        background: rgba(0, 0, 0, 0.16);
        border: none;
        border-left: 1px solid rgba(255, 255, 255, 0.2);
        color: #ffffff;
        padding: 7px 8px;
        font-size: 11px;
        cursor: pointer;
      }
      .med-drop-btn:hover {
        background: rgba(0, 0, 0, 0.3);
      }
      .med-close-btn {
        background: rgba(0, 0, 0, 0.16);
        border: none;
        border-left: 1px solid rgba(255, 255, 255, 0.2);
        color: rgba(255, 255, 255, 0.85);
        padding: 7px 7px;
        font-size: 11px;
        cursor: pointer;
      }
      .med-close-btn:hover {
        background: #c92a2a;
        color: #ffffff;
      }
      .med-menu {
        display: none;
        flex-direction: column;
        margin-top: 4px;
        background: #1e2229;
        color: #f1f3f5;
        border: 1px solid #373a40;
        border-radius: 6px;
        box-shadow: 0 8px 20px rgba(0, 0, 0, 0.48);
        min-width: 230px;
        max-width: 320px;
        overflow: hidden;
      }
      .med-menu.open {
        display: flex;
      }
      .med-menu-header {
        padding: 6px 10px;
        font-size: 11px;
        font-weight: 600;
        color: #909296;
        background: #14171c;
        border-bottom: 1px solid #2c2e33;
      }
      .med-menu-item {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 8px;
        background: transparent;
        border: none;
        border-bottom: 1px solid #2c2e33;
        color: #f8f9fa;
        padding: 8px 10px;
        font-size: 12px;
        text-align: left;
        cursor: pointer;
      }
      .med-menu-item:last-child {
        border-bottom: none;
      }
      .med-menu-item:hover {
        background: #1c7ed6;
        color: #ffffff;
      }
      .med-tag {
        font-size: 10px;
        padding: 2px 5px;
        border-radius: 4px;
        background: rgba(255, 255, 255, 0.14);
        white-space: nowrap;
      }
      .med-toast {
        display: none;
        margin-top: 4px;
        padding: 6px 10px;
        border-radius: 5px;
        font-size: 11px;
        font-weight: 600;
        background: #212529;
        color: #ffd43b;
        border: 1px solid #495057;
      }
    </style>
    <div class="med-bar">
      <button class="med-main-btn" id="medMainBtn" title="Med Download ile bu videoyu indir">
        <span>⬇ Bu videoyu indir</span>
        <span class="med-badge" id="medBadge">HD</span>
      </button>
      <button class="med-drop-btn" id="medDropBtn" title="Video kalitelerini göster">▼</button>
      <button class="med-close-btn" id="medCloseBtn" title="Gizle">✕</button>
    </div>
    <div class="med-menu" id="medMenu"></div>
    <div class="med-toast" id="medToast"></div>
  `;

  const mainBtn = shadow.getElementById("medMainBtn");
  const badgeEl = shadow.getElementById("medBadge");
  const dropBtn = shadow.getElementById("medDropBtn");
  const closeBtn = shadow.getElementById("medCloseBtn");
  const menuEl = shadow.getElementById("medMenu");
  const toastEl = shadow.getElementById("medToast");

  function showToast(text, isError = false) {
    toastEl.textContent = text;
    toastEl.style.color = isError ? "#ff8787" : "#69db7c";
    toastEl.style.display = "block";
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => {
      toastEl.style.display = "none";
    }, 3500);
  }

  function collectDirectVideoUrls() {
    const list = [];
    const seen = new Set();
    const videos = Array.from(document.querySelectorAll("video"));
    for (const v of videos) {
      const candidates = [v.currentSrc, v.src];
      for (const s of v.querySelectorAll("source")) {
        if (s.src) candidates.push(s.src);
      }
      for (const raw of candidates) {
        if (!raw || !raw.startsWith("http") || raw.startsWith("blob:")) continue;
        if (seen.has(raw)) continue;
        seen.add(raw);
        list.push({
          url: raw,
          type: /\.m3u8/i.test(raw) ? "HLS" : "MP4",
          label: "MP4 Video (Tüm Kaliteler)",
          variants: []
        });
      }
    }
    return list;
  }

  function getMergedCandidates() {
    const merged = [...detectedStreams];
    const seen = new Set(merged.map((s) => s.url));
    for (const direct of collectDirectVideoUrls()) {
      if (!seen.has(direct.url)) {
        seen.add(direct.url);
        merged.push(direct);
      }
    }
    return merged;
  }

  const NATIVE_PLATFORM_RE = /(^|\.)(youtube\.com|youtu\.be|instagram\.com|x\.com|twitter\.com|dailymotion\.com|dai\.ly|tiktok\.com|facebook\.com|fb\.watch|vimeo\.com|twitch\.tv|reddit\.com)$/i;

  function isNativePlatformPage() {
    return NATIVE_PLATFORM_RE.test(window.location.hostname || "");
  }

  function buildQualityItems() {
    if (isNativePlatformPage()) {
      return [{
        label: "Tüm Kaliteleri Analiz Et ve İndir",
        tag: "HD",
        url: window.location.href,
        referer: window.location.href,
        cookie: ""
      }];
    }

    const candidates = getMergedCandidates();
    const resolvedItems = [];
    const fallbackItems = [];
    const seenLabels = new Set();

    for (const stream of candidates) {
      if (stream.variants && stream.variants.length > 0) {
        for (const v of stream.variants) {
          const lbl = v.qualityLabel || "MP4 Video";
          if (seenLabels.has(lbl)) continue;
          seenLabels.add(lbl);
          resolvedItems.push({
            label: lbl,
            tag: v.type || "MP4",
            url: v.url,
            referer: stream.referer || window.location.href,
            cookie: stream.cookie || ""
          });
        }
      } else {
        const lbl = stream.label || "MP4 Video (Kalite Seç)";
        fallbackItems.push({
          label: lbl,
          tag: "MP4",
          url: stream.url,
          referer: stream.referer || window.location.href,
          cookie: stream.cookie || ""
        });
      }
    }

    if (resolvedItems.length > 0) {
      return resolvedItems;
    }

    const uniqueFallback = [];
    for (const item of fallbackItems) {
      if (seenLabels.has(item.label)) continue;
      seenLabels.add(item.label);
      uniqueFallback.push(item);
    }

    if (uniqueFallback.length > 0) {
      return uniqueFallback;
    }

    return [{
      label: "Sayfa Videosunu Analiz Et",
      tag: "SAYFA",
      url: window.location.href,
      referer: window.location.href,
      cookie: ""
    }];
  }

  function refreshMenuAndBadge() {
    const items = buildQualityItems();
    const first = items[0];
    if (first) {
      badgeEl.textContent = first.label.match(/\d+p/)?.[0] || "MP4";
    }

    menuEl.innerHTML = `<div class="med-menu-header">İndirilecek Video Kalitesini Seçin</div>`;
    for (const item of items) {
      const btn = document.createElement("button");
      btn.className = "med-menu-item";
      btn.innerHTML = `<span>${item.label}</span><span class="med-tag">${item.tag}</span>`;
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        menuEl.classList.remove("open");
        triggerDownload(item);
      });
      menuEl.appendChild(btn);
    }
  }

  function triggerDownload(item) {
    showToast("Med Download'a gönderiliyor...");
    chrome.runtime.sendMessage(
      {
        type: "SEND_MEDIA_TO_APP",
        url: item.url,
        referer: item.referer || window.location.href,
        cookie: item.cookie || "",
        pageUrl: window.location.href,
        title: document.title || ""
      },
      (resp) => {
        if (chrome.runtime.lastError || !resp || !resp.ok) {
          showToast("Med Download uygulaması kapalı! Önce programı açın.", true);
          return;
        }
        showToast("Med Download kalite seçimi açıldı!");
      }
    );
  }

  mainBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    const items = buildQualityItems();
    triggerDownload(items[0]);
  });

  dropBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    refreshMenuAndBadge();
    menuEl.classList.toggle("open");
  });

  closeBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    dismissedForPage = true;
    host.style.display = "none";
  });

  document.addEventListener("click", () => {
    menuEl.classList.remove("open");
  });

  function findPrimaryVideo() {
    const videos = Array.from(document.querySelectorAll("video"));
    let best = null;
    let bestArea = 0;
    for (const v of videos) {
      const rect = v.getBoundingClientRect();
      if (rect.width < 220 || rect.height < 120) continue;
      if (rect.bottom < 0 || rect.top > window.innerHeight) continue;
      const area = rect.width * rect.height;
      if (area > bestArea) {
        bestArea = area;
        best = v;
      }
    }
    return best;
  }

  function updateOverlayPosition() {
    if (window.location.href !== lastPageUrl) {
      lastPageUrl = window.location.href;
      dismissedForPage = false;
      refreshMenuAndBadge();
    }
    if (dismissedForPage) {
      host.style.display = "none";
      return;
    }

    const video = findPrimaryVideo();
    if (!video) {
      host.style.display = "none";
      activeVideo = null;
      return;
    }

    if (!host.isConnected && document.body) {
      document.body.appendChild(host);
    }

    if (activeVideo !== video) {
      activeVideo = video;
      refreshMenuAndBadge();
    }

    const rect = video.getBoundingClientRect();
    const topPos = Math.max(8, rect.top + 8);
    const rightOffset = Math.max(8, window.innerWidth - rect.right + 8);

    host.style.top = `${Math.round(topPos)}px`;
    host.style.right = `${Math.round(rightOffset)}px`;
    host.style.display = "block";
  }

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg?.type === "MED_STREAMS_UPDATED" && Array.isArray(msg.streams)) {
      detectedStreams = msg.streams;
      refreshMenuAndBadge();
      updateOverlayPosition();
    }
  });

  function syncStreamsFromBackground() {
    chrome.runtime.sendMessage({ type: "GET_TAB_STREAMS" }, (resp) => {
      if (!chrome.runtime.lastError && resp && Array.isArray(resp.streams)) {
        detectedStreams = resp.streams;
        refreshMenuAndBadge();
        updateOverlayPosition();
      }
    });
  }

  const observer = new MutationObserver(() => {
    updateOverlayPosition();
  });

  if (document.documentElement) {
    observer.observe(document.documentElement, { childList: true, subtree: true });
  }

  window.addEventListener("scroll", updateOverlayPosition, { passive: true });
  window.addEventListener("resize", updateOverlayPosition, { passive: true });
  document.addEventListener("play", () => {
    syncStreamsFromBackground();
    updateOverlayPosition();
  }, true);

  setInterval(() => {
    if (!dismissedForPage) {
      updateOverlayPosition();
    }
  }, 1200);

  syncStreamsFromBackground();
  updateOverlayPosition();
})();
