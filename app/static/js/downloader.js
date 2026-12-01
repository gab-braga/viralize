(() => {
  const $ = (sel) => document.querySelector(sel);
  const urlForm = $("#url-form");
  const dlForm = $("#dl-form");
  const state = { info: null, url: null, player: null, ytReady: false };

  // ---------- utilitários ----------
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
  const showError = (el, msg) => { el.textContent = msg; el.hidden = !msg; };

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

  // ---------- player do YouTube (para marcar o trecho) ----------
  window.onYouTubeIframeAPIReady = () => { state.ytReady = true; if (state.info) loadPlayer(state.info); };

  function loadPlayer(info) {
    const wrap = $(".player-wrap");
    if (!state.ytReady) {
      // Sem a API do YouTube (offline/bloqueada): mostra a thumbnail.
      if (info.thumbnail) wrap.innerHTML = `<img src="${info.thumbnail}" alt="">`;
      return;
    }
    if (state.player && state.player.cueVideoById) {
      state.player.cueVideoById(info.id);
    } else {
      state.player = new YT.Player("player", {
        videoId: info.id,
        playerVars: { rel: 0, modestbranding: 1 },
      });
    }
  }

  function currentPlayerTime() {
    try { return state.player && state.player.getCurrentTime ? state.player.getCurrentTime() : null; }
    catch { return null; }
  }

  // ---------- passo 1: buscar vídeo ----------
  urlForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("#fetch-btn");
    showError($("#url-error"), "");
    setLoading(btn, true, "Buscando…");
    try {
      const url = $("#url").value.trim();
      const info = await api("/api/downloader/info", { url });
      state.info = info;
      state.url = url;
      renderInfo(info);
    } catch (err) {
      showError($("#url-error"), err.message);
    } finally {
      setLoading(btn, false);
    }
  });

  function renderInfo(info) {
    $("#v-title").textContent = info.title || "";
    $("#v-channel").textContent = info.channel || "";
    $("#v-duration").textContent = info.duration ? fmtTime(info.duration) : "—";

    const height = $("#height");
    height.innerHTML = "";
    height.add(new Option("Melhor disponível", ""));
    for (const q of info.qualities) {
      const opt = new Option(q.label, q.height);
      opt.dataset.size = q.size || "";
      height.add(opt);
    }
    if (info.qualities[0]) height.options[0].dataset.size = info.qualities[0].size || "";

    const af = $("#audio_format");
    af.innerHTML = "";
    info.audio_formats.forEach((f) => af.add(new Option(f.label, f.id)));

    const ab = $("#audio_bitrate");
    ab.innerHTML = "";
    info.audio_bitrates.forEach((b) => ab.add(new Option(`${b} kbps`, b, b === 192, b === 192)));

    $("#use-range").checked = false;
    $("#range").hidden = true;
    $("#start").value = "00:00:00";
    $("#end").value = info.duration ? fmtTime(info.duration) : "";
    showError($("#dl-error"), "");

    $("#options").hidden = false;
    loadPlayer(info);
    updateEstimate();
  }

  // ---------- passo 2: opções ----------
  const mode = () => dlForm.querySelector("input[name=mode]:checked").value;

  dlForm.addEventListener("change", (e) => {
    if (e.target.name === "mode") {
      document.querySelectorAll("[data-mode]").forEach((el) => { el.hidden = el.dataset.mode !== mode(); });
    }
    if (e.target.id === "use-range") $("#range").hidden = !e.target.checked;
    updateEstimate();
  });
  dlForm.addEventListener("input", updateEstimate);

  document.querySelectorAll("[data-mark]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const t = currentPlayerTime();
      if (t == null) return;
      $(`#${btn.dataset.mark}`).value = fmtTime(t);
      updateEstimate();
    });
  });

  function selectedSeconds() {
    const total = state.info?.duration || null;
    if (!$("#use-range").checked) return { seconds: total, error: null };
    const start = parseTime($("#start").value) ?? 0;
    const end = parseTime($("#end").value) ?? total;
    if (Number.isNaN(start) || Number.isNaN(end)) return { error: "Tempo inválido. Use hh:mm:ss." };
    if (end == null) return { seconds: null, error: null };
    if (end - start < 1) return { error: "O fim precisa ser depois do início." };
    if (total && start >= total) return { error: "O início passa da duração do vídeo." };
    return { seconds: Math.min(end, total || end) - start, error: null };
  }

  function updateEstimate() {
    if (!state.info) return;
    const { seconds, error } = selectedSeconds();
    $("#range-info").textContent = error
      || (seconds != null && $("#use-range").checked ? `Duração do trecho: ${fmtTime(seconds)}` : "Dê play no vídeo e use “Agora” para marcar o início e o fim.");
    $("#range-info").classList.toggle("is-error", Boolean(error));

    let estimate = null;
    if (seconds) {
      if (mode() === "audio") {
        estimate = (Number($("#audio_bitrate").value) * 1000 / 8) * seconds;
      } else {
        const opt = $("#height").selectedOptions[0];
        const full = Number(opt?.dataset.size || 0);
        if (full && state.info.duration) estimate = full * (seconds / state.info.duration);
      }
    }
    $("#estimate").textContent = estimate ? `Tamanho estimado: ~${fmtSize(estimate)}` : "";
  }

  dlForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = $("#dl-error");
    const { error } = selectedSeconds();
    if (error) return showError(errEl, error);
    showError(errEl, "");

    const useRange = $("#use-range").checked;
    const body = {
      url: state.url,
      mode: mode(),
      height: $("#height").value ? Number($("#height").value) : null,
      audio_format: $("#audio_format").value,
      audio_bitrate: Number($("#audio_bitrate").value),
      start: useRange ? $("#start").value.trim() || null : null,
      end: useRange ? $("#end").value.trim() || null : null,
    };
    const btn = $("#dl-btn");
    setLoading(btn, true, "Enviando…");
    try {
      const job = await api("/api/downloader/jobs", body);
      addJob(job, state.info.title);
    } catch (err) {
      showError(errEl, err.message);
    } finally {
      setLoading(btn, false);
    }
  });

  // ---------- passo 3: acompanhamento ----------
  function addJob(job, title) {
    const li = $("#job-tpl").content.firstElementChild.cloneNode(true);
    li.querySelector(".job-title").textContent = title || "Vídeo";
    li.querySelector(".job-label").textContent = job.label;
    $("#jobs").prepend(li);
    $("#jobs-section").hidden = false;
    renderJob(li, job);
    poll(li, job.id);
  }

  function renderJob(li, job) {
    const bar = li.querySelector(".progress-bar");
    const progress = li.querySelector(".progress");
    const stage = li.querySelector(".job-stage");
    li.dataset.status = job.status;
    progress.classList.toggle("is-indeterminate", job.status === "running" && job.progress == null);
    bar.style.width = job.progress != null ? `${job.progress}%` : (job.status === "done" ? "100%" : "0%");

    if (job.status === "error") {
      stage.textContent = job.error || "Falhou";
    } else if (job.status === "done") {
      stage.textContent = `Pronto${job.file_size ? ` · ${fmtSize(job.file_size)}` : ""}`;
      const save = li.querySelector(".job-save");
      save.href = `/api/downloader/jobs/${job.id}/file`;
      save.hidden = false;
    } else {
      stage.textContent = job.progress != null ? `${job.stage} · ${Math.round(job.progress)}%` : `${job.stage}…`;
    }
  }

  async function poll(li, id) {
    try {
      const job = await api(`/api/downloader/jobs/${id}`);
      renderJob(li, job);
      if (job.status === "done" || job.status === "error") return;
    } catch (err) {
      renderJob(li, { status: "error", error: err.message });
      return;
    }
    setTimeout(() => poll(li, id), 1000);
  }
})();
