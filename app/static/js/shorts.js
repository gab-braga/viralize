(() => {
  const { fmtSize, showError, api, setLoading, pollJob, copyText } = window.VZ;
  const $ = (sel) => document.querySelector(sel);
  const form = $("#shorts-form");

  // Etapa da interface a partir do texto de estágio enviado pelo backend.
  const stepOf = (stage = "") => {
    if (/^(Cortando|Finalizando|Concluído)/.test(stage)) return 3;
    if (/^Analisando/.test(stage)) return 2;
    if (/^(Preparando|Transcrevendo)/.test(stage)) return 1;
    return 0;
  };

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = $("#form-error");
    showError(errEl, "");
    const min = Number($("#min_duration").value), max = Number($("#max_duration").value);
    if (max < min + 5) return showError(errEl, "A duração máxima precisa ser pelo menos 5s maior que a mínima.");

    const body = {
      url: $("#url").value.trim(),
      count: Number($("#count").value),
      min_duration: min,
      max_duration: max,
      height: $("#height").value ? Number($("#height").value) : null,
    };
    const btn = $("#go-btn");
    setLoading(btn, true, "Enviando…");
    try {
      const job = await api("/api/shorts/jobs", body);
      track(job);
    } catch (err) {
      showError(errEl, err.message);
      setLoading(btn, false);
    }
  });

  function track(job) {
    history.replaceState(null, "", `#job=${job.id}`);
    $("#results").hidden = true;
    $("#clips").innerHTML = "";
    $("#progress").hidden = false;
    setLoading($("#go-btn"), true, "Processando…");
    render(job);
    pollJob(`/api/shorts/jobs/${job.id}`, render, 1500);
  }

  function render(job) {
    const card = $("#progress");
    card.dataset.status = job.status;
    if (job.meta?.title) $("#p-title").textContent = job.meta.title;
    if (job.label) $("#p-label").textContent = job.label;

    const current = job.status === "done" ? 4 : stepOf(job.stage);
    document.querySelectorAll("#steps li").forEach((li) => {
      const step = Number(li.dataset.step);
      li.className = step < current ? "is-done" : step === current ? (job.status === "error" ? "is-error" : "is-active") : "";
    });

    const progress = card.querySelector(".progress");
    const bar = card.querySelector(".progress-bar");
    progress.classList.toggle("is-indeterminate", job.status === "running" && job.progress == null);
    bar.style.width = job.progress != null ? `${job.progress}%` : (job.status === "done" ? "100%" : "0%");

    const stage = $("#p-stage");
    if (job.status === "error") {
      stage.textContent = "";
      showError($("#p-error"), job.error || "Falhou");
      setLoading($("#go-btn"), false);
    } else {
      showError($("#p-error"), "");
      stage.textContent = job.status === "done"
        ? "Pronto!"
        : job.progress != null ? `${job.stage} · ${Math.round(job.progress)}%` : `${job.stage}…`;
    }

    if (job.status === "done") {
      setLoading($("#go-btn"), false);
      renderClips(job);
    }
  }

  function renderClips(job) {
    const clips = job.meta?.clips || [];
    const list = $("#clips");
    list.innerHTML = "";
    $("#r-title").textContent = `${clips.length} ${clips.length === 1 ? "corte" : "cortes"}, do maior para o menor potencial`;

    for (const clip of clips) {
      const el = $("#clip-tpl").content.firstElementChild.cloneNode(true);
      const src = `/api/shorts/jobs/${job.id}/clips/${clip.index}`;
      el.querySelector("video").src = src;
      const score = el.querySelector(".score");
      score.textContent = `${clip.score}`;
      score.title = "Nota viral (0–100)";
      score.dataset.level = clip.score >= 80 ? "high" : clip.score >= 60 ? "mid" : "low";
      el.querySelector(".clip-time").textContent =
        `${clip.start_label} → ${clip.end_label} · ${Math.round(clip.duration)}s · ${fmtSize(clip.file_size)}`;
      el.querySelector(".clip-title").textContent = clip.title;
      el.querySelector(".clip-reason").textContent = clip.reason;
      el.querySelector(".clip-desc").textContent = clip.description;
      el.querySelector(".clip-tags").textContent = clip.hashtags.join(" ");
      const dl = el.querySelector(".clip-download");
      dl.href = `${src}?download=true`;

      const descText = [clip.description, clip.hashtags.join(" ")].filter(Boolean).join("\n\n");
      el.querySelector("[data-copy=title]").addEventListener("click", (e) => copyText(clip.title, e.currentTarget));
      el.querySelector("[data-copy=desc]").addEventListener("click", (e) => copyText(descText, e.currentTarget));
      list.append(el);
    }
    $("#results").hidden = false;
  }

  // Retoma um processamento ao recarregar a página (#job=<id>).
  const resume = location.hash.match(/job=([\w-]+)/);
  if (resume) {
    api(`/api/shorts/jobs/${resume[1]}`)
      .then((job) => {
        if (job.status === "done") {
          $("#progress").hidden = false;
          render(job);
        } else if (job.status !== "error") {
          track(job);
        }
      })
      .catch(() => history.replaceState(null, "", location.pathname));
  }
})();
