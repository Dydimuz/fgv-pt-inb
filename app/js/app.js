import { renderRichText, escapeHtml } from "./format.js";
import {
  loadState,
  saveState,
  recordAnswer,
  matchesEdital,
  filterQuestions,
  computeStats,
  computeOfficialScore,
  exportBackupJson,
  importBackupJson,
  resetProgress,
} from "./state.js";
import { buildAutopsyMarkdown, copyMarkdown, downloadTextFile } from "./exporter.js";

const $ = (id) => document.getElementById(id);

const appState = {
  materiasConfig: null,
  materiaCache: new Map(), // materiaId -> { meta, textos_base, questoes }
  allTextosBase: {},
  userState: loadState(),
  session: null,
  currentMarkdown: "",
  toastTimer: null,
};

function showView(viewId) {
  for (const id of ["view-loading", "view-error", "view-home", "view-quiz", "view-summary"]) {
    $(id).classList.toggle("hidden", id !== viewId);
  }
  window.scrollTo({ top: 0, behavior: "instant" });
}

function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(appState.toastTimer);
  appState.toastTimer = setTimeout(() => el.classList.add("hidden"), 2500);
}

function shuffle(arr) {
  const copy = [...arr];
  for (let i = copy.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  return copy;
}

function getMateriaMeta(id) {
  return appState.materiasConfig.materias.find((m) => m.id === id) || appState.materiasConfig.materias[0];
}

async function fetchMateriaData(materiaId) {
  if (appState.materiaCache.has(materiaId)) {
    return appState.materiaCache.get(materiaId);
  }
  const meta = getMateriaMeta(materiaId);
  const res = await fetch(meta.arquivo, { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status} ao carregar ${meta.arquivo}`);
  const data = await res.json();
  if (!data || !Array.isArray(data.questoes)) {
    throw new Error(`Formato inválido em ${meta.arquivo}`);
  }
  // Garante campos padrao mesmo em questoes legadas
  for (const q of data.questoes) {
    if (!q.materia) q.materia = materiaId;
    if (!q.banca) q.banca = "FGV";
    if (!q.tipo_questao) q.tipo_questao = "multipla_escolha";
  }
  Object.assign(appState.allTextosBase, data.textos_base || {});
  appState.materiaCache.set(materiaId, data);
  return data;
}

function getEditalMeta(id) {
  const list = appState.materiasConfig?.modelos || [];
  return list.find((m) => m.id === id) || list[0] || {
    id: "completo",
    nome: "Banco Completo",
    subtitulo: "Agregador de Questões · Todas as Bancas",
    descricao: "Todas as questões reais disponíveis.",
    usa_pesos: false,
    tem_simulado_oficial: false,
  };
}

async function initApp() {
  showView("view-loading");
  try {
    $("loading-message").textContent = "Carregando banco de questões...";
    const res = await fetch("./data/materias.json", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status} ao carregar materias.json`);
    appState.materiasConfig = await res.json();

    // Carrega materia ativa primeiro para render imediato
    const activeId = appState.userState.prefs.activeMateria;
    await fetchMateriaData(activeId);
    renderHome();
    showView("view-home");

    // Pre-carrega demais materias silenciosamente para mostrar progresso nos cards
    Promise.allSettled(
      appState.materiasConfig.materias.map((m) => fetchMateriaData(m.id))
    ).then(() => {
      if (!$("view-home").classList.contains("hidden")) {
        renderMateriaCards();
      }
    });
  } catch (err) {
    $("error-message").textContent = String(err?.message || err);
    showView("view-error");
  }
}

/* ==================== HOME ==================== */

