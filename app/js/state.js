/**
 * Gerenciamento de estado multi-materias e persistencia em localStorage.
 * MANTEM a chave original "fgv_pt_inb_progress_v1" para 100% de preservacao
 * do historico de Lingua Portuguesa ja salvo no celular do usuario.
 */

export const STORAGE_KEY = "fgv_pt_inb_progress_v1";

const DEFAULT_STATE = {
  version: 2,
  answers: {},
  prefs: {
    editalModel: "completo",
    activeMateria: "geologia",
    period: "all",
    status: "all",
    banca: "all",
    temaBatchSize: 10,
  },
};

export function matchesEdital(question, editalModel) {
  if (!editalModel || editalModel === "completo") return true;
  if (!Array.isArray(question.editais)) return true;
  return question.editais.includes(editalModel);
}

export function loadState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return structuredClone(DEFAULT_STATE);
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") return structuredClone(DEFAULT_STATE);
    const p = parsed.prefs || {};
    return {
      version: 2,
      answers: parsed.answers && typeof parsed.answers === "object" ? parsed.answers : {},
      prefs: {
        editalModel: ["completo", "inb_2026"].includes(p.editalModel) ? p.editalModel : "completo",
        activeMateria: ["geologia", "portugues", "normas", "ingles"].includes(p.activeMateria)
          ? p.activeMateria
          : "portugues",
        period: p.period === "2023-2025" || p.period === "all" ? p.period : "all",
        status: ["all", "unanswered", "review"].includes(p.status) ? p.status : "all",
        banca: p.banca === "FGV" || p.banca === "all" ? p.banca : "all",
        temaBatchSize: [5, 10, 15].includes(p.temaBatchSize) ? p.temaBatchSize : 10,
      },
    };
  } catch {
    return structuredClone(DEFAULT_STATE);
  }
}

export function saveState(state) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // Quota excedida ou modo privado restritivo
  }
}

export function recordAnswer(state, question, selected, confidence, note) {
  const correct = selected === question.gabarito;
  const isFalseHit = correct && (confidence === "D" || confidence === "X");
  const prev = state.answers[question.id];

  state.answers[question.id] = {
    id: question.id,
    hash: question.hash,
    materia: question.materia || "portugues",
    banca: question.banca || "FGV",
    tema_id: question.tema_id,
    ano: question.ano,
    attempts: (prev?.attempts || 0) + 1,
    correctCount: (prev?.correctCount || 0) + (correct ? 1 : 0),
    lastAnswer: selected,
    lastCorrect: correct,
    lastConfidence: confidence,
    lastNote: (note || "").trim(),
    needsReview: !correct || isFalseHit,
    updatedAt: new Date().toISOString(),
  };

  saveState(state);
  return { correct, isFalseHit };
}

export function filterQuestions(allQuestions, state, materiaMeta) {
  const { editalModel, period, status, banca } = state.prefs;
  return allQuestions.filter((q) => {
    if (!matchesEdital(q, editalModel)) return false;
    if (period === "2023-2025" && (q.ano == null || q.ano < 2023)) return false;
    if (materiaMeta?.tem_filtro_banca && banca === "FGV" && String(q.banca || "").toUpperCase() !== "FGV") {
      return false;
    }
    const rec = state.answers[q.id];
    if (status === "unanswered" && rec) return false;
    if (status === "review" && (!rec || !rec.needsReview)) return false;
    return true;
  });
}

export function computeStats(questions, state) {
  let answered = 0;
  let correct = 0;
  let realHits = 0;
  let falseHits = 0;

  for (const q of questions) {
    const rec = state.answers[q.id];
    if (!rec) continue;
    answered += 1;
    if (rec.lastCorrect) {
      correct += 1;
      if (rec.lastConfidence === "C") realHits += 1;
      else falseHits += 1;
    }
  }

  return {
    total: questions.length,
    answered,
    correct,
    realHits,
    falseHits,
    accuracyPct: answered ? Math.round((correct / answered) * 100) : null,
    masteryPct: answered ? Math.round((realHits / answered) * 100) : null,
  };
}

/**
 * Calcula a nota ponderada oficial INB 01/2026 (/150 pts) e criterios eliminatorios
 * para o modo Simulado Oficial INB.
 */
