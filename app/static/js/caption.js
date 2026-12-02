(() => {
  const { fmtTime, fmtSize, showError, setLoading, pollJob, copyText } = window.VZ;
  const $ = (sel) => document.querySelector(sel);
  const form = $("#caption-form");
  const input = $("#video");
  const uploadArea = $("#upload-area");
  const fileCard = $("#file-card");
  const preview = $("#preview");
  const context = $("#context");
  const maxDuration = Number(form.dataset.maxDuration);
  const maxBytes = Number(form.dataset.maxBytes);
  const ACCEPTED = /\.(mp4|mov|m4v|webm|mkv|avi)$/i;
  const state = { file: null, valid: false, busy: false };

  // ---------- escolher / arrastar ----------
  const openPicker = () => { if (!state.busy) input.click(); };
  uploadArea.addEventListener("click", openPicker);
  uploadArea.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openPicker(); }
  });
  $("#change-file").addEventListener("click", openPicker);
  $("#remove-file").addEventListener("click", clearFile);
  input.addEventListener("change", () => { if (input.files[0]) selectFile(input.files[0]); input.value = ""; });

  // Soltar o arquivo na área de upload ou sobre o cartão (para trocar).
  for (const zone of [uploadArea, fileCard]) {
    zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("is-over"); });
    zone.addEventListener("dragleave", (e) => { if (!zone.contains(e.relatedTarget)) zone.classList.remove("is-over"); });
    zone.addEventListener("drop", (e) => {
      e.preventDefault();
      zone.classList.remove("is-over");
      const file = e.dataTransfer.files[0];
      if (file && !state.busy) selectFile(file);
    });
  }
  // Evita que soltar fora da área abra o vídeo no navegador.
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());

  function selectFile(file) {
    showError($("#form-error"), "");
    if (!file.type.startsWith("video/") && !ACCEPTED.test(file.name)) {
      showError($("#form-error"), "Esse arquivo não parece ser um vídeo. Use MP4, MOV, WEBM ou MKV.");
      return;
    }
    state.file = file;
    state.valid = false;
    if (preview.src) URL.revokeObjectURL(preview.src);
    preview.src = URL.createObjectURL(file);

    $("#file-name").textContent = file.name;
    $("#file-meta").textContent = fmtSize(file.size);
    setStatus("checking", "Verificando o vídeo…");
    uploadArea.hidden = true;
    fileCard.hidden = false;

    if (file.size > maxBytes) {
      setStatus("error", `Arquivo maior que ${fmtSize(maxBytes)}.`);
      return updateButton();
    }
    preview.onloadedmetadata = () => {
      const d = preview.duration;
      fileCard.classList.toggle("is-vertical", preview.videoHeight > preview.videoWidth);
      $("#file-meta").textContent = `${fmtSize(file.size)} · ${fmtTime(d)}`;
      if (d > maxDuration + 0.5) {
        setStatus("error", `Vídeo com ${fmtTime(d)}: o máximo é ${fmtTime(maxDuration)}.`);
      } else {
        state.valid = true;
        setStatus("ok", "Pronto para enviar");
      }
      updateButton();
    };
    // Formato que o navegador não reproduz: o servidor valida no envio.
    preview.onerror = () => {
      state.valid = true;
      setStatus("ok", "Sem prévia neste navegador; será validado no envio");
      updateButton();
    };
    updateButton();
  }

  function clearFile() {
    if (state.busy) return;
    state.file = null;
    state.valid = false;
    if (preview.src) URL.revokeObjectURL(preview.src);
    preview.removeAttribute("src");
    preview.load();
    fileCard.hidden = true;
    fileCard.classList.remove("is-vertical");
    uploadArea.hidden = false;
    showError($("#form-error"), "");
    updateButton();
  }

  function setStatus(kind, text) {
    const el = $("#file-status");
    el.dataset.kind = kind;
    el.textContent = text;
  }

  function updateButton() {
    $("#go-btn").disabled = form.dataset.hasKey !== "true" || !state.file || !state.valid || state.busy;
    $("#change-file").disabled = $("#remove-file").disabled = state.busy;
  }

  context.addEventListener("input", () => { $("#context-count").textContent = context.value.length; });

  // ---------- estilo ----------
  const selectedStyle = () => form.querySelector("input[name=style]:checked");
  const updateStyleHint = () => {
    const chip = selectedStyle()?.closest(".style-chip");
    $("#style-hint").textContent = chip ? chip.title : "";
  };
  form.querySelectorAll("input[name=style]").forEach((r) => r.addEventListener("change", updateStyleHint));
  updateStyleHint();

  // ---------- envio ----------
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!state.file || !state.valid || state.busy) return;
    state.busy = true;
    updateButton();
    setLoading($("#go-btn"), true, "Processando…");
    showError($("#form-error"), "");
    $("#results").hidden = true;
    $("#progress").hidden = false;
    render({ status: "running", stage: "Enviando o vídeo", progress: 0 });

    const data = new FormData();
    data.append("video", state.file);
    data.append("context", context.value.trim());
    data.append("style", selectedStyle()?.value || "auto");

    // XHR para acompanhar o progresso do upload.
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/caption/jobs");
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable) {
        render({ status: "running", stage: "Enviando o vídeo", progress: Math.round((ev.loaded / ev.total) * 100) });
      }
    };
    xhr.upload.onload = () => render({ status: "running", stage: "Validando o vídeo", progress: null });
    xhr.onload = () => {
      let body = {};
      try { body = JSON.parse(xhr.responseText); } catch { /* resposta vazia */ }
      if (xhr.status >= 400) return render({ status: "error", error: body.detail || `Erro ${xhr.status}` });
      pollJob(`/api/caption/jobs/${body.id}`, render);
    };
    xhr.onerror = () => render({ status: "error", error: "Falha de conexão ao enviar o vídeo." });
    xhr.send(data);
  });

  const stepOf = (stage = "") => {
    if (/^Gerando/.test(stage)) return 2;
    if (/^(Enviando|Validando)/.test(stage)) return 0;
    return 1;
  };

  let lastStep = 0;
  function render(job) {
    const card = $("#progress");
    card.dataset.status = job.status;
    if (job.status === "running" || job.status === "queued") lastStep = stepOf(job.stage);
    const current = job.status === "done" ? 3 : lastStep;
    document.querySelectorAll("#steps li").forEach((li) => {
      const step = Number(li.dataset.step);
      li.className = step < current ? "is-done"
        : step === current ? (job.status === "error" ? "is-error" : "is-active") : "";
    });

    card.querySelector(".progress").classList.toggle("is-indeterminate", job.status === "running" && job.progress == null);
    card.querySelector(".progress-bar").style.width =
      job.progress != null ? `${job.progress}%` : (job.status === "done" ? "100%" : "0%");

    const stage = $("#p-stage");
    if (job.status === "error") {
      stage.textContent = "";
      showError($("#p-error"), job.error || "Falhou");
    } else {
      showError($("#p-error"), "");
      stage.textContent = job.status === "done" ? "Pronto!"
        : job.progress != null ? `${job.stage} · ${job.progress}%` : `${job.stage}…`;
    }

    if (job.status === "done" || job.status === "error") {
      state.busy = false;
      lastStep = 0;
      setLoading($("#go-btn"), false);
      updateButton();
    }
    if (job.status === "done") renderResults(job.meta);
  }

  function renderResults(meta) {
    const badge = $("#r-style");
    badge.hidden = !meta.style_label;
    badge.textContent = meta.style_auto ? `Estilo escolhido pela IA: ${meta.style_label}` : `Estilo: ${meta.style_label}`;

    const list = $("#titles");
    list.innerHTML = "";
    for (const t of meta.titles || []) {
      const el = $("#title-tpl").content.firstElementChild.cloneNode(true);
      el.querySelector(".angle").textContent = t.angle;
      el.querySelector(".title-text").textContent = t.title;
      el.querySelector(".title-reason").textContent = t.reason;
      el.querySelector("button").addEventListener("click", (e) => copyText(t.title, e.currentTarget));
      list.append(el);
    }
    $("#r-description").textContent = meta.description || "";
    const tags = (meta.hashtags || []).join(" ");
    $("#r-hashtags").textContent = tags;
    $("#copy-caption").onclick = (e) => copyText([meta.description, tags].filter(Boolean).join("\n\n"), e.currentTarget);
    $("#r-transcript").textContent = meta.transcript || "(nenhuma fala detectada)";
    $("#results").hidden = false;
    $("#results").scrollIntoView({ behavior: "smooth", block: "start" });
  }
})();