function renderMateriaCards() {
  const grid = $("materia-grid");
  grid.innerHTML = "";
  const activeId = appState.userState.prefs.activeMateria;
  const editalId = appState.userState.prefs.editalModel;
  const isInb = editalId === "inb_2026";

  for (const m of appState.materiasConfig.materias) {
    const cached = appState.materiaCache.get(m.id);
    let statsTxt = "Carregando...";
    if (cached) {
      const scoped = cached.questoes.filter((q) => matchesEdital(q, editalId));
      const st = computeStats(scoped, appState.userState);
      statsTxt =
        st.total === 0
          ? "0 questões"
          : st.answered > 0
            ? `${st.answered}/${st.total} · ${st.accuracyPct}%`
            : `${st.total} qts`;
    }

    const temaCount = isInb
      ? m.temas.filter((t) => !Array.isArray(t.editais) || t.editais.includes("inb_2026")).length
      : m.temas.length;
    const rightLabel = isInb ? `p.${m.peso} · ${m.max_pts}pts` : `${temaCount} temas`;

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `materia-card${m.id === activeId ? " active" : ""}`;
    btn.dataset.materiaId = m.id;
    btn.innerHTML = `
      <div class="materia-card-top">
        <span class="materia-short">${escapeHtml(m.short_label)}</span>
        <span class="materia-pts">${escapeHtml(rightLabel)}</span>
      </div>
      <div class="materia-title">${escapeHtml(m.nome)}</div>
      <div class="materia-stats">${escapeHtml(statsTxt)}</div>
    `;
    btn.addEventListener("click", async () => {
      if (appState.userState.prefs.activeMateria === m.id) return;
      appState.userState.prefs.activeMateria = m.id;
      appState.userState.prefs.banca = "all";
      saveState(appState.userState);
      if (!appState.materiaCache.has(m.id)) {
        $("loading-message").textContent = `Carregando ${m.nome}...`;
        showView("view-loading");
        try {
          await fetchMateriaData(m.id);
        } catch (err) {
          $("error-message").textContent = String(err?.message || err);
          showView("view-error");
          return;
        }
        showView("view-home");
      }
      renderHome();
    });
    grid.appendChild(btn);
  }
}

function renderHome() {
  const { userState } = appState;
  const editalId = userState.prefs.editalModel;
  const editalMeta = getEditalMeta(editalId);
  const isInb = editalId === "inb_2026";
  const meta = getMateriaMeta(userState.prefs.activeMateria);
  const data = appState.materiaCache.get(meta.id);
  const questions = data?.questoes || [];
  const editalQuestions = questions.filter((q) => matchesEdital(q, editalId));

  // Header & switcher de modelo/edital
  $("brand-subtitle").textContent = editalMeta.subtitulo;
  $("edital-hint").textContent = isInb
    ? "Filtrando apenas o edital INB 01/2026"
    : "Todas as questões reais disponíveis";
  document.querySelectorAll("[data-edital]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.edital === editalId);
  });
  $("official-action-section").classList.toggle("hidden", !editalMeta.tem_simulado_oficial);

  renderMateriaCards();

  // Toggles de filtro
  document.querySelectorAll("[data-period]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.period === userState.prefs.period);
  });
  document.querySelectorAll("[data-status]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.status === userState.prefs.status);
  });
  document.querySelectorAll("[data-banca]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.banca === userState.prefs.banca);
  });
  document.querySelectorAll("[data-qty]").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset.qty) === userState.prefs.temaBatchSize);
  });

  $("filter-banca-row").classList.toggle("hidden", !meta.tem_filtro_banca);

  // Pool de edital + periodo + banca para stats
  const basePool = editalQuestions.filter((q) => {
    if (userState.prefs.period === "2023-2025" && (q.ano == null || q.ano < 2023)) return false;
    if (meta.tem_filtro_banca && userState.prefs.banca === "FGV" && String(q.banca || "").toUpperCase() !== "FGV") {
      return false;
    }
    return true;
  });

  const gStats = computeStats(basePool, userState);
  $("stat-answered").textContent = String(gStats.answered);
  $("stat-pool-total").textContent = `de ${gStats.total} (${userState.prefs.period === "all" ? "todos" : "23–26"})`;
  $("stat-accuracy").textContent = gStats.accuracyPct === null ? "—" : `${gStats.accuracyPct}%`;
  $("stat-mastery").textContent = gStats.masteryPct === null ? "—" : `${gStats.masteryPct}%`;
  $("stat-false-hits").textContent = String(gStats.falseHits);

  const filteredPool = filterQuestions(questions, userState, meta);
  $("filter-summary-text").textContent =
    `${filteredPool.length} ${filteredPool.length === 1 ? "questão disponível" : "questões disponíveis"} em ${meta.nome}`;

  const years = editalQuestions.map((q) => q.ano).filter((y) => Number.isFinite(y));
  const maxYear = years.length ? Math.max(...years) : "—";
  $("dataset-badge").textContent = isInb
    ? `INB: ${editalQuestions.length} qts · até ${maxYear}`
    : `${editalQuestions.length} qts · até ${maxYear}`;

  const simBtn = $("btn-start-simulado");
  const simCount = Math.min(10, filteredPool.length);
  simBtn.disabled = filteredPool.length === 0;
  $("simulado-title").textContent = `Treino Rápido — ${meta.nome} (${simCount})`;
  $("simulado-subtitle").textContent =
    filteredPool.length === 0
      ? "Nenhuma questão neste filtro — ajuste acima"
      : `${simCount} ${simCount === 1 ? "questão sorteada" : "questões sorteadas"} do filtro atual`;

  $("tema-section-title").textContent = isInb
    ? `Temas INB 2026 — ${meta.nome}`
    : `Todos os Temas — ${meta.nome}`;
  renderTemaList(meta, filteredPool, basePool, editalId);
  renderProvaSelect(filteredPool);
}

