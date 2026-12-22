/**
 * Gerador do relatório Markdown (.md) para Autópsia de Erros (Multi-Matérias INB 2026).
 * - Exporta apenas ERROS e FALSOS ACERTOS (acertou com D ou X).
 * - Nunca repete o mesmo texto_base_id duas vezes na mesma bateria.
 * - Suporta multipla_escolha (A-D / A-E) e certo_errado (Certo / Errado).
 * - Adapta automaticamente a Instrucao para IA e o Checklist por materia!
 */

const CONF_LABELS = {
  C: "[C] Certeza",
  D: "[D] Dúvida",
  X: "[X] Chute",
};

const AUTOPSIA_POR_MATERIA = {
  portugues: {
    titulo: "Língua Portuguesa (FGV)",
    instrucao:
      "Classifique cada erro em um dos 4 baldes: (1) Interpretação/Inferência; (2) Regra Gramatical/Norma Culta; (3) Pegadinha FGV/Distrator; (4) Vocabulário/Semântica.",
    check1: "Qual foi a causa raiz? (Interpretação / Regra gramatical / Distração / Pegadinha FGV / Vocabulário)",
  },
  geologia: {
    titulo: "Geologia",
    instrucao:
      "Classifique cada erro em um dos 4 baldes: (1) Lacuna Conceitual; (2) Classificação/Fórmula/Escala; (3) Leitura/Pegadinha; (4) Legislação Mineral/Ambiental.",
    check1: "Qual foi a causa raiz? (1-Lacuna Conceitual / 2-Classificação-Fórmula-Escala / 3-Leitura-Pegadinha / 4-Legislação Mineral-Ambiental)",
  },
  normas: {
    titulo: "Conhecimentos de Normas",
    instrucao:
      "Classifique cada erro em um dos 4 baldes: (1) Lei Seca/Prazo; (2) Competência de Órgão/ANSN-CNEN; (3) Interpretação de Caso Prático FGV; (4) Conceito Técnico NR/Qualidade.",
    check1: "Qual foi a causa raiz? (1-Lei Seca-Prazo / 2-Competência ANSN-CNEN / 3-Caso Prático FGV / 4-Conceito Técnico NR-Qualidade)",
  },
  ingles: {
    titulo: "Língua Inglesa",
    instrucao:
      "Classifique cada erro em um dos 4 baldes: (1) Compreensão/Inferência; (2) Vocabulário Técnico/Falso Cognato; (3) Coesão/Referência; (4) Estrutura Técnica.",
    check1: "Qual foi a causa raiz? (1-Compreensão / 2-Vocabulário-Falso Cognato / 3-Coesão / 4-Estrutura Técnica)",
  },
};

function formatNow() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function quoteBlock(text) {
  return String(text || "")
    .split("\n")
    .map((line) => `> ${line}`)
    .join("\n");
}

function formatAnswerDisplay(q, key) {
  if (q.tipo_questao === "certo_errado") {
    return key === "C" ? "Certo (C)" : key === "E" ? "Errado (E)" : key;
  }
  return key;
}

