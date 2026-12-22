/**
 * Parser Node.js para os 23 arquivos TypeScript unicos em raw_geology/.
 * Ignora duplicata exata (Structural_geo.txt) e tabela resumo sem alternativas (tectonics_q.txt).
 * NAO modifica nem apaga nenhum arquivo de raw_geology/.
 *
 * Uso: node scripts/parse_raw_geology.mjs --output <caminho.json>
 */

import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";

const DIR = "raw_geology";
const SKIP_FILES = new Set(["Structural_geo.txt", "tectonics_q.txt"]);

const outArgIdx = process.argv.indexOf("--output");
const OUT_PATH = outArgIdx !== -1 ? process.argv[outArgIdx + 1] : "staging/geo_parsed.json";

function norm(s) {
  return String(s || "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

function makeHash(text) {
  return crypto.createHash("sha1").update(norm(text).slice(0, 100)).digest("hex").slice(0, 16);
}

function slugify(s) {
  return norm(s).replace(/\s+/g, "_").toUpperCase().slice(0, 16) || "OUTRA";
}

function parseBanca(src) {
  const s = String(src || "").toUpperCase();
  const known = [
    ["FGV", /\bFGV\b/],
    ["CEBRASPE", /\b(CEBRASPE|CESPE)\b/],
    ["CESGRANRIO", /\bCESGRANRIO\b/],
    ["FCC", /\bFCC\b/],
    ["VUNESP", /\bVUNESP\b/],
    ["QUADRIX", /\bQUADRIX\b/],
    ["IBFC", /\bIBFC\b/],
    ["AOCP", /\b(INSTITUTO\s+)?AOCP\b/],
    ["IDECAN", /\bIDECAN\b/],
    ["IADES", /\bIADES\b/],
    ["FUNDATEC", /\bFUNDATEC\b/],
    ["CONSULPLAN", /\bCONSULPLAN\b/],
    ["FUNDEP", /\bFUNDEP\b/],
    ["NC-UFPR", /\b(NC-UFPR|UFPR)\b/],
    ["FEPESE", /\bFEPESE\b/],
    ["FUNCAB", /\bFUNCAB\b/],
    ["ESAF", /\bESAF\b/],
    ["COMPERVE", /\bCOMPERVE\b/],
    ["IGEDUC", /\bIGEDUC\b/],
    ["FADESP", /\bFADESP\b/],
    ["CETRO", /\bCETRO\b/],
    ["MS CONCURSOS", /\bMS\s+CONCURSOS\b/],
    ["UNESP", /\bUNESP\b/],
    ["FURJ", /\bFURJ\b/],
    ["IBADE", /\bIBADE\b/],
    ["CEPUERJ", /\bCEPUERJ\b/],
    ["FUMARC", /\bFUMARC\b/],
    ["UFMT", /\bUFMT\b/],
    ["MOVENS", /\bMOVENS\b/],
    ["EXATUS", /\bEXATUS\b/],
    ["CONSESP", /\bCONSESP\b/],
    ["SHDIAS", /\bSHDIAS\b/],
  ];
  for (const [name, re] of known) if (re.test(s)) return name;
  const m = s.match(/^\(?([A-ZÀ-ÿ0-9._\s-]{2,18}?)\s*[\/\-–]/);
  if (m && !/^(PREF|PROVA|CONCURSO|QUEST|BANCA|ANO|NAO|NÃO)/i.test(m[1].trim())) {
    return m[1].trim();
  }
  return "Não informada";
}

function parseYear(src) {
  const ms = String(src || "").match(/\b(199\d|200\d|201\d|202\d)\b/g);
  return ms ? Number(ms[ms.length - 1]) : null;
}

function cleanProva(src, banca, year) {
  let p = String(src || "").replace(/^\(|\)$/g, "").trim();
  if (banca && banca !== "Não informada") {
    p = p.replace(new RegExp(`\\b${banca}\\b`, "i"), "");
  }
  p = p.replace(/\b(CESPE|CEBRASPE)\b/i, "");
  if (year) p = p.replace(new RegExp(`\\b${year}\\b`), "");
  p = p.replace(/^[\s\/\-–,:]+|[\s\/\-–,:]+$/g, "").replace(/\s*\/\s*|\s+–\s+/g, " - ").replace(/\s+/g, " ").trim();
  return p || banca || "Geologia";
}

// Referencias a figuras/imagens/mapas/laminas/estereogramas ausentes
const IMG_ABSENT_RE = new RegExp(
  [
    "\\[\\s*QUEST[AÃ]O\\s+ACOMPANHADA\\s+DE\\s+IMAGEM",
    "\\b(?:figura|imagem|foto|fotografia|ilustra[cç][aã]o|prancha|l[aâ]mina|mapa|planta|carta|perfil|se[cç][aã]o\\s+geol[oó]gica|corte|gr[aá]fico|diagrama|esquema|estereograma|histograma|quadro|tabela)\\s+(?:acima|abaixo|a\\s+seguir|apresentad[ao]|ao\\s+lado|mostrad[ao]|reproduzid[ao]|fornecid[ao]|ilustrad[ao])\\b",
    "\\b(?:na|da|a|esta|essa|observe\\s+a|analise\\s+a|considere\\s+a)\\s+(?:figura|imagem|l[aâ]mina|foto|fotografia|ilustra[cç][aã]o)\\b",
    "\\b(?:no|do)\\s+(?:estereograma|diagrama\\s+de\\s+rose|sismograma|perfil\\s+abaixo|perfil\\s+acima|mapa\\s+acima|mapa\\s+abaixo|gr[aá]fico\\s+acima|gr[aá]fico\\s+abaixo)\\b",
    "\\bfigura\\s+\\d+\\b",
    "\\bimagem\\s+\\d+\\b",
    "\\banalise\\s+os?\\s+(?:dados\\s+)?(?:do\\s+quadro|da\\s+tabela|do\\s+gr[aá]fico|da\\s+figura)\\b",
    "\\bacerca\\s+dos\\s+dados\\s+apresentados\\b",
    "\\bcom\\s+base\\s+na\\s+(?:figura|imagem|tabela|l[aâ]mina|carta|se[cç][aã]o|ilustra[cç][aã]o)\\b",
  ].join("|"),
  "i"
);

function parseOptionsAndAnswer(rawOpts, rawAns) {
  const opts = Array.isArray(rawOpts) ? rawOpts.map((o) => String(o ?? "").trim()).filter(Boolean) : [];
  const ans = String(rawAns ?? "").trim();
  if (!ans) return { ok: false, reason: "sem_gabarito" };

  // Certo/Errado
  if (opts.length === 2 && opts.some((o) => /^(corret[ao]|cert[ao]|verdadeir[ao])$/i.test(o))) {
    if (/^(corret[ao]|cert[ao]|verdadeir[ao]|c)$/i.test(ans)) {
      return { ok: true, tipo: "certo_errado", alternativas: { C: "Certo", E: "Errado" }, gabarito: "C" };
    }
    if (/^(incorret[ao]|errad[ao]|fals[ao]|e)$/i.test(ans)) {
      return { ok: true, tipo: "certo_errado", alternativas: { C: "Certo", E: "Errado" }, gabarito: "E" };
    }
    return { ok: false, reason: "gabarito_ce_invalido" };
  }

  // Multipla escolha (4 ou 5 opcoes)
  if (opts.length < 4 || opts.length > 5) {
    return { ok: false, reason: `num_opcoes_invalido_${opts.length}` };
  }
  const letters = ["A", "B", "C", "D", "E"];
  const alternativas = {};
  let exactAnsIdx = -1;

  for (let i = 0; i < opts.length; i++) {
    const raw = opts[i];
    if (raw === ans) exactAnsIdx = i;
    const cleaned = raw.replace(/^\s*(?:\(([A-Ea-e])\)|([A-Ea-e])\)|([A-Ea-e])\.|\*\*([A-Ea-e])\*\*)\s*/, "").trim();
    if (!cleaned) return { ok: false, reason: "alternativa_vazia" };
    alternativas[letters[i]] = cleaned;
  }

  let gab = null;
  const mLet = ans.match(/^(?:letra\s+|alternativa\s+|op[cç][aã]o\s+)?\(?([A-Ea-e])\)?\.?$/i);
  if (mLet) {
    gab = mLet[1].toUpperCase();
  } else if (exactAnsIdx !== -1) {
    gab = letters[exactAnsIdx];
  } else {
    const ansClean = norm(ans);
    for (let i = 0; i < opts.length; i++) {
      if (norm(alternativas[letters[i]]) === ansClean || norm(opts[i]) === ansClean) {
        gab = letters[i];
        break;
      }
    }
  }

  if (!gab || !(gab in alternativas)) {
    return { ok: false, reason: "gabarito_nao_mapeado" };
  }
  return { ok: true, tipo: "multipla_escolha", alternativas, gabarito: gab };
}

const files = fs.readdirSync(DIR).sort((a, b) => a.localeCompare(b));
const rawItems = [];
const discards = {};
const discardLog = [];
const disc = (reason, file, id, sample = "") => {
  discards[reason] = (discards[reason] || 0) + 1;
  discardLog.push(`[${reason}] ${file}#${id} | ${String(sample).replace(/\s+/g, " ").slice(0, 120)}`);
};

for (const fn of files) {
  if (SKIP_FILES.has(fn)) {
    discards[`arquivo_ignorado_${fn}`] = 1;
    continue;
  }
  const raw = fs.readFileSync(path.join(DIR, fn), "utf8");
  if (!raw.includes("export const")) continue;

  let code = raw.replace(/^\s*import\s+.*?;\s*$/gm, "");
  code = code.replace(/export\s+const\s+\w+\s*(?::\s*[\w<>\[\]]+)?\s*=/, "return ");
  const obj = new Function(code)();

  for (const st of obj.subtopics || []) {
    for (const q of st.questions || []) {
      const text = String(q.text || "").trim();
      if (text.length < 15) {
        disc("enunciado_curto", fn, q.id, text);
        continue;
      }
      const parsed = parseOptionsAndAnswer(q.options, q.answer);
      if (!parsed.ok) {
        disc(parsed.reason, fn, q.id, q.answer);
        continue;
      }
      const blob = text + " " + Object.values(parsed.alternativas).join(" ");
      if (IMG_ABSENT_RE.test(blob)) {
        disc("imagem_ou_figura_ausente", fn, q.id, text);
        continue;
      }
      const banca = parseBanca(q.source);
      const year = parseYear(q.source);
      const prova = cleanProva(q.source, banca, year);
      const h = makeHash(text);

      rawItems.push({
        hash: h,
        banca,
        prova,
        ano: year,
        nivel: "superior",
        numero_original: Number.isFinite(Number(q.id)) ? Number(q.id) : null,
        tipo_questao: parsed.tipo,
        enunciado: text,
        alternativas: parsed.alternativas,
        gabarito: parsed.gabarito,
        gabarito_status: "definitivo",
        comentario: String(q.explanation || "").trim(),
        subject_origem: String(obj.name || ""),
        subtopic_origem: String(st.name || ""),
        arquivo_origem: fn,
      });
    }
  }
}

// Deduplicacao inteligente por hash (prioriza FGV, multipla escolha, ano recente, comentario)
const bestByHash = new Map();
let dupCount = 0;
function score(x) {
  return (x.banca === "FGV" ? 10 : 0) + (x.comentario ? 5 : 0) + (x.ano || 0) / 10000 + (x.tipo_questao === "multipla_escolha" ? 1 : 0);
}
for (const q of rawItems) {
  if (bestByHash.has(q.hash)) {
    dupCount++;
    if (score(q) > score(bestByHash.get(q.hash))) {
      bestByHash.set(q.hash, q);
    }
  } else {
    bestByHash.set(q.hash, q);
  }
}
discards.duplicatas_hash = dupCount;

const unique = [...bestByHash.values()].sort((a, b) => {
  const fgvDiff = (b.banca === "FGV" ? 1 : 0) - (a.banca === "FGV" ? 1 : 0);
  if (fgvDiff) return fgvDiff;
  return (b.ano || 0) - (a.ano || 0) || a.arquivo_origem.localeCompare(b.arquivo_origem) || a.hash.localeCompare(b.hash);
});

const seqByPrefix = {};
for (const q of unique) {
  const y = q.ano || "SA";
  const prefix = `GEO_${slugify(q.banca)}_${y}`;
  seqByPrefix[prefix] = (seqByPrefix[prefix] || 0) + 1;
  q.id = `${prefix}_Q${String(seqByPrefix[prefix]).padStart(3, "0")}`;
}

fs.mkdirSync(path.dirname(path.resolve(OUT_PATH)), { recursive: true });
fs.writeFileSync(
  OUT_PATH,
  JSON.stringify({ total_unicas: unique.length, descartes: discards, questoes: unique }, null, 2),
  "utf8"
);
fs.mkdirSync("staging", { recursive: true });
fs.writeFileSync("staging/geologia_descartes.log", discardLog.join("\n") + "\n", "utf8");

console.log(`=== PARSE RAW_GEOLOGY CONCLUIDO -> ${OUT_PATH} ===`);
console.log(`Bruto validas: ${rawItems.length} | Unicas por hash: ${unique.length}`);
console.log("Descartes:", discards);
const byTipo = {};
const byBanca = {};
for (const q of unique) {
  byTipo[q.tipo_questao] = (byTipo[q.tipo_questao] || 0) + 1;
  byBanca[q.banca] = (byBanca[q.banca] || 0) + 1;
}
console.log("Por tipo_questao:", byTipo);
console.log("FGV unicas:", byBanca.FGV || 0);
console.log("Top 8 bancas:", Object.entries(byBanca).sort((a, b) => b[1] - a[1]).slice(0, 8));