function renderTemaList(meta, filteredPool, basePool, editalId) {
  const container = $("tema-list");
  container.innerHTML = "";
  const isInb = editalId === "inb_2026";
  const hasExtras = meta.temas.some((t) => Array.isArray(t.editais) && !t.editais.includes("inb_2026"));

  const visibleTemas = isInb
    ? meta.temas.filter((t) => !Array.isArray(t.editais) || t.editais.includes("inb_2026"))
    : meta.temas;

  for (const tema of visibleTemas) {
    const avail = filteredPool.filter((q) => q.tema_id === tema.id);
    const totalTema = basePool.filter((q) => q.tema_id === tema.id);
    const tStats = computeStats(totalTema, appState.userState);
    const isEmpty = avail.length === 0;

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `tema-card${isEmpty ? " disabled" : ""}`;
    btn.disabled = isEmpty;
    btn.dataset.temaId = String(tema.id);
    if (isEmpty) btn.setAttribute("aria-disabled", "true");

    const accText = tStats.answered
      ? `${tStats.answered}/${tStats.total} resp. · ${tStats.accuracyPct}% acerto`
      : totalTema.length === 0
        ? "Sem questões no filtro atual"
        : `0/${tStats.total} respondidas`;

    const badgeHtml = isEmpty
      ? `<span class="pill pill-disabled">0 disponíveis</span>`
      : `<span class="pill pill-accent">${avail.length} disp.</span>`;

    const temaTag =
      !isInb && hasExtras
        ? Array.isArray(tema.editais) && tema.editais.includes("inb_2026")
          ? `<span class="tema-edital-tag is-inb">INB</span>`
          : `<span class="tema-edital-tag is-extra">Extra</span>`
        : "";

    btn.innerHTML = `
      <div class="tema-card-left">
        <span class="tema-num">${tema.id}</span>
        <div class="tema-info">
          <div class="tema-name">${escapeHtml(tema.nome)}${temaTag}</div>
          <div class="tema-meta">${escapeHtml(accText)}</div>
        </div>
      </div>
      <div class="tema-card-right">${badgeHtml}</div>
    `;

    if (!isEmpty) {
      btn.addEventListener("click", () => {
        const qty = Math.min(appState.userState.prefs.temaBatchSize, avail.length);
        startSession(shuffle(avail).slice(0, qty), `${meta.nome} · Tema ${tema.id} (${qty})`, meta.id);
      });
    }
    container.appendChild(btn);
  }
}

function renderProvaSelect(filteredPool) {
  const query = ($("prova-search").value || "").trim().toLowerCase();
  const map = new Map();
  for (const q of filteredPool) {
    const key = `${q.banca ? `${q.banca} · ` : ""}${q.prova} (${q.ano || "s/a"})`;
    if (!map.has(key)) map.set(key, { label: key, ano: q.ano || 0, prova: q.prova, items: [] });
    map.get(key).items.push(q);
  }

  let provas = [...map.values()].sort((a, b) => b.ano - a.ano || a.label.localeCompare(b.label, "pt-BR"));
  if (query) {
    provas = provas.filter((p) => p.label.toLowerCase().includes(query));
  }

  const sel = $("prova-select");
  const prevVal = sel.value;
  sel.innerHTML = "";
  $("prova-count-label").textContent = `${provas.length} ${provas.length === 1 ? "prova" : "provas"}`;

  if (provas.length === 0) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "Nenhuma prova encontrada";
    sel.appendChild(opt);
    $("btn-start-prova").disabled = true;
    return;
  }

  for (const p of provas) {
    const opt = document.createElement("option");
    opt.value = p.label;
    opt.textContent = `${p.label} — ${p.items.length} ${p.items.length === 1 ? "questão" : "questões"}`;
    sel.appendChild(opt);
  }

  if (prevVal && provas.some((p) => p.label === prevVal)) sel.value = prevVal;
  $("btn-start-prova").disabled = false;
  appState.provaMap = map;
}