export function computeOfficialScore(results, materiasConfig) {
  const byMat = {};
  for (const m of materiasConfig.materias) {
    byMat[m.id] = {
      id: m.id,
      nome: m.nome,
      modulo: m.modulo,
      peso: m.peso,
      questoesProva: m.questoes_prova,
      maxPts: m.max_pts,
      total: 0,
      hits: 0,
      realHits: 0,
      pts: 0,
      maxPossiblePts: 0,
    };
  }
  for (const r of results) {
    const mid = r.question.materia || "portugues";
    const bucket = byMat[mid];
    if (!bucket) continue;
    bucket.total += 1;
    bucket.maxPossiblePts += bucket.peso;
    if (r.correct) {
      bucket.hits += 1;
      bucket.pts += bucket.peso;
      if (r.confidence === "C") bucket.realHits += 1;
    }
  }

  const activeMats = Object.values(byMat).filter((b) => b.total > 0);
  const totalPts = activeMats.reduce((s, b) => s + b.pts, 0);
  const maxPossibleTotal = activeMats.reduce((s, b) => s + b.maxPossiblePts, 0);
  const mod2Pts = activeMats.filter((b) => b.modulo === 2).reduce((s, b) => s + b.pts, 0);
  const mod2Max = activeMats.filter((b) => b.modulo === 2).reduce((s, b) => s + b.maxPossiblePts, 0);
  const zeroed = activeMats.filter((b) => b.hits === 0).map((b) => b.nome);

  // Criterios do edital (escala proporcional se bateria nao tiver as 60 completas)
  const scaleFactor = maxPossibleTotal > 0 ? 150 / maxPossibleTotal : 1;
  const projectedTotal = Math.round(totalPts * scaleFactor * 10) / 10;
  const projectedMod2 = mod2Max > 0 ? Math.round((mod2Pts / mod2Max) * 90 * 10) / 10 : 0;

  const isFullOfficial = maxPossibleTotal === 150;
  const passNoZero = zeroed.length === 0;
  const passMod2 = mod2Max > 0 ? (isFullOfficial ? mod2Pts >= 45 : projectedMod2 >= 45) : true;
  const passTotal = isFullOfficial ? totalPts >= 75 : projectedTotal >= 75;

  return {
    byMat: activeMats,
    totalPts,
    maxPossibleTotal,
    projectedTotal,
    mod2Pts,
    mod2Max,
    projectedMod2,
    zeroed,
    isFullOfficial,
    passNoZero,
    passMod2,
    passTotal,
    approved: passNoZero && passMod2 && passTotal,
  };
}

export function exportBackupJson(state) {
  const payload = {
    app: "geoquestoes",
    exportedAt: new Date().toISOString(),
    ...state,
  };
  return JSON.stringify(payload, null, 2);
}

export function importBackupJson(rawText, currentState) {
  const parsed = JSON.parse(rawText);
  if (!parsed || typeof parsed !== "object" || !parsed.answers || typeof parsed.answers !== "object") {
    throw new Error("Arquivo JSON inválido: campo 'answers' não encontrado.");
  }
  let imported = 0;
  const merged = { ...currentState.answers };
  for (const [qid, rec] of Object.entries(parsed.answers)) {
    if (!rec || typeof rec !== "object" || !rec.lastConfidence) continue;
    const existing = merged[qid];
    if (!existing || String(rec.updatedAt || "") >= String(existing.updatedAt || "")) {
      merged[qid] = rec;
      imported += 1;
    }
  }
  currentState.answers = merged;
  if (parsed.prefs && typeof parsed.prefs === "object") {
    if (["completo", "inb_2026"].includes(parsed.prefs.editalModel)) {
      currentState.prefs.editalModel = parsed.prefs.editalModel;
    }
    if (["geologia", "portugues", "normas", "ingles"].includes(parsed.prefs.activeMateria)) {
      currentState.prefs.activeMateria = parsed.prefs.activeMateria;
    }
    if (parsed.prefs.period === "all" || parsed.prefs.period === "2023-2025") {
      currentState.prefs.period = parsed.prefs.period;
    }
    if (["all", "unanswered", "review"].includes(parsed.prefs.status)) {
      currentState.prefs.status = parsed.prefs.status;
    }
    if (parsed.prefs.banca === "FGV" || parsed.prefs.banca === "all") {
      currentState.prefs.banca = parsed.prefs.banca;
    }
    if ([5, 10, 15].includes(parsed.prefs.temaBatchSize)) {
      currentState.prefs.temaBatchSize = parsed.prefs.temaBatchSize;
    }
  }
  saveState(currentState);
  return imported;
}

export function resetProgress(state) {
  state.answers = {};
  saveState(state);
}
