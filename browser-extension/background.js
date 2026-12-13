const BRIDGE_BASE = "http://127.0.0.1:17890";
const MIN_AUTO_SIZE_BYTES = 5 * 1024 * 1024; // 5 MB

const CAPTURE_EXTENSIONS = new Set([
  "zip", "rar", "7z", "tar", "gz", "xz", "bz2", "zst",
  "iso", "img", "deb", "rpm", "appimage", "exe", "msi", "dmg", "pkg", "apk",
  "mp4", "mkv", "webm", "avi", "mov", "flv", "ts",
  "mp3", "flac", "wav", "m4a", "ogg", "opus",
  "pdf", "epub"
]);

function getAutoCaptureEnabled() {
  return new Promise((resolve) => {
    chrome.storage.local.get({ autoCapture: true }, (items) => {
      resolve(Boolean(items.autoCapture));
    });
  });
}

function extractExtension(urlStr, filename) {
  const source = (filename || urlStr || "").split("?")[0].split("#")[0];
  const lastDot = source.lastIndexOf(".");
  if (lastDot === -1) return "";
  return source.slice(lastDot + 1).toLowerCase();
}

function extractBasename(filename) {
  if (!filename) return null;
  const parts = filename.replace(/\\/g, "/").split("/");
  const base = parts[parts.length - 1].trim();
  return base || null;
}

async function isBridgeAlive() {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 1200);
  try {
    const resp = await fetch(`${BRIDGE_BASE}/api/ping`, {
      method: "GET",
      signal: controller.signal
    });
    if (!resp.ok) return false;
    const data = await resp.json();
    return Boolean(data && data.ok);
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

async function sendToBridge(payload) {
  const resp = await fetch(`${BRIDGE_BASE}/api/capture`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  if (!resp.ok) {
    throw new Error("Köprü isteği reddetti.");
  }
  return resp.json();
}

function setupContextMenus() {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: "med-download-file",
      title: "Med Download ile Dosya İndir",
      contexts: ["link"]
    });
    chrome.contextMenus.create({
      id: "med-download-media",
      title: "Med Download ile Video / Akış Analiz Et",
      contexts: ["link", "page", "video", "audio"]
    });
  });
}

chrome.runtime.onInstalled.addListener(() => {
  setupContextMenus();
});

chrome.runtime.onStartup.addListener(() => {
  setupContextMenus();
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const targetUrl = info.linkUrl || info.srcUrl || info.pageUrl || (tab && tab.url);
  if (!targetUrl || !targetUrl.startsWith("http")) {
    return;
  }

  const mode = info.menuItemId === "med-download-media" ? "media" : "file";
  try {
    await sendToBridge({
      url: targetUrl,
      mode: mode,
      referer: (tab && tab.url) || null,
      user_agent: navigator.userAgent
    });
  } catch {
    // Uygulama kapalıysa sessizce geç
  }
});

chrome.downloads.onCreated.addListener(async (item) => {
  const url = item.finalUrl || item.url || "";
  if (!url.startsWith("http://") && !url.startsWith("https://")) {
    return;
  }
  if (url.startsWith(BRIDGE_BASE)) {
    return;
  }

  const enabled = await getAutoCaptureEnabled();
  if (!enabled) {
    return;
  }

  const ext = extractExtension(url, item.filename);
  const isLargeFile = typeof item.fileSize === "number" && item.fileSize >= MIN_AUTO_SIZE_BYTES;
  const isKnownExt = CAPTURE_EXTENSIONS.has(ext);

  if (!isLargeFile && !isKnownExt) {
    return;
  }

  const alive = await isBridgeAlive();
  if (!alive) {
    return;
  }

  try {
    await sendToBridge({
      url: url,
      mode: "file",
      filename: extractBasename(item.filename),
      referer: item.referrer || null,
      user_agent: navigator.userAgent
    });
    chrome.downloads.cancel(item.id, () => {
      chrome.downloads.erase({ id: item.id });
    });
  } catch {
    // Aktarım başarısızsa tarayıcı indirmeye devam etsin
  }
});