/* ==================== SIMULADO OFICIAL INB ==================== */

async function startOfficialSimulado() {
  $("loading-message").textContent = "Montando Simulado Oficial INB...";
  showView("view-loading");
  try {
    await Promise.all(appState.materiasConfig.materias.map((m) => fetchMateriaData(m.id)));
  } catch (err) {
    $("error-message").textContent = String(err?.message || err);
    showView("view-error");
    return;
  }

  const picked = [];
  const countsLabel = [];
  for (const m of appState.materiasConfig.materias) {
    const qs = (appState.materiaCache.get(m.id)?.questoes || []).filter((q) =>
      matchesEdital(q, "inb_2026")
    );
    if (qs.length === 0) continue;
    const take = Math.min(m.questoes_prova, qs.length);
    // Prioriza nao respondidas e FGV dentro do sorteio
    const unans = qs.filter((q) => !appState.userState.answers[q.id]);
    const pool = unans.length >= take ? unans : qs;
    picked.push(...shuffle(pool).slice(0, take));
    countsLabel.push(`${take} ${m.short_label}`);
  }

  if (picked.length === 0) {
    showView("view-home");
    showToast("Nenhuma questão disponível para o simulado.");
    return;
  }
  startSession(picked, `Simulado Oficial INB (${countsLabel.join(" + ")})`, "simulado_oficial");
}

/* ==================== QUIZ ==================== */

function startSession(questionsList, modeLabel, materiaId) {
  if (!questionsList || questionsList.length === 0) {
    showToast("Nenhuma questão disponível para esta seleção.");
    return;
  }
  appState.session = {
    editalModel: materiaId === "simulado_oficial" ? "inb_2026" : appState.userState.prefs.editalModel,
    materiaId,
    modeLabel,
    questions: questionsList,
    index: 0,
    results: [],
    selected: null,
    confidence: null,
    eliminated: new Set(),
    confirmed: false,
  };
  renderQuestion();
  showView("view-quiz");
}

function renderQuestion() {
  const s = appState.session;
  const q = s.questions[s.index];
  const total = s.questions.length;
  const isCE = q.tipo_questao === "certo_errado";

  s.selected = null;
  s.confidence = null;
  s.eliminated = new Set();
  s.confirmed = false;

  const matMeta = getMateriaMeta(q.materia || "portugues");
  $("quiz-counter").textContent = `Q ${s.index + 1}/${total}`;
  $("quiz-progress-fill").style.width = `${Math.round(((s.index + 1) / total) * 100)}%`;
  $("quiz-tema-pill").textContent = `${matMeta.short_label} · T${q.tema_id}`;
  $("quiz-source").textContent = `${q.prova} · ${q.ano || "s/a"}${q.numero_original ? ` · Q${q.numero_original}` : ""}`;
  $("quiz-banca-badge").textContent = q.banca || "FGV";
  $("quiz-id-badge").textContent = q.id;
  $("quiz-underline-badge").classList.toggle("hidden", !q.sublinhado_recuperado);

  // Texto-Base Drawer
  const drawer = $("texto-base-drawer");
  const tb = q.texto_base_id ? appState.allTextosBase?.[q.texto_base_id] : null;
  if (tb) {
    drawer.open = false;
    drawer.classList.remove("hidden");
    $("texto-base-title").textContent = tb.titulo ? `Texto-Base: ${tb.titulo}` : `Texto-Base (${q.texto_base_id})`;
    $("texto-base-content").innerHTML = renderRichText(tb.conteudo);
    $("texto-base-source").textContent = tb.fonte ? `Fonte: ${tb.fonte}` : "";
    $("texto-base-source").classList.toggle("hidden", !tb.fonte);
  } else {
    drawer.classList.add("hidden");
  }

  $("quiz-enunciado").innerHTML = renderRichText(q.enunciado);

  // Alternativas (dinamico: C/E ou A-D / A-E)
  const altWrap = $("quiz-alternativas");
  altWrap.innerHTML = "";
  altWrap.classList.toggle("is-ce", isCE);

  const items = isCE
    ? [
        { key: "C", label: "Certo" },
        { key: "E", label: "Errado" },
      ]
    : Object.keys(q.alternativas)
        .sort()
        .map((k) => ({ key: k, label: q.alternativas[k] }));

  for (const it of items) {
    const row = document.createElement("div");
    row.className = "alt-item";
    row.dataset.letter = it.key;

    const selectBtn = document.createElement("button");
    selectBtn.type = "button";
    selectBtn.className = "alt-select-btn";
    selectBtn.setAttribute("role", "radio");
    selectBtn.setAttribute("aria-checked", "false");
    selectBtn.innerHTML = `
      <span class="alt-letter">${it.key}</span>
      <span class="alt-text">${isCE ? escapeHtml(it.label) : renderRichText(it.label)}</span>
    `;
    selectBtn.addEventListener("click", () => handleSelectAlt(it.key));
    row.appendChild(selectBtn);

    if (!isCE) {
      const strikeBtn = document.createElement("button");
      strikeBtn.type = "button";
      strikeBtn.className = "alt-strike-btn";
      strikeBtn.setAttribute("aria-label", `Riscar alternativa ${it.key}`);
      strikeBtn.title = `Riscar alternativa ${it.key}`;
      strikeBtn.textContent = "✕";
      strikeBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        handleToggleEliminate(it.key);
      });
      row.appendChild(strikeBtn);
    }

    altWrap.appendChild(row);
  }

  document.querySelectorAll(".conf-btn").forEach((btn) => {
    btn.classList.remove("active");
    btn.disabled = false;
  });
  const noteInput = $("quiz-note-input");
  noteInput.value = "";
  noteInput.disabled = false;

  $("quiz-feedback").classList.add("hidden");
  $("btn-confirm-answer").classList.remove("hidden");
  $("btn-confirm-answer").disabled = true;
  $("btn-next-question").classList.add("hidden");
  $("btn-next-question").textContent =
    s.index === total - 1 ? "Ver Resumo e Autópsia →" : "Próxima Questão →";

  window.scrollTo({ top: 0, behavior: "instant" });
}

