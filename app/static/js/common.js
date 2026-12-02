// Utilitários compartilhados pelas ferramentas da suíte.
window.VZ = (() => {
  const fmtTime = (sec) => {
    sec = Math.max(0, Math.round(sec));
    const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return [h, m, s].map((n) => String(n).padStart(2, "0")).join(":");
  };

  const parseTime = (text) => {
    text = (text || "").trim().replace(",", ".");
    if (!text) return null;
    const parts = text.split(":").map(Number);
    if (parts.length > 3 || parts.some((n) => Number.isNaN(n) || n < 0)) return NaN;
    return parts.reduce((acc, n) => acc * 60 + n, 0);
  };

  const fmtSize = (bytes) => {
    if (!bytes) return "";
    const units = ["B", "KB", "MB", "GB"];
    let i = 0;
    while (bytes >= 1024 && i < units.length - 1) { bytes /= 1024; i++; }
    return `${bytes.toFixed(i > 1 ? 1 : 0)} ${units[i]}`;
  };

  const showError = (el, msg) => { el.textContent = msg || ""; el.hidden = !msg; };

  async function api(path, body) {
    const res = await fetch(path, body ? {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    } : undefined);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const detail = Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join("; ") : data.detail;
      throw new Error(detail || `Erro ${res.status}`);
    }
    return data;
  }

  function setLoading(btn, loading, text) {
    btn.disabled = loading;
    const span = btn.querySelector("span");
    if (!btn.dataset.text) btn.dataset.text = span.textContent;
    span.textContent = loading ? text : btn.dataset.text;
  }

  // Consulta um job até terminar, chamando onUpdate a cada resposta.
  function pollJob(url, onUpdate, interval = 1000) {
    const tick = async () => {
      let job;
      try {
        job = await api(url);
      } catch (err) {
        onUpdate({ status: "error", error: err.message });
        return;
      }
      onUpdate(job);
      if (job.status !== "done" && job.status !== "error") setTimeout(tick, interval);
    };
    tick();
  }

  async function copyText(text, btn) {
    try {
      await navigator.clipboard.writeText(text);
      if (btn) {
        const span = btn.querySelector("span") || btn;
        const old = span.textContent;
        span.textContent = "Copiado!";
        setTimeout(() => { span.textContent = old; }, 1500);
      }
    } catch { /* clipboard indisponível */ }
  }

  return { fmtTime, parseTime, fmtSize, showError, api, setLoading, pollJob, copyText };
})();
