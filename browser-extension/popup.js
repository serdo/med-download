const BRIDGE_BASE = "http://127.0.0.1:17890";

const statusBadge = document.getElementById("statusBadge");
const autoCaptureToggle = document.getElementById("autoCaptureToggle");
const btnAnalyzeMedia = document.getElementById("btnAnalyzeMedia");
const btnDownloadPage = document.getElementById("btnDownloadPage");
const feedback = document.getElementById("feedback");

async function checkStatus() {
  try {
    const resp = await fetch(`${BRIDGE_BASE}/api/ping`);
    const data = await resp.json();
    if (data && data.ok) {
      statusBadge.textContent = `Bağlı (v${data.version})`;
      statusBadge.className = "badge badge-ok";
      return true;
    }
  } catch {
    // Bağlantı yok
  }
  statusBadge.textContent = "Uygulama Kapalı";
  statusBadge.className = "badge badge-off";
  return false;
}

function getActiveTab() {
  return new Promise((resolve) => {
    chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
      resolve(tabs && tabs[0] ? tabs[0] : null);
    });
  });
}

async function sendCurrentTab(mode) {
  feedback.textContent = "İstek gönderiliyor...";
  const tab = await getActiveTab();
  if (!tab || !tab.url || !tab.url.startsWith("http")) {
    feedback.textContent = "Bu sekmede geçerli bir HTTP/HTTPS adresi yok.";
    return;
  }

  try {
    const resp = await fetch(`${BRIDGE_BASE}/api/capture`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: tab.url,
        mode: mode,
        referer: tab.url,
        user_agent: navigator.userAgent
      })
    });
    const data = await resp.json();
    if (resp.ok && data.ok) {
      feedback.textContent = data.message || "Med Download uygulamasına iletildi.";
    } else {
      feedback.textContent = data.error || "İstek işlenemedi.";
    }
  } catch {
    feedback.textContent = "Med Download açık değil. Lütfen önce masaüstü uygulamasını başlatın.";
  }
}

chrome.storage.local.get({ autoCapture: true }, (items) => {
  autoCaptureToggle.checked = Boolean(items.autoCapture);
});

autoCaptureToggle.addEventListener("change", () => {
  chrome.storage.local.set({ autoCapture: autoCaptureToggle.checked });
  feedback.textContent = autoCaptureToggle.checked
    ? "Otomatik yakalama açıldı."
    : "Otomatik yakalama kapatıldı.";
});

btnAnalyzeMedia.addEventListener("click", () => sendCurrentTab("media"));
btnDownloadPage.addEventListener("click", () => sendCurrentTab("file"));

checkStatus();