function handleSelectAlt(letter) {
  const s = appState.session;
  if (!s || s.confirmed) return;
  if (s.eliminated.has(letter)) s.eliminated.delete(letter);
  s.selected = letter;
  syncQuizUi();
}

function handleToggleEliminate(letter) {
  const s = appState.session;
  if (!s || s.confirmed) return;
  if (s.eliminated.has(letter)) {
    s.eliminated.delete(letter);
  } else {
    s.eliminated.add(letter);
    if (s.selected === letter) s.selected = null;
  }
  syncQuizUi();
}

function handleSelectConfidence(conf) {
  const s = appState.session;
  if (!s || s.confirmed) return;
  s.confidence = conf;
  syncQuizUi();
}

function syncQuizUi() {
  const s = appState.session;
  document.querySelectorAll(".alt-item").forEach((row) => {
    const letter = row.dataset.letter;
    const isSel = s.selected === letter;
    const isElim = s.eliminated.has(letter);
    row.classList.toggle("selected", isSel);
    row.classList.toggle("eliminated", isElim);
    row.querySelector(".alt-select-btn").setAttribute("aria-checked", String(isSel));
    const sb = row.querySelector(".alt-strike-btn");
    if (sb) sb.classList.toggle("active", isElim);
  });

  document.querySelectorAll(".conf-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.conf === s.confidence);
  });

  $("btn-confirm-answer").disabled = !(s.selected && s.confidence);
}