export function buildAutopsyMarkdown(session, textosBaseMap = {}, officialScore = null) {
  const entries = session.results;
  const total = entries.length;
  const realHits = entries.filter((r) => r.correct && r.confidence === "C").length;
  const falseHits = entries.filter((r) => r.correct && (r.confidence === "D" || r.confidence === "X")).length;
  const errors = entries.filter((r) => !r.correct).length;
  const rawPct = total ? Math.round(((realHits + falseHits) / total) * 100) : 0;
  const masteryPct = total ? Math.round((realHits / total) * 100) : 0;

  const materiaKey = session.materiaId || entries[0]?.question?.materia || "portugues";
  const isMixed = materiaKey === "simulado_oficial";
  const isInbModel = isMixed || session.editalModel === "inb_2026";
  const contextLabel = isInbModel ? "INB 2026" : "GeoQuestões";
  const cfg = isMixed
    ? {
        titulo: "Simulado Oficial INB 2026 (Multi-Matérias)",
        instrucao:
          "Use os 4 baldes específicos indicados em cada questão (Geologia, Português, Normas ou Inglês) para diagnosticar a causa raiz de cada erro/falso acerto.",
      }
    : AUTOPSIA_POR_MATERIA[materiaKey] || AUTOPSIA_POR_MATERIA.portugues;

  const autopsyItems = entries.filter((r) => !r.correct || r.confidence === "D" || r.confidence === "X");

  // Resumo por tema (incluindo materia se for simulado misto)
  const byTema = new Map();
  for (const r of entries) {
    const q = r.question;
    const key = `${q.materia || materiaKey}_${q.tema_id}`;
    if (!byTema.has(key)) {
      byTema.set(key, {
        materia: q.materia || materiaKey,
        tema_id: q.tema_id,
        tema_nome: q.tema_nome,
        real: 0,
        falso: 0,
        erro: 0,
        total: 0,
      });
    }
    const row = byTema.get(key);
    row.total += 1;
    if (r.correct && r.confidence === "C") row.real += 1;
    else if (r.correct) row.falso += 1;
    else row.erro += 1;
  }

  const lines = [
    `# Autópsia de Erros — ${cfg.titulo}${isMixed ? "" : ` (${contextLabel})`}`,
    "",
    `- **Data:** ${formatNow()}`,
    `- **Modo:** ${session.modeLabel}`,
    `- **Total na bateria:** ${total} | **Acertos Reais [C]:** ${realHits} | **Falsos Acertos [D/X]:** ${falseHits} | **Erros:** ${errors}`,
    `- **% Acerto Bruto:** ${rawPct}% | **% Domínio Real [C]:** ${masteryPct}%`,
    `- **Itens exportados para autópsia (Erros + Falsos Acertos):** ${autopsyItems.length}`,
    `- **Instrução para IA:** ${cfg.instrucao}`,
  ];

  if (officialScore) {
    lines.push(
      `- **Nota Ponderada:** ${officialScore.totalPts}/${officialScore.maxPossibleTotal} pts` +
        (officialScore.isFullOfficial ? "" : ` (projeção /150: ${officialScore.projectedTotal} pts)`) +
        ` | **Status:** ${officialScore.approved ? "APROVADO nos critérios mínimos" : "REPROVADO em critério eliminatório"}`
    );
  }

  lines.push(
    "",
    "## Resumo por Tema (nesta bateria)",
    "| Tema | Acertos [C] | Falsos Acertos [D/X] | Erros | Total |",
    "| :--- | :---: | :---: | :---: | :---: |"
  );

  for (const row of [...byTema.values()].sort((a, b) => a.materia.localeCompare(b.materia) || a.tema_id - b.tema_id)) {
    const prefix = isMixed ? `[${row.materia.toUpperCase()}] ` : "";
    lines.push(`| ${prefix}${row.tema_id}. ${row.tema_nome} | ${row.real} | ${row.falso} | ${row.erro} | ${row.total} |`);
  }

  lines.push("", "---", "", "## Questões para Autópsia", "");

  if (autopsyItems.length === 0) {
    lines.push("Parabéns! **100% de domínio real [C]** nesta bateria — nenhuma questão pendente para autópsia.");
    return lines.join("\n");
  }

  const seenTextosBase = new Set();

  autopsyItems.forEach((item, idx) => {
    const q = item.question;
    const qMat = q.materia || materiaKey;
    const qCfg = AUTOPSIA_POR_MATERIA[qMat] || AUTOPSIA_POR_MATERIA.portugues;
    const tag = item.correct ? "FALSO ACERTO" : "ERRO";
    const subtemasStr = (q.subtemas || []).map((s) => `\`${s}\``).join(", ");
    const noteStr = item.note && item.note.trim() ? item.note.trim() : "*(não informado)*";
    const bancaLabel = q.banca ? `${q.banca} · ` : "";

    lines.push(`### ${idx + 1}. [${tag}] \`${q.id}\` — ${bancaLabel}${q.prova} (${q.ano || "s/a"})`);
    if (isMixed) lines.push(`- **Matéria:** ${qMat.toUpperCase()} | **Instrução IA:** ${qCfg.instrucao}`);
    lines.push(`- **Tema:** ${q.tema_id}. ${q.tema_nome}${subtemasStr ? ` (${subtemasStr})` : ""}`);
    lines.push(`- **Confiança:** ${CONF_LABELS[item.confidence] || item.confidence}`);
    lines.push(`- **Sua resposta:** **${formatAnswerDisplay(q, item.selected)}** | **Gabarito:** **${formatAnswerDisplay(q, q.gabarito)}**`);
    lines.push(`- **Meu raciocínio:** ${noteStr}`);
    lines.push("");

    if (q.texto_base_id) {
      lines.push(`#### Texto-Base (\`${q.texto_base_id}\`)`);
      if (seenTextosBase.has(q.texto_base_id)) {
        lines.push(`> *(Texto-Base já transcrito acima — ${q.texto_base_id})*`);
      } else {
        seenTextosBase.add(q.texto_base_id);
        const tb = textosBaseMap[q.texto_base_id];
        if (tb) {
          const parts = [];
          if (tb.titulo) parts.push(`**${tb.titulo}**`, "");
          parts.push(tb.conteudo || "");
          if (tb.fonte) parts.push("", `*Fonte: ${tb.fonte}*`);
          lines.push(quoteBlock(parts.join("\n")));
        } else {
          lines.push(`> *(Texto-Base ${q.texto_base_id} não encontrado no JSON)*`);
        }
      }
      lines.push("");
    }

    lines.push("#### Enunciado");
    lines.push(q.enunciado);
    lines.push("");

    lines.push("#### Alternativas");
    if (q.tipo_questao === "certo_errado") {
      lines.push("- **Certo (C)**");
      lines.push("- **Errado (E)**");
    } else {
      for (const k of Object.keys(q.alternativas).sort()) {
        lines.push(`- **${k})** ${q.alternativas[k]}`);
      }
    }
    lines.push("");

    lines.push("#### Comentário da Fonte");
    lines.push(q.comentario && q.comentario.trim() ? quoteBlock(q.comentario.trim()) : "> *(sem comentário na fonte)*");
    lines.push("");

    lines.push("#### Checklist de Autópsia");
    lines.push(`- [ ] ${qCfg.check1}`);
    lines.push("- [ ] Qual distrator me atraiu e por que ele está errado?");
    lines.push("- [ ] Qual regra/padrão vou registrar para não errar novamente?");
    lines.push("");
  });

  return lines.join("\n").trimEnd() + "\n";
}

export async function copyMarkdown(md) {
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(md);
      return true;
    } catch {
      // Fallback abaixo
    }
  }
  const ta = document.createElement("textarea");
  ta.value = md;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.left = "-9999px";
  document.body.appendChild(ta);
  ta.select();
  const ok = document.execCommand("copy");
  document.body.removeChild(ta);
  if (!ok) throw new Error("Não foi possível copiar para a área de transferência.");
  return true;
}

export function downloadTextFile(content, filename, mime = "text/markdown;charset=utf-8") {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
