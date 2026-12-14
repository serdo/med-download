const BRIDGE_BASE = "http://127.0.0.1:17890";

async function refreshPopup() {
  const badge = document.getElementById("statusBadge");
  const toggle = document.getElementById("autoToggle");
  const streamList = document.getElementById("streamList");

  const { autoCapture = true } = await chrome.storage.local.get({ autoCapture: true });
  toggle.checked = autoCapture;

  try {
    const resp = await fetch(`${BRIDGE_BASE}/health`);
    if (resp.ok) {
      const data = await resp.json();
      badge.textContent = `Bağlı (v${data.version || "0.1.0"})`;
      badge.classList.add("online");
    } else {
      badge.textContent = "Bağlı Değil";
      badge.classList.remove("online");
    }
  } catch {
    badge.textContent = "Bağlı Değil";
    badge.classList.remove("online");
  }

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id) return;

  chrome.runtime.sendMessage({ type: "GET_TAB_STREAMS", tabId: tab.id }, (resp) => {
    streamList.innerHTML = "";
    const streams = resp?.streams || [];
    if (streams.length === 0) {
      streamList.innerHTML = `<div style="font-size:11px;color:#909296;">Henüz canlı akış algılanmadı. Videoyu oynatmaya başlayın.</div>`;
      return;
    }

    for (const s of streams) {
      if (s.variants && s.variants.length > 0) {
        for (const v of s.variants) {
          const btn = document.createElement("button");
          btn.className = "action-btn";
          btn.textContent = `⬇ ${v.qualityLabel} (${v.type})`;
          btn.addEventListener("click", () => {
            chrome.runtime.sendMessage({
              type: "SEND_MEDIA_TO_APP",
              tabId: tab.id,
              url: v.url,
              referer: s.referer || tab.url,
              cookie: s.cookie || "",
              title: tab.title || ""
            });
            window.close();
          });
          streamList.appendChild(btn);
        }
      }

      const mainBtn = document.createElement("button");
      mainBtn.className = "action-btn";
      mainBtn.textContent = `⬇ ${s.label || s.type}`;
      mainBtn.addEventListener("click", () => {
        chrome.runtime.sendMessage({
          type: "SEND_MEDIA_TO_APP",
          tabId: tab.id,
          url: s.url,
          referer: s.referer || tab.url,
          cookie: s.cookie || "",
          title: tab.title || ""
        });
        window.close();
      });
      streamList.appendChild(mainBtn);
    }
  });
}

document.getElementById("autoToggle").addEventListener("change", async (e) => {
  await chrome.storage.local.set({ autoCapture: e.target.checked });
});

document.getElementById("analyzePageBtn").addEventListener("click", async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.url) return;
  chrome.runtime.sendMessage({
    type: "SEND_MEDIA_TO_APP",
    tabId: tab.id,
    url: tab.url,
    referer: tab.url,
    title: tab.title || ""
  });
  window.close();
});

refreshPopup();