function handleConfirmAnswer() {
  const s = appState.session;
  if (!s || s.confirmed || !s.selected || !s.confidence) return;

  const q = s.questions[s.index];
  const note = $("quiz-note-input").value.trim();
  const { correct, isFalseHit } = recordAnswer(appState.userState, q, s.selected, s.confidence, note);
  s.confirmed = true;

  s.results.push({
    question: q,
    selected: s.selected,
    confidence: s.confidence,
    correct,
    isFalseHit,
    note,
  });

  document.querySelectorAll(".alt-item").forEach((row) => {
    const letter = row.dataset.letter;
    row.classList.remove("selected");
    row.querySelector(".alt-select-btn").disabled = true;
    const sb = row.querySelector(".alt-strike-btn");
    if (sb) sb.disabled = true;
    if (letter === q.gabarito) row.classList.add("correct");
    else if (letter === s.selected && !correct) row.classList.add("wrong");
  });
  document.querySelectorAll(".conf-btn").forEach((btn) => {
    btn.disabled = true;
  });
  $("quiz-note-input").disabled = true;

  const gabLabel = q.tipo_questao === "certo_errado" ? (q.gabarito === "C" ? "Certo" : "Errado") : q.gabarito;
  const selLabel = q.tipo_questao === "certo_errado" ? (s.selected === "C" ? "Certo" : "Errado") : s.selected;

  const banner = $("feedback-banner");
  banner.classList.remove("is-real-hit", "is-false-hit", "is-error");
  if (correct && !isFalseHit) {
    banner.classList.add("is-real-hit");
    banner.textContent = `✓ Acerto com Certeza [C]! Gabarito: ${gabLabel}.`;
  } else if (isFalseHit) {
    banner.classList.add("is-false-hit");
    banner.textContent = `⚠ Falso Acerto (${s.confidence === "D" ? "Dúvida" : "Chute"})! Gabarito: ${gabLabel}. Incluída na autópsia.`;
  } else {
    banner.classList.add("is-error");
    banner.textContent = `✕ Erro. Você marcou ${selLabel}; gabarito: ${gabLabel}. Incluída na autópsia.`;
  }

  const comWrap = $("feedback-comment-wrap");
  if (q.comentario && q.comentario.trim()) {
    $("feedback-comment").innerHTML = renderRichText(q.comentario);
    comWrap.classList.remove("hidden");
  } else {
    comWrap.classList.add("hidden");
  }

  $("quiz-feedback").classList.remove("hidden");
  $("btn-confirm-answer").classList.add("hidden");
  $("btn-next-question").classList.remove("hidden");
  $("quiz-feedback").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function handleNextQuestion() {
  const s = appState.session;
  if (!s) return;
  if (s.index < s.questions.length - 1) {
    s.index += 1;
    renderQuestion();
  } else {
    renderSummary();
    showView("view-summary");
  }
}

/* ==================== SUMMARY ==================== */

function renderSummary() {
  const s = appState.session;
  const entries = s.results;
  const total = entries.length;
  const realHits = entries.filter((r) => r.correct && r.confidence === "C").length;
  const falseHits = entries.filter((r) => r.correct && (r.confidence === "D" || r.confidence === "X")).length;
  const errors = entries.filter((r) => !r.correct).length;
  const rawPct = total ? Math.round(((realHits + falseHits) / total) * 100) : 0;
  const masteryPct = total ? Math.round((realHits / total) * 100) : 0;
  const autopsyCount = falseHits + errors;

  $("summary-mode-label").textContent = s.modeLabel;
  $("sum-real-hits").textContent = String(realHits);
  $("sum-false-hits").textContent = String(falseHits);
  $("sum-errors").textContent = String(errors);
  $("sum-mastery").textContent = `${masteryPct}%`;
  $("sum-raw-accuracy").textContent = `bruto: ${rawPct}%`;
  $("sum-autopsy-count").textContent = `${autopsyCount} ${autopsyCount === 1 ? "item" : "itens"}`;

  // Painel de Nota Ponderada Oficial INB
  let officialScore = null;
  const offCard = $("official-score-card");
  if (s.materiaId === "simulado_oficial") {
    officialScore = computeOfficialScore(entries, appState.materiasConfig);
    offCard.classList.remove("hidden");
    $("official-pts").textContent = String(officialScore.totalPts);
    $("official-pts-max").textContent = `/${officialScore.maxPossibleTotal} pts`;
    $("official-score-sub").textContent = officialScore.isFullOfficial
      ? "Nota oficial completa do Edital INB 01/2026"
      : `Projeção proporcional (/150): ${officialScore.projectedTotal} pts`;

    const pill = $("official-status-pill");
    pill.className = `pill ${officialScore.approved ? "pill-green" : "pill-red"}`;
    pill.textContent = officialScore.approved ? "APROVADO" : "ELIMINADO";

    $("official-criteria-list").innerHTML = [
      {
        label: "Não zerar nenhuma disciplina",
        pass: officialScore.passNoZero,
        val: officialScore.passNoZero ? "OK" : `Zero: ${officialScore.zeroed.join(", ")}`,
      },
      {
        label: "Módulo II (Geologia) ≥ 45 pts",
        pass: officialScore.passMod2,
        val: officialScore.isFullOfficial ? `${officialScore.mod2Pts}/90 pts` : `proj. ${officialScore.projectedMod2}/90`,
      },
      {
        label: "Nota Total ≥ 75 pts",
        pass: officialScore.passTotal,
        val: officialScore.isFullOfficial ? `${officialScore.totalPts}/150 pts` : `proj. ${officialScore.projectedTotal}/150`,
      },
    ]
      .map(
        (c) => `<div class="criteria-item ${c.pass ? "pass" : "fail"}"><span>${c.pass ? "✓" : "✕"} ${escapeHtml(c.label)}</span><strong>${escapeHtml(c.val)}</strong></div>`
      )
      .join("");

    $("official-breakdown-list").innerHTML = officialScore.byMat
      .map(
        (b) => `<div class="breakdown-row"><span><strong>${escapeHtml(b.nome)}</strong> (peso ${b.peso})</span><span>${b.hits}/${b.total} · <strong>${b.pts}/${b.maxPossiblePts} pts</strong></span></div>`
      )
      .join("");
  } else {
    offCard.classList.add("hidden");
  }

  // Resumo por tema
  const byTema = new Map();
  for (const r of entries) {
    const q = r.question;
    const key = `${q.materia}_${q.tema_id}`;
    if (!byTema.has(key)) {
      byTema.set(key, { mat: q.materia, id: q.tema_id, nome: q.tema_nome, real: 0, falso: 0, erro: 0 });
    }
    const row = byTema.get(key);
    if (r.correct && r.confidence === "C") row.real += 1;
    else if (r.correct) row.falso += 1;
    else row.erro += 1;
  }

  const list = $("summary-tema-list");
  list.innerHTML = "";
  for (const row of [...byTema.values()].sort((a, b) => a.mat.localeCompare(b.mat) || a.id - b.id)) {
    const prefix = s.materiaId === "simulado_oficial" ? `[${row.mat.toUpperCase()}] ` : "";
    const div = document.createElement("div");
    div.className = "tema-summary-row";
    div.innerHTML = `
      <span><strong>${escapeHtml(prefix)}${row.id}.</strong> ${escapeHtml(row.nome)}</span>
      <span class="tema-summary-chips">
        <span class="accent-green">C:${row.real}</span>
        <span class="accent-amber">D/X:${row.falso}</span>
        <span class="accent-red">E:${row.erro}</span>
      </span>
    `;
    list.appendChild(div);
  }

  const md = buildAutopsyMarkdown(s, appState.allTextosBase, officialScore);
  appState.currentMarkdown = md;
  $("md-preview-code").textContent = md;
  $("md-preview-details").open = false;
}

/* ==================== SETTINGS / BACKUP ==================== */

function openSettings() {
  const answers = Object.values(appState.userState.answers);
  const byMat = {};
  for (const a of answers) {
    const m = a.materia || "portugues";
    byMat[m] = (byMat[m] || 0) + 1;
  }
  const detail = Object.entries(byMat).map(([k, v]) => `${k}: ${v}`).join(" · ");
  $("settings-info").textContent =
    `${answers.length} ${answers.length === 1 ? "questão salva" : "questões salvas"}` +
    (detail ? ` (${detail})` : "") + ".";
  $("modal-settings").classList.remove("hidden");
}

function closeSettings() {
  $("modal-settings").classList.add("hidden");
}

/* ==================== BINDINGS ==================== */

function bindEvents() {
  $("btn-retry-load").addEventListener("click", initApp);
  $("btn-start-official").addEventListener("click", startOfficialSimulado);

  document.querySelectorAll("[data-edital]").forEach((btn) => {
    btn.addEventListener("click", () => {
      appState.userState.prefs.editalModel = btn.dataset.edital;
      saveState(appState.userState);
      renderHome();
    });
  });

  document.querySelectorAll("[data-period]").forEach((btn) => {
    btn.addEventListener("click", () => {
      appState.userState.prefs.period = btn.dataset.period;
      saveState(appState.userState);
      renderHome();
    });
  });
  document.querySelectorAll("[data-banca]").forEach((btn) => {
    btn.addEventListener("click", () => {
      appState.userState.prefs.banca = btn.dataset.banca;
      saveState(appState.userState);
      renderHome();
    });
  });
  document.querySelectorAll("[data-status]").forEach((btn) => {
    btn.addEventListener("click", () => {
      appState.userState.prefs.status = btn.dataset.status;
      saveState(appState.userState);
      renderHome();
    });
  });
  document.querySelectorAll("[data-qty]").forEach((btn) => {
    btn.addEventListener("click", () => {
      appState.userState.prefs.temaBatchSize = Number(btn.dataset.qty);
      saveState(appState.userState);
      renderHome();
    });
  });

  $("btn-start-simulado").addEventListener("click", () => {
    const meta = getMateriaMeta(appState.userState.prefs.activeMateria);
    const qs = appState.materiaCache.get(meta.id)?.questoes || [];
    const pool = filterQuestions(qs, appState.userState, meta);
    if (pool.length === 0) return;
    const qty = Math.min(10, pool.length);
    startSession(shuffle(pool).slice(0, qty), `${meta.nome} — Treino Rápido (${qty})`, meta.id);
  });

  $("prova-search").addEventListener("input", () => {
    const meta = getMateriaMeta(appState.userState.prefs.activeMateria);
    const qs = appState.materiaCache.get(meta.id)?.questoes || [];
    renderProvaSelect(filterQuestions(qs, appState.userState, meta));
  });
  $("btn-start-prova").addEventListener("click", () => {
    const label = $("prova-select").value;
    const entry = appState.provaMap?.get(label);
    if (!entry || entry.items.length === 0) return;
    const meta = getMateriaMeta(appState.userState.prefs.activeMateria);
    const ordered = [...entry.items].sort((a, b) => (a.numero_original || 999) - (b.numero_original || 999));
    startSession(ordered, `Prova: ${label}`, meta.id);
  });

  $("btn-exit-quiz").addEventListener("click", () => {
    const s = appState.session;
    if (s && s.results.length > 0 && s.results.length < s.questions.length) {
      if (!confirm("Sair desta bateria agora? As questões já confirmadas continuam salvas no histórico.")) return;
    }
    renderHome();
    showView("view-home");
  });

  document.querySelectorAll(".conf-btn").forEach((btn) => {
    btn.addEventListener("click", () => handleSelectConfidence(btn.dataset.conf));
  });
  $("btn-confirm-answer").addEventListener("click", handleConfirmAnswer);
  $("btn-next-question").addEventListener("click", handleNextQuestion);

  $("btn-copy-md").addEventListener("click", async () => {
    try {
      await copyMarkdown(appState.currentMarkdown);
      const btn = $("btn-copy-md");
      const old = btn.textContent;
      btn.textContent = "Copiado!";
      showToast("Markdown de autópsia copiado!");
      setTimeout(() => { btn.textContent = old; }, 1800);
    } catch (err) {
      showToast(String(err?.message || "Erro ao copiar"));
    }
  });
  $("btn-download-md").addEventListener("click", () => {
    const stamp = new Date().toISOString().slice(0, 10);
    const mat = appState.session?.materiaId || "geoquestoes";
    downloadTextFile(appState.currentMarkdown, `autopsia-${mat}-${stamp}.md`);
    showToast("Arquivo .md baixado!");
  });

  const goHome = () => {
    renderHome();
    showView("view-home");
  };
  $("btn-summary-home").addEventListener("click", goHome);
  $("btn-back-home").addEventListener("click", goHome);
  $("btn-new-battery").addEventListener("click", () => {
    if (appState.session?.materiaId === "simulado_oficial") {
      startOfficialSimulado();
      return;
    }
    const meta = getMateriaMeta(appState.userState.prefs.activeMateria);
    const qs = appState.materiaCache.get(meta.id)?.questoes || [];
    const pool = filterQuestions(qs, appState.userState, meta);
    if (pool.length === 0) {
      goHome();
      return;
    }
    const qty = Math.min(10, pool.length);
    startSession(shuffle(pool).slice(0, qty), `${meta.nome} — Treino Rápido (${qty})`, meta.id);
  });

  $("btn-open-settings").addEventListener("click", openSettings);
  $("btn-close-settings").addEventListener("click", closeSettings);
  $("modal-settings").addEventListener("click", (e) => {
    if (e.target === $("modal-settings")) closeSettings();
  });

  $("btn-export-backup").addEventListener("click", () => {
    const json = exportBackupJson(appState.userState);
    const stamp = new Date().toISOString().slice(0, 10);
    downloadTextFile(json, `geoquestoes-backup-${stamp}.json`, "application/json;charset=utf-8");
    showToast("Backup JSON exportado!");
  });

  $("input-import-backup").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const imported = importBackupJson(text, appState.userState);
      renderHome();
      openSettings();
      showToast(`Importadas ${imported} respostas!`);
    } catch (err) {
      showToast(String(err?.message || "Erro ao importar backup"));
    } finally {
      e.target.value = "";
    }
  });

  $("btn-reset-progress").addEventListener("click", () => {
    if (!confirm("Zerar todo o seu progresso salvo neste aparelho? Essa ação não pode ser desfeita.")) return;
    resetProgress(appState.userState);
    renderHome();
    openSettings();
    showToast("Progresso zerado.");
  });
}

function registerServiceWorker() {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("./sw.js").catch(() => {});
  }
}

bindEvents();
registerServiceWorker();
initApp();
