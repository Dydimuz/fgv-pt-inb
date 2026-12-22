"""Parser modular para os 15 arquivos raw_txt/q_PT_*.txt (layouts 1 a 7).

Extrai apenas questoes FGV explicitas, sanitiza vazamento de gabarito em negrito,
detecta questoes que precisam de recuperacao de sublinhado, gera hash deterministico
(SHA-1 dos primeiros 100 chars normalizados do enunciado) e deduplica pelo maior
score de qualidade.

Uso:
  py scripts/parse_raw_txt.py --pilot --output <caminho.json>
  py scripts/parse_raw_txt.py --all --output <caminho.json>
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import unicodedata
from collections import Counter
from typing import Any

PILOT_FILES = ("q_PT_01.txt", "q_PT_08.txt", "q_PT_10.txt")

SUPERIOR_RE = re.compile(
    r"\b(auditor|analista|procurador|consultor|juiz|promotor|defensor|delegado|"
    r"especialista|engenheir\w*|m[eé]dic\w*|advogad\w*|contador\w*|economista|"
    r"administrador\w*|professor\w*|perit\w*|fiscal|oficial de justi[cç]a|"
    r"psic[oó]log\w*|enfermeir\w*|nutricionista|arquiteto|ge[oó]logo|"
    r"diplomata|gestor|superior)\b",
    re.I,
)
MEDIO_RE = re.compile(
    r"\b(t[eé]cnico|assistente|agente|auxiliar|escriv[aã]o|escritur[aá]rio|"
    r"soldado|guarda|recepcionista|recenseador|atendente|motorista|operador|"
    r"m[eé]dio|fundamental)\b",
    re.I,
)

# Referencias reais a midia visual ausente (evita falso positivo em "acento grafico",
# "sinal grafico", "linguagem figurada" ou "imagem" metaforica).
VISUAL_ABSENT_RE = re.compile(
    r"(\[\s*(?:o\s+)?(?:cartaz|tirinha|imagem|figura|charge|quadrinho|cartum|gr[aá]fico|foto)\s*\]|"
    r"\b(?:na|da|a|esta|essa|observe\s+a|observar\s+a)\s+(?:charge|tirinha|cartum|ilustra[cç][aã]o|fotografia|quadrinho)\b|"
    r"\bno\s+(?:cartaz|quadrinho|cartum|gr[aá]fico)\b|"
    r"\b(?:charge|tirinha|cartum)\s+(?:abaixo|acima|a seguir|apresentad[ao])\b|"
    r"\banalise\s+o\s+cartaz\b|"
    r"\b(?:na|da|a)\s+(?:imagem|figura)\s+(?:abaixo|acima|a seguir|central|ao lado)\b|"
    r"\bas\s+imagens\s+do\s+cartaz\b|"
    r"\bpersonagem-pai\s+na\s+charge\b|"
    r"\bpersonagem\s+[àa]\s+(?:direita|esquerda)\s+da\s+imagem\b|"
    r"\bhumor\s+da\s+tirinha\b)",
    re.I,
)

UNDERLINE_CUE_RE = re.compile(
    r"\b(sublinhad\w*|grifad\w*|em\s+destaque|destacad\w*)\b",
    re.I,
)

TRUNCATED_ALT_RE = re.compile(
    r"(n[aã]o\s+est[aã]o\s+dispon[ií]veis\s+na\s+fonte|"
    r"demais\s+alternativas\s+n[aã]o|"
    r"apenas\s+a\s+afirma[cç][aã]o\s+a\s+ser\s+julgada|"
    r"n[aã]o\s+apresenta\s+alternativas)",
    re.I,
)

ANULADA_RE = re.compile(r"\banulad[ao]\b", re.I)

# Hashes de questoes com artefato grave de OCR/colagem descartadas manualmente
# a8370ae92b4a89ba: FGV_2022_PC_AM_Q05 ("m senhor dos aneis versão estendiauseu")
OCR_BLOCKLIST_HASHES: set[str] = {"a8370ae92b4a89ba"}


def norm_text(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def make_hash(enunciado: str) -> str:
    base = norm_text(re.sub(r"</?u>|\*\*|\*", "", enunciado))[:100]
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:16]


def slugify(s: str) -> str:
    s = norm_text(s)
    s = re.sub(r"\s+", "_", s).strip("_")
    return s[:28] or "ORGAO"


def extract_year(s: str) -> int | None:
    years = re.findall(r"\b(199\d|200\d|201\d|202\d)\b", s)
    return int(years[-1]) if years else None


def clean_html_and_escapes(s: str) -> str:
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = s.replace("\\*", "*").replace("\\_", "_")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def clean_banca_meta(raw_header: str) -> tuple[str, int | None, str]:
    """Extrai (prova, ano, nivel) a partir do cabecalho bruto."""
    # Se houver "|" (Layout 3: "#### Questão 1. (FGV / Órgão / Ano) | FGV / Órgão"),
    # prefere a parte entre parenteses do header se ela tiver mais detalhes (como o ano).
    h = re.sub(r"^#{1,6}\s*", "", raw_header).strip()
    parts = [p.strip() for p in h.split("|")]
    best = h
    if len(parts) >= 2:
        p0, p1 = parts[0], parts[1]
        y0, y1 = extract_year(p0), extract_year(p1)
        if y0 and not y1:
            best = p0
        elif y1 and not y0:
            best = p1
        else:
            best = p0 if len(p0) >= len(p1) else p1

    # Extrai trecho entre parenteses se for formato "Questão 12. (FGV / ...)" ou "12. (FGV / ...)"
    m_paren = re.search(r"^(?:Quest[aã]o\s*)?\d*\.?\s*\((.+)\)\s*(?:adaptad\w*)?$", best, re.I)
    if m_paren:
        best = m_paren.group(1).strip()

    best = re.sub(r"\*+", "", best).strip()
    best = re.sub(r"^\((.*)\)$", r"\1", best).strip()
    best = re.sub(r"\badaptad[ao]\b", "", best, flags=re.I).strip(" -–/(),")
    best = re.sub(r"\s*\(\s*\)\s*", " ", best)

    ano = extract_year(best)

    # Nivel (verificar antes de limpar cargo)
    if SUPERIOR_RE.search(best):
        nivel = "superior"
    elif MEDIO_RE.search(best):
        nivel = "medio"
    else:
        nivel = "nao_informado"

    # Limpar FGV e ano para formar `prova`
    prova = re.sub(r"\bFGV\b", "", best, flags=re.I)
    if ano is not None:
        prova = re.sub(r"\b" + str(ano) + r"\b", "", prova)
    # Limpar separadores soltos
    segs = [re.sub(r"^[\s\-–/(),:]+|[\s\-–/(),:]+$", "", seg) for seg in re.split(r"\s*/\s*|\s+–\s+", prova)]
    segs = [seg for seg in segs if seg and seg.lower() not in ("questao", "questão")]
    # Remover duplicacao identica (ex: "TJ / TJ-RO")
    prova = " - ".join(segs) if segs else "FGV"
    prova = re.sub(r"\s+", " ", prova).strip(" -–/")
    return prova, ano, nivel


def extract_num_original(enun: str, header: str) -> tuple[int | None, str]:
    num: int | None = None
    m = re.match(r"^\s*\*\*(\d{1,3})\.\*\*\s*", enun)
    if m:
        num = int(m.group(1))
        enun = enun[m.end():].strip()
    else:
        m2 = re.match(r"^\s*(\d{1,3})\.\s+(?=[A-ZÀ-ÿ“\"(])", enun)
        if m2:
            num = int(m2.group(1))
            enun = enun[m2.end():].strip()
    if num is None:
        mh = re.search(r"Quest[aã]o\s+(\d{1,3})\b", header, re.I)
        if mh:
            num = int(mh.group(1))
    return num, enun


def find_monotonic_options(text: str) -> tuple[str, dict[str, str]] | None:
    """Separa enunciado e alternativas A-D ou A-E exigindo sequencia monotonica."""
    # Remover sub-cabecalho "**Alternativas...**" preservando ponto de corte
    alt_hdr = re.search(r"\n?\s*\*\*Alternativas[^*\n]*:?\*\*:?\s*", text, re.I)
    if alt_hdr:
        stem_part = text[:alt_hdr.start()].strip()
        opts_part = text[alt_hdr.end():].strip()
        res = _split_options_region(opts_part, allow_inline_start=True)
        if res is not None:
            _prefix, opts = res
            if _prefix.strip():
                stem_part = (stem_part + "\n" + _prefix.strip()).strip()
            return stem_part, opts

    # Caso geral: alternativas no mesmo bloco do enunciado
    res = _split_options_region(text, allow_inline_start=False)
    if res is not None:
        stem_part, opts = res
        return stem_part.strip(), opts
    return None


def _build_option_matches(text: str, style: str) -> list[tuple[int, int, str, bool]]:
    """Retorna lista de (start, end, letter_upper, marker_opened_bold)."""
    matches: list[tuple[int, int, str, bool]] = []
    if style == "paren_both":
        # **(A)** ou (A) no inicio de linha ou apos espaco/pontuacao
        pat = re.compile(r"(?:(?<=^)|(?<=[\n \t.;:?!]))(\*\*)?\(([A-Ea-e])\)(\*\*)?(?:[ \t]+|(?=[“\"'A-ZÀ-ÿ]))")
        for m in pat.finditer(text):
            opened = bool(m.group(1)) and not bool(m.group(3))
            matches.append((m.start(), m.end(), m.group(2).upper(), opened))
    elif style == "paren_right":
        # **A)** ou A) ou **A) texto** (inclui A)“texto sem espaco)
        pat = re.compile(r"(?:(?<=^)|(?<=[\n \t.;:?!]))(\*\*)?([A-Ea-e])\)(\*\*)?(?:[ \t]+|(?=[“\"']))")
        for m in pat.finditer(text):
            opened = bool(m.group(1)) and not bool(m.group(3))
            matches.append((m.start(), m.end(), m.group(2).upper(), opened))
    elif style == "bold_letter":
        # **A** texto  **B** texto (sem parenteses, usado em q_PT_14 e q_PT_15)
        pat = re.compile(r"(?:(?<=^)|(?<=[\n \t.;:?!]))\*\*([A-E])\*\*[ \t]+")
        for m in pat.finditer(text):
            matches.append((m.start(), m.end(), m.group(1).upper(), False))
    elif style == "line_letter":
        # Alternativa em linha propria: "A texto" ou "A. texto"
        pat = re.compile(r"(?m)^[ \t]*(\*\*)?([A-E])\.\s+")
        for m in pat.finditer(text):
            opened = bool(m.group(1))
            matches.append((m.start(), m.end(), m.group(2).upper(), opened))
    return matches


def _pick_monotonic_chain(
    matches: list[tuple[int, int, str, bool]], text: str, allow_inline_start: bool
) -> list[tuple[int, int, str, bool]] | None:
    """Encontra a melhor cadeia A -> B -> C -> D (-> E) no texto."""
    candidates: list[list[tuple[int, int, str, bool]]] = []
    # Tenta cada ocorrencia de A como inicio (preferindo do final para o inicio
    # para evitar falsos positivos no enunciado).
    a_indices = [i for i, m in enumerate(matches) if m[2] == "A"]
    for ai in reversed(a_indices):
        chain = [matches[ai]]
        next_idx = ai + 1
        for expected in ("B", "C", "D", "E"):
            found = None
            for j in range(next_idx, len(matches)):
                if matches[j][2] == expected:
                    found = j
                    break
            if found is None:
                break
            chain.append(matches[found])
            next_idx = found + 1
        if len(chain) >= 4:
            # Se nao tiver **Alternativas:** antes, exige que o A nao esteja
            # no meio de uma frase comum (exceto apos ":" "?" "." ";" "\n" ou "**")
            if not allow_inline_start:
                start_pos = chain[0][0]
                before = text[max(0, start_pos - 4):start_pos]
                if start_pos > 0 and not re.search(r"[\n:;?.!”\"*_]$", before.rstrip()):
                    # Aceita se todas estao em inicio de linha OU se sao 5 opcoes completas A..E
                    if not (
                        all(c[0] == 0 or text[c[0] - 1] == "\n" for c in chain)
                        or len(chain) == 5
                    ):
                        continue
            # Preferir cadeias de 5 opcoes e mais proximas do fim do texto
            candidates.append(chain)
            if len(chain) == 5:
                # Verifica se ha alguma outra cadeia de 5 mais adiante; como ja
                # iteramos de tras para frente, esta e a mais tardia de tamanho 5.
                return chain

    if candidates:
        candidates.sort(key=lambda c: (len(c), c[0][0]), reverse=True)
        return candidates[0]

    # Fallback para alternativas completas porem fora de ordem (ex.: A, B, D, E, C ou a, c, b, d)
    if a_indices:
        for ai in reversed(a_indices):
            seen: dict[str, tuple[int, int, str, bool]] = {"A": matches[ai]}
            chain = [matches[ai]]
            for j in range(ai + 1, len(matches)):
                lt = matches[j][2]
                if lt not in seen:
                    seen[lt] = matches[j]
                    chain.append(matches[j])
            keys = set(seen.keys())
            if keys == {"A", "B", "C", "D", "E"} or keys == {"A", "B", "C", "D"}:
                return chain
    return None


def _split_options_region(text: str, allow_inline_start: bool) -> tuple[str, dict[str, str]] | None:
    best_chain = None
    best_style = None
    # Ordem de prioridade dos estilos (mais especifico primeiro)
    for style in ("paren_both", "paren_right", "bold_letter", "line_letter"):
        matches = _build_option_matches(text, style)
        # Se houver "(A)" e "A)" no mesmo texto, preferir o estilo com 5 opcoes e que cubra A..E
        chain = _pick_monotonic_chain(matches, text, allow_inline_start)
        if chain is not None:
            if best_chain is None or len(chain) > len(best_chain):
                best_chain = chain
                best_style = style
            if len(chain) == 5:
                break

    if best_chain is None:
        return None

    stem = text[:best_chain[0][0]].strip()
    opts: dict[str, str] = {}
    for idx, (st, en, letter, opened_bold) in enumerate(best_chain):
        end_pos = best_chain[idx + 1][0] if idx + 1 < len(best_chain) else len(text)
        raw_val = text[en:end_pos].strip()
        if opened_bold:
            raw_val = "**" + raw_val
        opts[letter] = raw_val
    return stem, opts


def strip_option_answer_markers(val: str) -> str:
    """Remove marcadores explicitos de gabarito colados na alternativa."""
    val = re.sub(
        r"\s*\(\s*(?:gabarito|corret[ao]|resposta(?:\s+correta)?)\s*\)\.?\s*$",
        "",
        val,
        flags=re.I,
    )
    # Remove ponto/espaco/asteriscos desbalanceados nas bordas depois
    return val.strip()


def sanitize_full_bold(val: str, keep_inline: bool = True) -> str:
    """Remove **...** quando envolve a alternativa INTEIRA (anti-vazamento de gabarito).

    Preserva destaques parciais inline (ex.: "Desconfiai sempre **de** afirmacoes alheias.").
    """
    val = val.strip()
    # Caso 1: alternativa inteira entre ** e ** (eventualmente com pontuacao final fora)
    m_full = re.match(r"^\*\*([^*]+?)\*\*([.;:,!?]*)$", val)
    if m_full:
        inner = m_full.group(1).strip() + m_full.group(2)
        return inner.strip()

    # Caso 2: se comeca com ** e termina com ** e ha apenas 1 par **...**
    if val.count("**") == 2 and val.startswith("**") and val.endswith("**"):
        return val[2:-2].strip()

    # Caso 3: ** desbalanceados vindos de split de **(A) texto** ou **A) texto**
    if val.count("**") % 2 == 1:
        if val.endswith("**") and not val.startswith("**"):
            val = val[:-2].strip()
        elif val.startswith("**") and not val.endswith("**"):
            val = val[2:].strip()

    # Caso 4: ** envolvendo quase toda a alternativa (>= 75% do comprimento)
    # Cuidado para nao remover caso a alternativa tenha varios termos pequenos em negrito.
    spans = list(re.finditer(r"\*\*([^*]+)\*\*", val))
    if len(spans) == 1:
        sp = spans[0]
        if len(sp.group(1).strip()) >= max(15, int(0.75 * len(val.replace("**", "").strip()))):
            val = val[:sp.start()] + sp.group(1) + val[sp.end():]

    if not keep_inline:
        val = val.replace("**", "")
    return re.sub(r"\s+", " ", val).strip()


def sanitize_stem_bold(stem: str) -> str:
    """Limpa ** desbalanceados no enunciado e remove artefatos de cabecalho."""
    stem = stem.strip()
    stem = re.sub(r"\n[ \t]+", "\n", stem)
    # Caso o enunciado termine com '**' solto de uma opcao seguinte
    if stem.count("**") % 2 == 1 and stem.endswith("**"):
        stem = stem[:-2].strip()
    return stem.strip()


def has_inline_mark(text: str) -> bool:
    """Verifica se ha algum destaque inline (<u>, **parcial**, *parcial*)."""
    if re.search(r"<u>[^<]+</u>", text, re.I):
        return True
    stripped_no_md = re.sub(r"\*\*|\*", "", text).strip()
    if not stripped_no_md:
        return False
    for m in re.finditer(r"\*\*([^*]+)\*\*", text):
        inner = m.group(1).strip()
        if inner and len(inner) < max(1, int(0.70 * len(stripped_no_md))):
            return True
    for m in re.finditer(r"(?<!\*)\*([^*]+)\*(?!\*)", text):
        inner = m.group(1).strip()
        if inner and len(inner) < max(1, int(0.70 * len(stripped_no_md))):
            return True
    return False


def detect_needs_underline_recovery(enunciado: str, alternativas: dict[str, str]) -> bool:
    """Detecta questoes que mencionam sublinhado/grifado/destacado mas perderam o destaque."""
    if not UNDERLINE_CUE_RE.search(enunciado):
        return False

    # Se o enunciado pergunta sobre "os termos sublinhados" / "a expressao sublinhada"
    # e eles estao nas alternativas:
    marked_alts = sum(1 for v in alternativas.values() if has_inline_mark(v))
    if marked_alts >= 3:
        return False

    # Se o enunciado ja tem destaque inline ou trecho entre aspas indicando o termo
    # E nao menciona que cada frase/alternativa tem um termo sublinhado:
    plural_or_each_alt = re.search(
        r"(nas\s+op[cç][oõ]es|nas\s+alternativas|nas\s+frases|as\s+frases\s+abaixo|"
        r"a\s+frase\s+abaixo|assinale\s+a\s+frase|em\s+todas\s+as\s+(?:frases|op[cç][oõ]es|alternativas)|"
        r"a\s+op[cç][aã]o\s+abaixo|a\s+alternativa\s+(?:em\s+que|abaixo)|"
        r"os\s+(?:termos|voc[aá]bulos|elementos|dois\s+termos)\s+sublinhad)",
        enunciado,
        re.I,
    )
    if plural_or_each_alt and marked_alts < 3:
        return True

    if has_inline_mark(enunciado):
        return False

    # Se o enunciado nao tem marca inline mas usa aspas com termo curto (ex: 'o termo “xyz” sublinhado')
    if re.search(r"[“\"][^”\"]{1,50}[”\"]", enunciado) and marked_alts == 0 and not plural_or_each_alt:
        return False

    return True


def parse_gabarito(gab_raw: str) -> tuple[str | None, str]:
    """Retorna (letra_A_E_ou_None, status)."""
    g = re.sub(r"\*+", "", gab_raw).strip()
    if not g:
        return None, "sem_gabarito"
    if ANULADA_RE.search(g):
        return None, "anulada"
    # Rejeitar C/E quando nao ha mencao explicita a letra/alternativa/opcao
    if re.search(r"\b(corret[ao]|incorret[ao]|cert[ao]|errad[ao])\b", g, re.I) and not re.search(
        r"\b(letra|alternativa|op[cç][aã]o)\b", g, re.I
    ):
        return None, "certo_errado"
    m = re.match(
        r"^(?:gabarito\s*[:\-]?\s*)?(?:letra|alternativa|op[cç][aã]o)?\s*\(?([A-Ea-e])\)?(?:\s*[\.\):\-–,]|\s*$|\s*\()",
        g,
        re.I,
    )
    if m:
        return m.group(1).upper(), "definitivo"
    m2 = re.search(r"\b(?:letra|alternativa|op[cç][aã]o)\s+\(?([A-Ea-e])\)?\b", g, re.I)
    if m2:
        return m2.group(1).upper(), "definitivo"
    return None, "gabarito_nao_reconhecido"


def extract_raw_blocks(path: str) -> list[dict[str, str]]:
    """Extrai blocos brutos com banca_raw, body_raw, gab_raw, com_raw, subtema_origem."""
    name = os.path.basename(path)
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()

    # Mapa de subtema por offset no arquivo
    subtema_positions: list[tuple[int, str]] = []
    for m in re.finditer(r"^#{2,3}\s+(?:SUBTEMA\s+\d+:\s*|\d+\.\s*)(.+)$", text, flags=re.M | re.I):
        subtema_positions.append((m.start(), re.sub(r"\*+", "", m.group(1)).strip()))

    def subtema_at(pos: int) -> str:
        cur = ""
        for p, s in subtema_positions:
            if p <= pos:
                cur = s
            else:
                break
        return cur

    out: list[dict[str, str]] = []

    # Layout 7: q_PT_13, q_PT_14, q_PT_15 (tabela chave-valor)
    if name in ("q_PT_13.txt", "q_PT_14.txt", "q_PT_15.txt"):
        for m in re.finditer(r"(?=^####\s+)", text, flags=re.M):
            start = m.start()
            nxt = re.search(r"^####\s+|^##\s+|^###\s+", text[start + 5:], flags=re.M)
            end = start + 5 + nxt.start() if nxt else len(text)
            blk = text[start:end]
            if "| **Banca**" not in blk and "| **Conteúdo" not in blk:
                continue

            def gf(pat: str) -> str:
                mf = re.search(r"\|\s*\*\*" + pat + r"\*\*\s*\|\s*(.*?)\s*\|", blk)
                return mf.group(1).strip() if mf else ""

            banca = gf("Banca")
            enun = gf("Conteúdo da Questão")
            alts = gf(r"Alternativas(?:\s*\([^)]*\))?")
            gab = gf("Gabarito")
            com = gf("Comentários")
            body = enun + ("\n**Alternativas:**\n" + alts if alts else "")
            hdr = blk.splitlines()[0]
            out.append({
                "arquivo": name,
                "header": f"{hdr} | {banca}",
                "banca_raw": banca,
                "body_raw": body,
                "gab_raw": gab,
                "com_raw": com,
                "subtema_origem": subtema_at(start),
            })
        return out

    # Layout 5: q_PT_02, q_PT_05, q_PT_06, q_PT_08 (tabela 4 colunas)
    if name in ("q_PT_02.txt", "q_PT_05.txt", "q_PT_06.txt", "q_PT_08.txt"):
        pos = 0
        for line in text.splitlines(True):
            line_start = pos
            pos += len(line)
            s = line.strip()
            if not s.startswith("|"):
                continue
            parts = [p.strip() for p in s.strip("|").split("|")]
            if len(parts) < 3:
                continue
            if parts[0].startswith(":---") or parts[0].startswith("---") or re.match(r"^\*?Banca", parts[0], re.I):
                continue
            banca = re.sub(r"\*+", "", parts[0]).strip()
            out.append({
                "arquivo": name,
                "header": banca,
                "banca_raw": banca,
                "body_raw": parts[1],
                "gab_raw": parts[2] if len(parts) > 2 else "",
                "com_raw": parts[3] if len(parts) > 3 else "",
                "subtema_origem": subtema_at(line_start),
            })
        return out

    # Layout 6: q_PT_04, q_PT_07 (tabela 2 colunas)
    if name in ("q_PT_04.txt", "q_PT_07.txt"):
        pos = 0
        for line in text.splitlines(True):
            line_start = pos
            pos += len(line)
            s = line.strip()
            if not s.startswith("|"):
                continue
            parts = [p.strip() for p in s.strip("|").split("|")]
            if len(parts) < 2:
                continue
            if parts[0].startswith(":---") or parts[0].startswith("---") or parts[0].strip() == "Banca":
                continue
            banca = re.sub(r"\*+", "", parts[0]).strip()
            cell = parts[1]
            # Extrai gabarito e comentario (podem vir em qualquer ordem)
            m_gab = re.search(r"\*\*Gabarito:?\*\*:?\s*([^<\n]+)", cell, re.I)
            gab = m_gab.group(1).strip() if m_gab else ""
            m_com = re.search(r"\*\*Comentários?:?\*\*:?\s*(.*?)(?=<br>\s*\*\*Gabarito|$)", cell, re.I | re.S)
            com = m_com.group(1).strip() if m_com else ""
            cut = len(cell)
            for marker in ("**Gabarito", "**Comentários", "**Comentário"):
                idx = cell.lower().find(marker.lower())
                if idx != -1 and idx < cut:
                    cut = idx
            body = cell[:cut].strip()
            out.append({
                "arquivo": name,
                "header": banca,
                "banca_raw": banca,
                "body_raw": body,
                "gab_raw": gab,
                "com_raw": com,
                "subtema_origem": subtema_at(line_start),
            })
        return out

    # Layout 1: q_PT_01 (### Questão N)
    if name == "q_PT_01.txt":
        for m in re.finditer(r"(?=^###\s+Quest[aã]o\s+\d+)", text, flags=re.M):
            start = m.start()
            nxt = re.search(r"^###\s+|^##\s+|^---$", text[start + 5:], flags=re.M)
            end = start + 5 + nxt.start() if nxt else len(text)
            blk = text[start:end]
            m_b = re.search(r"\*\*Banca:\*\*\s*(.+)", blk)
            if not m_b:
                continue
            banca = m_b.group(1).strip()
            m_gab = re.search(r"\*\*Gabarito:\*\*\s*(.+)", blk)
            m_com = re.search(r"\*\*Comentários?:\*\*\s*(.+)", blk, re.S)
            m_body = re.search(r"\*\*Conteúdo da Questão:\*\*\s*(.*?)(?=\*\*Gabarito:|\Z)", blk, re.S)
            hdr = blk.splitlines()[0]
            out.append({
                "arquivo": name,
                "header": f"{hdr} | {banca}",
                "banca_raw": banca,
                "body_raw": m_body.group(1).strip() if m_body else "",
                "gab_raw": m_gab.group(1).strip() if m_gab else "",
                "com_raw": m_com.group(1).strip() if m_com else "",
                "subtema_origem": subtema_at(start),
            })
        return out

    # Layout 2: q_PT_03 (#### N. ... + **Banca/Ano:**)
    if name == "q_PT_03.txt":
        for m in re.finditer(r"(?=^####\s+)", text, flags=re.M):
            start = m.start()
            nxt = re.search(r"^####\s+|^###\s+|^##\s+|^---$", text[start + 5:], flags=re.M)
            end = start + 5 + nxt.start() if nxt else len(text)
            blk = text[start:end]
            m_b = re.search(r"\*\*Banca(?:/Ano)?:\*\*\s*(.+)", blk)
            if not m_b:
                continue
            banca = m_b.group(1).strip()
            m_gab = re.search(r"\*\*Gabarito:\*\*\s*(.+)", blk)
            m_com = re.search(r"\*\*Comentários?:\*\*\s*(.+)", blk, re.S)
            m_body = re.search(r"\*\*Conteúdo da Questão:\*\*\s*(.*?)(?=\*\*Gabarito:|\Z)", blk, re.S)
            hdr = blk.splitlines()[0]
            out.append({
                "arquivo": name,
                "header": f"{hdr} | {banca}",
                "banca_raw": banca,
                "body_raw": m_body.group(1).strip() if m_body else "",
                "gab_raw": m_gab.group(1).strip() if m_gab else "",
                "com_raw": m_com.group(1).strip() if m_com else "",
                "subtema_origem": subtema_at(start),
            })
        return out

    # Layout 3: q_PT_09, q_PT_12 (#### Questão ... + * **Banca:**, incluindo typo "Contenho")
    if name in ("q_PT_09.txt", "q_PT_12.txt"):
        for m in re.finditer(r"(?=^####\s+)", text, flags=re.M):
            start = m.start()
            nxt = re.search(r"^####\s+|^###\s+|^##\s+|^---$", text[start + 5:], flags=re.M)
            end = start + 5 + nxt.start() if nxt else len(text)
            blk = text[start:end]
            if "**Banca:**" not in blk and "**Conte" not in blk:
                continue
            hdr = blk.splitlines()[0]
            m_b = re.search(r"\*\*Banca:\*\*\s*(.+)", blk)
            banca_line = m_b.group(1).strip() if m_b else ""
            # Em q_PT_09 e q_PT_12, o header costuma conter o ano e cargo enquanto * **Banca:** tem so o orgao
            banca_full = f"{hdr} | {banca_line}" if banca_line else hdr
            m_gab = re.search(r"\*\*Gabarito:\*\*\s*(.+)", blk)
            m_com = re.search(r"\*\*Comentários?:\*\*\s*(.+)", blk, re.S)
            m_body = re.search(
                r"\*\*Conte(?:údo|nho)[^:]*:\*\*\s*(.*?)(?=\*\s+\*\*Gabarito:|\*\*Gabarito:|\Z)",
                blk,
                re.S,
            )
            out.append({
                "arquivo": name,
                "header": banca_full,
                "banca_raw": banca_full,
                "body_raw": m_body.group(1).strip() if m_body else "",
                "gab_raw": m_gab.group(1).strip() if m_gab else "",
                "com_raw": m_com.group(1).strip() if m_com else "",
                "subtema_origem": subtema_at(start),
            })
        return out

    # Layout 4: q_PT_10, q_PT_11 (#### N. (FGV / ...))
    if name in ("q_PT_10.txt", "q_PT_11.txt"):
        for m in re.finditer(r"(?=^####\s+)", text, flags=re.M):
            start = m.start()
            nxt = re.search(r"^####\s+|^###\s+|^##\s+|^---$", text[start + 5:], flags=re.M)
            end = start + 5 + nxt.start() if nxt else len(text)
            blk = text[start:end]
            if "**Conteúdo da Questão:**" not in blk:
                continue
            hdr = blk.splitlines()[0]
            banca = re.sub(r"^####\s*\d*\.?\s*", "", hdr).strip()
            m_gab = re.search(r"\*\*Gabarito:\*\*\s*(.+)", blk)
            m_com = re.search(r"\*\*Comentários?:\*\*\s*(.+)", blk, re.S)
            m_body = re.search(r"\*\*Conteúdo da Questão:\*\*\s*(.*?)(?=\*\*Gabarito:|\Z)", blk, re.S)
            out.append({
                "arquivo": name,
                "header": hdr,
                "banca_raw": banca,
                "body_raw": m_body.group(1).strip() if m_body else "",
                "gab_raw": m_gab.group(1).strip() if m_gab else "",
                "com_raw": m_com.group(1).strip() if m_com else "",
                "subtema_origem": subtema_at(start),
            })
        return out

    raise ValueError(f"Layout nao suportado para arquivo: {name}")


def parse_files(files: list[str]) -> tuple[list[dict[str, Any]], dict[str, int], dict[str, dict[str, int]]]:
    discards = Counter()
    per_file: dict[str, dict[str, int]] = {}
    parsed: list[dict[str, Any]] = []

    for path in files:
        fname = os.path.basename(path)
        fc = Counter()
        raw_blocks = extract_raw_blocks(path)
        fc["total_blocos"] = len(raw_blocks)

        for blk in raw_blocks:
            banca_raw = blk["banca_raw"]
            if not re.search(r"\bFGV\b", banca_raw, re.I):
                discards["nao_fgv"] += 1
                fc["nao_fgv"] += 1
                continue

            fc["fgv_total"] += 1
            body = clean_html_and_escapes(blk["body_raw"])
            com = clean_html_and_escapes(blk["com_raw"])
            # Limpa asterisco solto de bullet no final do comentario (Layout 3)
            com = re.sub(r"\n\s*---+\s*$", "", com).strip()
            com = re.sub(r"\s*\|\s*$", "", com).strip()
            gab_raw = clean_html_and_escapes(blk["gab_raw"])

            # Checa anulada antes de qualquer coisa
            if ANULADA_RE.search(gab_raw) or re.search(r"\bquest[aã]o\s+anulada\b", com, re.I):
                discards["anulada"] += 1
                fc["anulada"] += 1
                continue

            # Checa gabarito
            gab_letter, gab_status = parse_gabarito(gab_raw)
            if gab_letter is None:
                discards[gab_status] += 1
                fc[gab_status] += 1
                continue

            # Checa truncamento antes do split
            if TRUNCATED_ALT_RE.search(body):
                discards["alternativas_truncadas"] += 1
                fc["alternativas_truncadas"] += 1
                continue

            # Checa referencia visual ausente
            if VISUAL_ABSENT_RE.search(body):
                discards["imagem_ausente"] += 1
                fc["imagem_ausente"] += 1
                continue

            # Separa enunciado e alternativas
            split_res = find_monotonic_options(body)
            if split_res is None:
                discards["sem_alternativas_validas"] += 1
                fc["sem_alternativas_validas"] += 1
                continue

            enunciado, raw_opts = split_res
            num_orig, enunciado = extract_num_original(enunciado, blk["header"])
            enunciado = sanitize_stem_bold(enunciado)

            # Sanitiza alternativas
            opts: dict[str, str] = {}
            bad_opt = False
            for k in sorted(raw_opts.keys()):
                v = strip_option_answer_markers(raw_opts[k])
                v = sanitize_full_bold(v, keep_inline=True)
                v = strip_option_answer_markers(v)
                # Remove ponto e virgula sobrando? Manter pontuacao original da prova.
                if not v or TRUNCATED_ALT_RE.search(v):
                    bad_opt = True
                    break
                opts[k] = v

            if bad_opt or len(opts) < 4:
                discards["alternativas_truncadas"] += 1
                fc["alternativas_truncadas"] += 1
                continue

            if gab_letter not in opts:
                discards["gabarito_fora_alternativas"] += 1
                fc["gabarito_fora_alternativas"] += 1
                continue

            if not enunciado or len(enunciado) < 10:
                discards["enunciado_invalido"] += 1
                fc["enunciado_invalido"] += 1
                continue

            prova, ano, nivel = clean_banca_meta(blk["header"])
            if ano is None:
                discards["sem_ano"] += 1
                fc["sem_ano"] += 1
                continue

            # Detecta se precisa recuperar sublinhado
            needs_u = detect_needs_underline_recovery(enunciado, opts)

            # Limpa nota de comentario vazio
            if re.match(r"^\(?n[aã]o\s+h[aá]\s+coment[aá]rios", com, re.I):
                com = ""

            q_hash = make_hash(enunciado)
            fc["validas_pre_dedup"] += 1
            parsed.append({
                "hash": q_hash,
                "prova": prova,
                "ano": ano,
                "nivel": nivel,
                "numero_original": num_orig,
                "enunciado": enunciado,
                "alternativas": opts,
                "gabarito": gab_letter,
                "gabarito_status": "definitivo",
                "comentario": com,
                "precisa_recuperar_sublinhado": needs_u,
                "subtema_origem": blk["subtema_origem"],
                "arquivo_origem": fname,
            })

        per_file[fname] = dict(fc)

    # Deduplicacao inteligente por hash
    best_by_hash: dict[str, dict[str, Any]] = {}
    dup_count = 0

    def quality_score(q: dict[str, Any]) -> tuple[int, int, int]:
        score = 0
        if not q["precisa_recuperar_sublinhado"]:
            score += 10
        if q["nivel"] != "nao_informado":
            score += 3
        if len(q["comentario"]) > 50:
            score += 2
        if len(q["alternativas"]) == 5:
            score += 2
        return (score, len(q["comentario"]), len(q["enunciado"]))

    for q in parsed:
        h = q["hash"]
        if h in best_by_hash:
            dup_count += 1
            if quality_score(q) > quality_score(best_by_hash[h]):
                best_by_hash[h] = q
        else:
            best_by_hash[h] = q

    discards["duplicatas_removidas"] = dup_count

    # Ordena de forma deterministica (ano desc, prova asc, arquivo asc, numero_original asc)
    unique_qs = sorted(
        best_by_hash.values(),
        key=lambda x: (
            -x["ano"],
            x["prova"],
            x["arquivo_origem"],
            x["numero_original"] if x["numero_original"] is not None else 9999,
            x["hash"],
        ),
    )

    # Atribui IDs unicos: FGV_{ano}_{slug_orgao}_Q{seq:02d}
    seq_by_prefix: Counter[str] = Counter()
    for q in unique_qs:
        orgao_part = q["prova"].split(" - ")[0]
        prefix = f"FGV_{q['ano']}_{slugify(orgao_part).upper()}"
        seq_by_prefix[prefix] += 1
        q["id"] = f"{prefix}_Q{seq_by_prefix[prefix]:02d}"

    return unique_qs, dict(discards), per_file


def main() -> None:
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--pilot", action="store_true", help="Roda apenas nos 3 arquivos piloto")
    mode.add_argument("--all", action="store_true", help="Roda em todos os 15 arquivos raw_txt")
    ap.add_argument("--output", required=True, help="Caminho do JSON de saida")
    args = ap.parse_args()

    if args.pilot:
        files = [os.path.join("raw_txt", f) for f in PILOT_FILES]
    else:
        files = sorted(glob.glob(os.path.join("raw_txt", "q_PT_*.txt")))

    questoes, discards, per_file = parse_files(files)

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    payload = {
        "modo": "pilot" if args.pilot else "all",
        "arquivos": [os.path.basename(f) for f in files],
        "total_unicas": len(questoes),
        "precisa_recuperar_sublinhado": sum(1 for q in questoes if q["precisa_recuperar_sublinhado"]),
        "descartadas": discards,
        "por_arquivo": per_file,
        "questoes": questoes,
    }
    with open(args.output, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)

    print(f"=== PARSER ({payload['modo'].upper()}) -> {args.output} ===")
    print(f"{'Arquivo':12s} | {'Blocos':6s} | {'FGV':4s} | {'Validas':7s} | Descartes")
    print("-" * 95)
    for fn, fc in per_file.items():
        others = {k: v for k, v in fc.items() if k not in ("total_blocos", "fgv_total", "validas_pre_dedup", "nao_fgv")}
        print(f"{fn:12s} | {fc.get('total_blocos',0):6d} | {fc.get('fgv_total',0):4d} | {fc.get('validas_pre_dedup',0):7d} | {others}")
    print("-" * 95)
    print(f"TOTAL UNICAS APOS DEDUP: {len(questoes)}")
    print(f"PRECISAM RECUPERAR SUBLINHADO: {payload['precisa_recuperar_sublinhado']}")
    print("DESCARTES:", discards)

    # Check anti-leak rapid check
    full_bold_alts = 0
    for q in questoes:
        for v in q["alternativas"].values():
            if v.startswith("**") and v.endswith("**"):
                full_bold_alts += 1
    print(f"ALERTA anti-leak (alt comecando e terminando em **): {full_bold_alts}")
    anos = Counter(q["ano"] for q in questoes)
    print("Por ano:", {k: anos[k] for k in sorted(anos)})
    niveis = Counter(q["nivel"] for q in questoes)
    print("Por nivel:", dict(niveis))


if __name__ == "__main__":
    main()
