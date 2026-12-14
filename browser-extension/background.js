const BRIDGE_BASE = "http://127.0.0.1:17890";
const MIN_AUTO_SIZE_BYTES = 5 * 1024 * 1024; // 5 MB

const ARCHIVE_AND_MEDIA_EXTS = new Set([
  "zip", "rar", "7z", "tar", "gz", "xz", "bz2",
  "iso", "img", "deb", "rpm", "appimage",
  "mp4", "mkv", "webm", "avi", "mov", "flv",
  "mp3", "flac", "wav", "m4a", "ogg",
  "exe", "msi", "apk", "pdf"
]);

const MEDIA_URL_RE = /\.(m3u8|mpd|mp4|webm|mkv|mov|flv)(\?|#|$)/i;
const SEGMENT_URL_RE = /\.(ts|m4s|aac|vtt)(\?|#|$)/i;
const MEDIA_MIME_RE = /^(video\/|application\/vnd\.apple\.mpegurl|application\/x-mpegurl|application\/dash\+xml)/i;

// Sekme bazlı yakalanan video akışları: Map<tabId, Map<url, StreamItem>>
const tabStreams = new Map();
// İstek bazlı yakalanan başlıklar: Map<url, { referer, userAgent, cookie }>
const requestHeadersCache = new Map();

function rememberHeaders(url, headersObj) {
  if (!url || !headersObj) return;
  const existing = requestHeadersCache.get(url) || {};
  requestHeadersCache.set(url, {
    referer: headersObj.referer || existing.referer || "",
    userAgent: headersObj.userAgent || existing.userAgent || navigator.userAgent,
    cookie: headersObj.cookie || existing.cookie || ""
  });
  if (requestHeadersCache.size > 400) {
    const oldestKey = requestHeadersCache.keys().next().value;
    requestHeadersCache.delete(oldestKey);
  }
}

async function resolveCookiesForUrl(url) {
  try {
    if (!chrome.cookies || !url.startsWith("http")) return "";
    const cookies = await chrome.cookies.getAll({ url });
    if (!cookies || cookies.length === 0) return "";
    return cookies.map((c) => `${c.name}=${c.value}`).join("; ");
  } catch {
    return "";
  }
}

function detectStreamType(url, contentType) {
  const ct = (contentType || "").toLowerCase();
  if (ct.includes("mpegurl") || /\.m3u8(\?|#|$)/i.test(url)) return "HLS";
  if (ct.includes("dash+xml") || /\.mpd(\?|#|$)/i.test(url)) return "DASH";
  if (ct.includes("webm") || /\.webm(\?|#|$)/i.test(url)) return "WEBM";
  return "MP4";
}

function formatBytes(bytes) {
  const num = Number(bytes || 0);
  if (!num || num <= 0) return "";
  const units = ["B", "KB", "MB", "GB"];
  let val = num;
  for (const unit of units) {
    if (val < 1024 || unit === units[units.length - 1]) {
      return `${val.toFixed(1)} ${unit}`;
    }
    val /= 1024;
  }
  return "";
}

async function parseHlsVariants(masterUrl, headers) {
  try {
    const fetchHeaders = {};
    if (headers.referer) fetchHeaders["Referer"] = headers.referer;
    const resp = await fetch(masterUrl, {
      credentials: "include",
      headers: fetchHeaders
    });
    if (!resp.ok) return [];
    const text = await resp.text();
    if (!text.includes("#EXT-X-STREAM-INF")) return [];

    const lines = text.split(/\r?\n/);
    const variants = [];
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i].trim();
      if (!line.startsWith("#EXT-X-STREAM-INF:")) continue;
      const resMatch = line.match(/RESOLUTION=(\d+)x(\d+)/i);
      const bwMatch = line.match(/BANDWIDTH=(\d+)/i);
      const height = resMatch ? Number(resMatch[2]) : 0;
      const bandwidth = bwMatch ? Number(bwMatch[1]) : 0;

      let nextLine = "";
      for (let j = i + 1; j < lines.length; j++) {
        const candidate = lines[j].trim();
        if (candidate && !candidate.startsWith("#")) {
          nextLine = candidate;
          break;
        }
      }
      if (!nextLine) continue;

      const resolvedUrl = new URL(nextLine, masterUrl).toString();
      const qualityLabel = height > 0 ? `${height}p` : `${Math.round(bandwidth / 1000)} kbps`;
      variants.push({
        url: resolvedUrl,
        height,
        bandwidth,
        qualityLabel,
        type: "HLS"
      });
    }

    variants.sort((a, b) => (b.height - a.height) || (b.bandwidth - a.bandwidth));
    const seen = new Set();
    return variants.filter((v) => {
      if (seen.has(v.qualityLabel)) return false;
      seen.add(v.qualityLabel);
      return true;
    });
  } catch {
    return [];
  }
}

async function registerDetectedStream(tabId, streamUrl, contentType, contentLength, tabUrl, tabTitle) {
  if (tabId < 0 || !streamUrl || !streamUrl.startsWith("http")) return;
  if (streamUrl.startsWith(BRIDGE_BASE)) return;
  if (SEGMENT_URL_RE.test(streamUrl) && !MEDIA_URL_RE.test(streamUrl)) return;

  if (!tabStreams.has(tabId)) {
    tabStreams.set(tabId, new Map());
  }
  const map = tabStreams.get(tabId);
  if (map.has(streamUrl)) return;

  const cached = requestHeadersCache.get(streamUrl) || {};
  const cookieStr = cached.cookie || (await resolveCookiesForUrl(streamUrl)) || (tabUrl ? await resolveCookiesForUrl(tabUrl) : "");
  const headers = {
    referer: cached.referer || tabUrl || "",
    userAgent: cached.userAgent || navigator.userAgent,
    cookie: cookieStr
  };
  rememberHeaders(streamUrl, headers);

  const streamType = detectStreamType(streamUrl, contentType);
  const sizeText = formatBytes(contentLength);
  const item = {
    url: streamUrl,
    type: streamType,
    sizeText,
    label: sizeText ? `${streamType} Akışı (${sizeText})` : `${streamType} Video Akışı`,
    title: tabTitle || "",
    referer: headers.referer,
    userAgent: headers.userAgent,
    cookie: headers.cookie,
    variants: [],
    timestamp: Date.now()
  };

  map.set(streamUrl, item);

  if (streamType === "HLS") {
    const variants = await parseHlsVariants(streamUrl, headers);
    if (variants.length > 0) {
      item.variants = variants;
      map.set(streamUrl, item);
    }
  }

  chrome.tabs.sendMessage(tabId, {
    type: "MED_STREAMS_UPDATED",
    streams: Array.from(map.values())
  }).catch(() => {});
}

// 1. İstek başlıklarını (Referer, Cookie, User-Agent) yakala
const beforeSendListener = (details) => {
  if (!details.requestHeaders) return;
  const parsed = {};
  for (const h of details.requestHeaders) {
    const name = (h.name || "").toLowerCase();
    if (name === "referer") parsed.referer = h.value || "";
    else if (name === "user-agent") parsed.userAgent = h.value || "";
    else if (name === "cookie") parsed.cookie = h.value || "";
  }
  rememberHeaders(details.url, parsed);
};

try {
  chrome.webRequest.onBeforeSendHeaders.addListener(
    beforeSendListener,
    { urls: ["http://*/*", "https://*/*"] },
    ["requestHeaders", "extraHeaders"]
  );
} catch {
  chrome.webRequest.onBeforeSendHeaders.addListener(
    beforeSendListener,
    { urls: ["http://*/*", "https://*/*"] },
    ["requestHeaders"]
  );
}

// 2. Yanıt başlıklarından video/akış bağlantılarını yakala
chrome.webRequest.onHeadersReceived.addListener(
  (details) => {
    if (details.tabId < 0) return;
    let contentType = "";
    let contentLength = 0;
    for (const h of details.responseHeaders || []) {
      const name = (h.name || "").toLowerCase();
      if (name === "content-type") contentType = h.value || "";
      else if (name === "content-length") contentLength = Number(h.value || 0);
    }

    const isMedia = MEDIA_URL_RE.test(details.url) || MEDIA_MIME_RE.test(contentType);
    if (!isMedia) return;

    chrome.tabs.get(details.tabId, (tab) => {
      const tabUrl = chrome.runtime.lastError ? "" : (tab?.url || "");
      const tabTitle = chrome.runtime.lastError ? "" : (tab?.title || "");
      registerDetectedStream(details.tabId, details.url, contentType, contentLength, tabUrl, tabTitle);
    });
  },
  { urls: ["http://*/*", "https://*/*"] },
  ["responseHeaders"]
);

chrome.tabs.onRemoved.addListener((tabId) => {
  tabStreams.delete(tabId);
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (changeInfo.status === "loading" && changeInfo.url) {
    tabStreams.delete(tabId);
  }
});

async function checkBridgeHealth() {
  try {
    const resp = await fetch(`${BRIDGE_BASE}/health`, { method: "GET" });
    if (!resp.ok) return { online: false };
    const data = await resp.json();
    return { online: true, version: data.version || "0.1.0" };
  } catch {
    return { online: false };
  }
}

async function sendToBridge(payload) {
  try {
    const resp = await fetch(`${BRIDGE_BASE}/capture`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    if (!resp.ok) return { ok: false, error: `HTTP ${resp.status}` };
    return await resp.json();
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

function getExtension(filenameOrUrl) {
  const clean = (filenameOrUrl || "").split("?")[0].split("#")[0];
  const idx = clean.lastIndexOf(".");
  if (idx === -1) return "";
  return clean.slice(idx + 1).toLowerCase();
}

function extractBasename(filepath) {
  if (!filepath) return null;
  const parts = filepath.split(/[/\\]/);
  return parts[parts.length - 1] || null;
}

// 3. Otomatik dosya indirme yakalama (5 MB üzeri veya arşiv/medya uzantıları)
chrome.downloads.onCreated.addListener(async (item) => {
  const url = item.finalUrl || item.url || "";
  if (!url.startsWith("http://") && !url.startsWith("https://")) return;
  if (url.startsWith(BRIDGE_BASE)) return;

  const { autoCapture = true } = await chrome.storage.local.get({ autoCapture: true });
  if (!autoCapture) return;

  const basename = extractBasename(item.filename);
  const ext = getExtension(basename || url);
  const size = Number(item.totalBytes || item.fileSize || 0);

  const shouldIntercept =
    (size > 0 && size >= MIN_AUTO_SIZE_BYTES) ||
    ARCHIVE_AND_MEDIA_EXTS.has(ext);

  if (!shouldIntercept) return;

  const health = await checkBridgeHealth();
  if (!health.online) return;

  const cookieStr = await resolveCookiesForUrl(url);
  const result = await sendToBridge({
    url,
    mode: "file",
    filename: basename,
    referer: item.referrer || "",
    user_agent: navigator.userAgent,
    cookie: cookieStr
  });

  if (result.ok) {
    try {
      await chrome.downloads.cancel(item.id);
      await chrome.downloads.erase({ id: item.id });
    } catch {
      // Yoksay
    }
  }
});

// 4. Sağ tık bağlam menüleri
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: "med-download-link",
      title: "Med Download ile İndir",
      contexts: ["link", "video", "audio", "image"]
    });
    chrome.contextMenus.create({
      id: "med-analyze-page",
      title: "Bu Sayfadaki Videoyu Analiz Et (Med Download)",
      contexts: ["page", "video"]
    });
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const health = await checkBridgeHealth();
  if (!health.online) return;

  if (info.menuItemId === "med-download-link") {
    const targetUrl = info.linkUrl || info.srcUrl;
    if (!targetUrl) return;
    const isMedia = MEDIA_URL_RE.test(targetUrl);
    const cookieStr = await resolveCookiesForUrl(targetUrl);
    await sendToBridge({
      url: targetUrl,
      mode: isMedia ? "media" : "file",
      referer: info.pageUrl || (tab ? tab.url : ""),
      user_agent: navigator.userAgent,
      cookie: cookieStr,
      title: tab?.title || ""
    });
  } else if (info.menuItemId === "med-analyze-page") {
    const tabId = tab?.id;
    const streams = tabId !== undefined && tabStreams.has(tabId)
      ? Array.from(tabStreams.get(tabId).values())
      : [];
    const primary = streams[0];
    const targetUrl = primary ? primary.url : (info.pageUrl || tab?.url || "");
    if (!targetUrl) return;
    const cookieStr = primary?.cookie || (await resolveCookiesForUrl(targetUrl));
    await sendToBridge({
      url: targetUrl,
      mode: "media",
      referer: primary?.referer || info.pageUrl || tab?.url || "",
      user_agent: navigator.userAgent,
      cookie: cookieStr,
      title: tab?.title || ""
    });
  }
});

// 5. İçerik betiği (video üstü IDM kutucuğu) ve popup ile iletişim
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg?.type === "GET_TAB_STREAMS") {
    const tabId = msg.tabId ?? sender.tab?.id;
    const list = tabId !== undefined && tabStreams.has(tabId)
      ? Array.from(tabStreams.get(tabId).values())
      : [];
    sendResponse({ streams: list });
    return true;
  }

  if (msg?.type === "SEND_MEDIA_TO_APP") {
    (async () => {
      const health = await checkBridgeHealth();
      if (!health.online) {
        sendResponse({ ok: false, offline: true });
        return;
      }

      const tabId = msg.tabId ?? sender.tab?.id;
      const tabUrl = sender.tab?.url || msg.pageUrl || "";
      const tabTitle = sender.tab?.title || msg.title || "";
      const targetUrl = msg.url;
      const cached = requestHeadersCache.get(targetUrl) || {};
      const cookieStr =
        msg.cookie ||
        cached.cookie ||
        (await resolveCookiesForUrl(targetUrl)) ||
        (tabUrl ? await resolveCookiesForUrl(tabUrl) : "");

      const res = await sendToBridge({
        url: targetUrl,
        mode: "media",
        referer: msg.referer || cached.referer || tabUrl,
        user_agent: navigator.userAgent,
        cookie: cookieStr,
        title: tabTitle
      });
      sendResponse(res);
    })();
    return true;
  }

  return false;
});
