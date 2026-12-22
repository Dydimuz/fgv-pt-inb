"""Parser cirurgico de provas FGV em PDF (layout 2 colunas) + cruzamento com gabarito oficial.

Uso:
  py scripts/parse_fgv_pdf.py --ids FGV_2025_CPRM FGV_2026_MP_ES
  py scripts/parse_fgv_pdf.py --frente A --limit 8
  py scripts/parse_fgv_pdf.py --frente B --tema6-scan-only
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import unicodedata
import urllib.request
from typing import Any

import pymupdf

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36"
}

NEXT_SUBJECT_RE = re.compile(
    r"^\s*(?:Conhecimentos\s+(?:Espec[ií]ficos|Gerais|Complementares|Tecnol[oó]gicos|Jur[ií]dicos|Regionais|Locais)|"
    r"Racioc[ií]nio\s+L[oó]gico|L[oó]gica\b|Matem[aá]tica\b|Estat[ií]stica\b|"
    r"Inform[aá]tica\b|Tecnologia\s+da\s+Informa[cç][aã]o|L[ií]ngua\s+Inglesa|Ingl[eê]s\b|"
    r"No[cç][oõ]es\s+de\s+(?:Direito|Administra|Inform|Legisla|L[oó]gica|Estat|Contab|Or[cç]am|Econ)|"
    r"Legisla[cç][aã]o\b|Direito\s+(?:Constitucional|Administrativo|Civil|Penal|Tribut|Financeir|Ambient|Trabalh|Process|P[uú]blic|Prev)|"
    r"Atualidades\b|[EÉ]tica\s+no\s+Servi[cç]o|Realidade\s+(?:Brasileira|[EÉ]tnic|do\s+Estado)|"
    r"Administra[cç][aã]o\s+(?:P[uú]blica|Geral|Financeira)|Contabilidade\b|Economia\b|"
    r"Or[cç]amento\s+P[uú]blico|Pol[ií]ticas\s+P[uú]blicas|Hist[oó]ria\s+e\s+Geografia|"
    r"Geografia\b|Hist[oó]ria\b|F[ií]sica\b|Qu[ií]mica\b|Geologia\b|Engenharia\b|"
    r"Sa[uú]de\s+P[uú]blica|SUS\b|Controle\s+Externo|Auditoria\b|AFO\b|"
    r"Conhecimentos\s+Pedag[oó]gicos|Reda[cç][aã]o\s+Oficial|Prova\s+Discursiva|"
    r"Discursiva\b|Estudo\s+de\s+Caso)",
    re.I,
)

VISUAL_ABSENT_RE = re.compile(
    r"(\b(?:na|da|a|esta|essa|observe\s+a)\s+(?:charge|tirinha|cartum|ilustra[cç][aã]o|fotografia|quadrinho)\b|"
    r"\b(?:no|do|o)\s+(?:cartaz|quadrinho|cartum|gr[aá]fico|mapa|diagrama|infogr[aá]fico|organograma|quadro\s+acima)\b|"
    r"\b(?:charge|tirinha|cartum|figura|imagem|foto|fotografia|tabela|gr[aá]fico|infogr[aá]fico)\s+(?:abaixo|acima|a seguir|apresentad[ao])\b|"
    r"\banalise\s+(?:o\s+cartaz|a\s+tirinha|a\s+charge|a\s+figura|a\s+imagem|o\s+gr[aá]fico)\b|"
    r"\bquadro\s+(?:a\s+seguir|abaixo)\b)",
    re.I,
)

UNDERLINE_CUE_RE = re.compile(r"\b(sublinhad\w*|grifad\w*)\b", re.I)

TEMA6_KW_RE = re.compile(
    r"\b(verbetes?|dicion[aá]rios?|dicionaristas?|acep[cç][aã]o|acep[cç][oõ]es|"
    r"entrada\s+lexical|entradas\s+lexicais|lexicogr[aá]fic\w*|lexicografia)\b",
    re.I,
)

STOP_WORDS = {
    "de", "da", "do", "das", "dos", "e", "em", "para", "por", "com", "sem",
    "tipo", "prova", "cor", "branca", "turno", "manha", "manhã", "tarde",
    "cargo", "area", "área", "especialidade", "edital", "concurso", "publico",
    "público", "nivel", "nível", "superior", "cns", "cns01", "fgv",
}


def norm_text(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def make_hash(enunciado: str) -> str:
    base = norm_text(re.sub(r"</?u>|\*\*|\*", "", enunciado))[:100]
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:16]


def log_fail(prova_id: str, reason: str) -> None:
    os.makedirs("staging", exist_ok=True)
    with open("staging/failed_exams.log", "a", encoding="utf-8") as fh:
        fh.write(f"[PARSE] {prova_id}: {reason}\n")
    print(f"[FAIL-FAST] {prova_id}: {reason}")


def download_if_needed(url: str, dest: str, timeout: int = 20) -> tuple[bool, str]:
    if os.path.exists(dest) and os.path.getsize(dest) > 2000:
        return True, "cached"
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False, f"HTTP {resp.status}"
            data = resp.read()
        if not data.startswith(b"%PDF-"):
            return False, "invalid_pdf_magic"
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as fh:
            fh.write(data)
        return True, f"downloaded {len(data)}B"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def extract_page_lines_with_underlines(page: pymupdf.Page) -> list[tuple[int, float, float, str, bool]]:
    """Extrai linhas em ordem de 2 colunas com marcacao vetorial <u>...</u>.

    Retorna lista de (col_idx, y0, x0, text, has_raster_near).
    col_idx: 0 = esquerda, 1 = direita.
    """
    h = page.rect.height
    w = page.rect.width
    mid = w / 2.0

    # Retangulos finos horizontais = sublinhados vetoriais da FGV
    ulines: list[pymupdf.Rect] = []
    for dr in page.get_drawings():
        r = dr.get("rect")
        if r and r.height < 3.0 and 4.0 <= r.width <= 260.0:
            if 48.0 < r.y0 < h - 42.0:
                ulines.append(r)

    # Palavras: (x0, y0, x1, y1, word, block_no, line_no, word_no)
    words = page.get_text("words")
    # Agrupa por (col, y_bucket)
    line_buckets: dict[tuple[int, int], list[tuple[float, float, float, float, str, bool]]] = {}

    def is_underlined(x0: float, y0: float, x1: float, y1: float) -> bool:
        wc = (x0 + x1) / 2.0
        for r in ulines:
            # Linha logo abaixo da baseline da palavra (geralmente y1 - 2 .. y1 + 4)
            if y1 - 2.5 <= r.y0 <= y1 + 4.0:
                overlap = min(x1, r.x1) - max(x0, r.x0)
                if overlap >= max(2.5, (x1 - x0) * 0.45):
                    return True
                if r.x0 <= wc <= r.x1 and overlap > 0:
                    return True
        return False

    for wd in words:
        x0, y0, x1, y1, txt = wd[0], wd[1], wd[2], wd[3], wd[4]
        if y0 < 48.0 or y1 > h - 42.0:
            continue
        col = 0 if (x0 + x1) / 2.0 < mid else 1
        # Verifica se a palavra esta claramente atravessando o meio (titulo central)
        if x0 < mid - 35 and x1 > mid + 35:
            col = 0
        # Agrupa palavras na mesma linha visual (tolerancia 3pt)
        yb = round(y0 / 3.0)
        # Reaproveita bucket proximo se ja existir para a mesma coluna
        matched_key = None
        for dy in (0, -1, 1):
            k = (col, yb + dy)
            if k in line_buckets:
                avg_y = sum(t[1] for t in line_buckets[k]) / len(line_buckets[k])
                if abs(avg_y - y0) <= 3.5:
                    matched_key = k
                    break
        if matched_key is None:
            matched_key = (col, yb)
            line_buckets[matched_key] = []
        u = is_underlined(x0, y0, x1, y1)
        line_buckets[matched_key].append((x0, y0, x1, y1, txt, u))

    # Monta linhas unindo spans consecutivos sublinhados em um unico <u>...</u>
    result: list[tuple[int, float, float, str, bool]] = []
    for (col, _yb), wds in sorted(line_buckets.items(), key=lambda kv: (kv[0][0], min(t[1] for t in kv[1]))):
        wds.sort(key=lambda t: t[0])
        min_x = wds[0][0]
        min_y = min(t[1] for t in wds)
        parts: list[str] = []
        in_u = False
        for idx, (_x0, _y0, _x1, _y1, txt, u) in enumerate(wds):
            if u and not in_u:
                # Mantem pontuacao inicial fora se for aspas? Simples: abre antes da palavra
                parts.append("<u>" + txt)
                in_u = True
            elif u and in_u:
                parts.append(txt)
            elif not u and in_u:
                # Fecha <u> antes da proxima palavra (limpa pontuacao final fora de </u> abaixo)
                parts[-1] = parts[-1] + "</u>"
                in_u = False
                parts.append(txt)
            else:
                parts.append(txt)
        if in_u:
            parts[-1] = parts[-1] + "</u>"
        line_str = " ".join(parts)
        # Limpa pontuacao de fim solta dentro de </u> (ex: "<u>palavra.</u>" -> "<u>palavra</u>.")
        line_str = re.sub(r"([.,;:!?])</u>", r"</u>\1", line_str)
        # Limpa <u> que envolveu apenas pontuacao/numero de questao
        line_str = re.sub(r"<u>([.,;:!?“”\"'()\-–]+)</u>", r"\1", line_str)
        # Limpa hifen de espacamento
        result.append((col, min_y, min_x, line_str.strip(), False))

    # Detecta se a pagina tem imagem grande no corpo (charge/tirinha/grafico)
    img_rects: list[pymupdf.Rect] = []
    try:
        for info in page.get_image_info(xrefs=False):
            bb = pymupdf.Rect(info["bbox"])
            if bb.width >= 60 and bb.height >= 45 and bb.y0 > 48 and bb.y1 < h - 42:
                img_rects.append(bb)
    except Exception:
        pass

    if img_rects:
        updated = []
        for col, y0, x0, txt, _ in result:
            near = False
            for r in img_rects:
                rc = 0 if (r.x0 + r.x1) / 2.0 < mid else 1
                if rc == col and r.y0 - 35 <= y0 <= r.y1 + 35:
                    near = True
                    break
            updated.append((col, y0, x0, txt, near))
        result = updated

    return result


def join_wrapped_lines(lines: list[str]) -> str:
    """Junta quebras artificiais de coluna preservando paragrafos e hifenizacao."""
    out: list[str] = []
    for raw in lines:
        ln = raw.strip()
        if not ln:
            if out and out[-1] != "":
                out.append("")
            continue
        if not out or out[-1] == "":
            out.append(ln)
            continue
        prev = out[-1]
        # Se terminar com hifen de separacao silabica (ex: "pro- blema")
        if prev.endswith("-") and len(prev) >= 2 and prev[-2].isalpha() and ln[:1].islower():
            out[-1] = prev[:-1] + ln
        # Mantem quebra antes de marcador de alternativa ou dialogo
        elif re.match(r"^(?:\([A-E]\)|[–—\-]\s|“|\d+\.)", ln):
            out.append(ln)
        else:
            out[-1] = prev + " " + ln
    # Compacta quebras vazias
    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_portuguese_block(doc: pymupdf.Document) -> tuple[list[tuple[str, bool]] | None, str]:
    """Retorna lista de (linha, has_image_near) somente do bloco de Lingua Portuguesa."""
    all_lines: list[tuple[str, bool]] = []
    started = False
    ended = False

    # Pula capa (idx 0)
    start_page = 1 if len(doc) > 1 else 0
    for pidx in range(start_page, len(doc)):
        page = doc[pidx]
        if len(page.get_text("text").strip()) < 30:
            continue
        plines = extract_page_lines_with_underlines(page)
        for _col, _y0, _x0, txt, img_near in plines:
            plain = re.sub(r"</?u>", "", txt).strip()
            if not started:
                if re.search(r"\bL[ií]ngua\s+Portuguesa\b", plain, re.I):
                    started = True
                    continue
                continue
            # Checa fim do bloco de Lingua Portuguesa
            if len(all_lines) >= 12 and NEXT_SUBJECT_RE.match(plain):
                # Evita falso positivo em frases de questoes (ex: "Direito de voto...")
                if len(plain) <= 60 and not plain.endswith((".", ",", ";", "?", "!")):
                    ended = True
                    break
            all_lines.append((txt, img_near))
        if ended:
            break

    if not started:
        return None, "bloco_lingua_portuguesa_nao_encontrado"
    if len(all_lines) < 20:
        return None, f"bloco_portugues_muito_curto ({len(all_lines)} linhas)"
    return all_lines, "ok"


def _extract_tb_span(plain_text: str) -> int | None:
    """Detecta quantas questoes subsequentes pertencem a um Texto-Base."""
    words_num = {
        "uma": 1, "duas": 2, "dois": 2, "três": 3, "tres": 3,
        "quatro": 4, "cinco": 5, "seis": 6, "sete": 7, "oito": 8,
        "nove": 9, "dez": 10, "onze": 11, "doze": 12,
    }
    head = plain_text[:300].lower()
    if re.search(r"quest[oõ]es\s+da\s+prova\s+de\s+l[ií]ngua\s+portuguesa", head):
        return 99
    m = re.search(
        r"(?:responder\s+[àa]s|refere-se\s+[àa]s|as)\s+(?:pr[oó]ximas\s+)?(\d+|uma|duas|dois|tr[eê]s|quatro|cinco|seis|sete|oito|nove|dez)\s*(?:pr[oó]ximas\s+)?quest[oõ]es",
        head,
    )
    if m:
        tok = m.group(1)
        return int(tok) if tok.isdigit() else words_num.get(tok)
    return None


TB_MARKER_RE = re.compile(
    r"^(?:ATEN[CÇ][AÃ]O\s*:?\s*(?:use\s+o\s+Texto|o\s+texto\s+a\s+seguir)|"
    r"Use\s+o\s+Texto\s*(?:\d+|[IVX]+)|"
    r"TEXTO\s*(?:\d+|[IVX]+)(?:\s*:|\s+a\s+seguir|\s*$)|"
    r"Leia\s+o\s+texto\s+(?:a\s+seguir|abaixo)|"
    r"As\s+quest[oõ]es\s+(?:da\s+prova|de\s+n[uú]mero))",
    re.I,
)

TB_INLINE_SPLIT_RE = re.compile(
    r"\s*(ATEN[CÇ][AÃ]O\s*:?\s*(?:use\s+o\s+Texto|o\s+texto\s+a\s+seguir).*)$",
    re.I | re.S,
)

TB_REF_RE = re.compile(
    r"\b(no\s+texto|do\s+texto|ao\s+texto|pelo\s+texto|segundo\s+o\s+texto|"
    r"desse\s+texto|deste\s+texto|nesse\s+texto|neste\s+texto|esse\s+texto|"
    r"sobre\s+a\s+interpreta[cç][aã]o\s+do\s+texto|texto\s+acima|texto\s+anterior|"
    r"o\s+autor\s+(?:do\s+texto)?|dessa\s+cr[oô]nica|na\s+cr[oô]nica|da\s+cr[oô]nica|"
    r"o\s+cronista|texto\s+[12345]|texto\s+(?:i|ii|iii|iv|v)\b|"
    r"o\s+texto\s+(?:busca|afirma|mostra|defende|apresenta|trata|discute|indica|revela))\b",
    re.I,
)


def parse_questions_and_texts(
    prova_id: str, pt_lines: list[tuple[str, bool]]
) -> tuple[dict[str, dict[str, str]], list[dict[str, Any]]]:
    """Extrai textos_base (incluindo blocos intermediarios) e questoes numeradas."""
    textos_base: dict[str, dict[str, str]] = {}
    questions: list[dict[str, Any]] = []

    q_starts: list[tuple[int, int]] = []
    for i, (txt, _img) in enumerate(pt_lines):
        plain = re.sub(r"</?u>", "", txt).strip()
        m = re.match(r"^(\d{1,2})$", plain)
        if m:
            num = int(m.group(1))
            if 1 <= num <= 45:
                if not q_starts and num <= 5:
                    q_starts.append((i, num))
                elif q_starts and num == q_starts[-1][1] + 1:
                    q_starts.append((i, num))
                elif q_starts and q_starts[-1][1] < num <= q_starts[-1][1] + 3:
                    q_starts.append((i, num))

    if len(q_starts) < 4:
        return textos_base, []

    def maybe_register_texto_base(raw_lines_txt: list[str], seq_idx: int) -> tuple[str | None, int | None]:
        if not raw_lines_txt:
            return None, None
        joined = join_wrapped_lines(raw_lines_txt)
        plain = re.sub(r"</?u>", "", joined)
        if len(plain) >= 160 and re.search(
            r"(TEXTO\s*(?:\d+|[IVX]+)?\s*(?:a\s+seguir|:)?|Leia\s+o\s+texto|Considere\s+o\s+texto|"
            r"referem-se\s+ao\s+texto|refere-se\s+[àa]s|responda\s+[àa]s\s+quest[oõ]es|"
            r"use\s+o\s+Texto\s*[IVX0-9]+|pr[oó]ximas\s+quest[oõ]es)",
            plain[:280],
            re.I,
        ):
            span = _extract_tb_span(plain)
            tb_id = f"{prova_id}_T{seq_idx}"
            fonte = ""
            content = joined
            m_src = re.search(r"\n?(\([^)]{8,140}(?:19|20)\d{2}[^)]*\)\.?\s*|\([^)]{8,140}\)\.?)$", content)
            if m_src:
                fonte = re.sub(r"</?u>", "", m_src.group(1)).strip(" ()\n.")
                content = content[:m_src.start()].strip()
            titulo = ""
            # Remove cabecalhos de instrucao mantendo o corpo integral do texto
            content = re.sub(r"^ATEN[CÇ][AÃ]O\s*:?[^\n]*(?:quest[oõ]es\.?|texto:?)\s*", "", content, flags=re.I).strip()
            content = re.sub(r"^As\s+quest[oõ]es[^:]{0,120}:\s*", "", content, flags=re.I).strip()
            content = re.sub(r"^Leia\s+o\s+texto[^:]{0,90}[:.]\s*", "", content, flags=re.I).strip()
            # Captura "Texto I" / "Texto II" / "Texto 1" como titulo se estiver no comeco
            m_tit = re.match(r"^(?:<u>)?(Texto\s+(?:\d+|[IVX]+))(?:</u>)?\s*(?:a\s+seguir)?\s*:?\s*", content, flags=re.I)
            if m_tit:
                titulo = m_tit.group(1).strip()
                content = content[m_tit.end():].strip()
            content = re.sub(r"\s+\n", "\n", content).strip()
            if len(re.sub(r"</?u>", "", content)) >= 120:
                textos_base[tb_id] = {
                    "titulo": titulo,
                    "conteudo": content,
                    "fonte": fonte,
                }
                return tb_id, span
        return None, None

    tb_seq = 0
    current_tb_id: str | None = None
    tb_remaining: int = 0

    pre_tb_id, pre_span = maybe_register_texto_base([x[0] for x in pt_lines[: q_starts[0][0]]], tb_seq + 1)
    if pre_tb_id:
        tb_seq += 1
        current_tb_id = pre_tb_id
        tb_remaining = pre_span if pre_span is not None else 0

    for qi, (start_i, qnum) in enumerate(q_starts):
        end_i = q_starts[qi + 1][0] if qi + 1 < len(q_starts) else len(pt_lines)
        q_slice = pt_lines[start_i + 1 : end_i]
        has_img = any(x[1] for x in q_slice)

        # Procura ultimo marcador de alternativa ((E) ou (D)) para separar Texto-Base seguinte
        last_alt_idx = None
        for idx, (ln, _im) in enumerate(q_slice):
            pl = re.sub(r"</?u>", "", ln)
            if re.match(r"^\s*\([DE]\)\s+", pl):
                last_alt_idx = idx

        next_tb_lines: list[str] = []
        if last_alt_idx is not None:
            for idx in range(last_alt_idx + 1, len(q_slice)):
                pl = re.sub(r"</?u>", "", q_slice[idx][0]).strip()
                if TB_MARKER_RE.match(pl):
                    next_tb_lines = [x[0] for x in q_slice[idx:]]
                    q_slice = q_slice[:idx]
                    break
            # Caso "ATENÇÃO: ..." esteja na mesma linha do final da ultima alternativa
            if not next_tb_lines:
                for idx in range(last_alt_idx, len(q_slice)):
                    pl = re.sub(r"</?u>", "", q_slice[idx][0])
                    m_inl = TB_INLINE_SPLIT_RE.search(pl)
                    if m_inl:
                        raw_ln = q_slice[idx][0]
                        pos = re.search(r"ATEN[CÇ][AÃ]O\s*:?", raw_ln, re.I)
                        if pos:
                            before = raw_ln[: pos.start()].strip()
                            after = raw_ln[pos.start() :].strip()
                            next_tb_lines = [after] + [x[0] for x in q_slice[idx + 1 :]]
                            q_slice = q_slice[:idx] + ([(before, q_slice[idx][1])] if before else [])
                            break

        q_text = join_wrapped_lines([x[0] for x in q_slice])
        alt_split = split_fgv_alternatives(q_text)
        if alt_split is None:
            if next_tb_lines:
                ntb, nspan = maybe_register_texto_base(next_tb_lines, tb_seq + 1)
                if ntb:
                    tb_seq += 1
                    current_tb_id = ntb
                    tb_remaining = nspan if nspan is not None else 0
            continue

        enun, alts = alt_split

        # Vincula texto-base: por alcance explicito (span) OU por referencia textual
        tb_ref: str | None = None
        enun_plain = re.sub(r"</?u>", "", enun)
        if current_tb_id:
            if tb_remaining > 0:
                tb_ref = current_tb_id
                tb_remaining -= 1
            elif TB_REF_RE.search(enun_plain):
                tb_ref = current_tb_id

        # Registra texto-base seguinte APOS vincular a questao atual
        if next_tb_lines:
            ntb, nspan = maybe_register_texto_base(next_tb_lines, tb_seq + 1)
            if ntb:
                tb_seq += 1
                current_tb_id = ntb
                tb_remaining = nspan if nspan is not None else 0

        questions.append({
            "numero_original": qnum,
            "texto_base_id": tb_ref,
            "enunciado": enun,
            "alternativas": alts,
            "has_img_near": has_img,
        })

    return textos_base, questions


def split_fgv_alternatives(text: str) -> tuple[str, dict[str, str]] | None:
    """Divide enunciado e alternativas (A)..(E) ou (A)..(D) em ordem monotonica."""
    # Aceita (A) ou (A) mesmo colado em quebra de linha
    pat = re.compile(r"(?:^|(?<=[\n \t]))\(([A-E])\)[ \t]+")
    matches = [(m.start(), m.end(), m.group(1)) for m in pat.finditer(text)]
    a_indices = [i for i, m in enumerate(matches) if m[2] == "A"]
    if not a_indices:
        return None

    best_chain = None
    for ai in reversed(a_indices):
        chain = [matches[ai]]
        nxt = ai + 1
        for exp in ("B", "C", "D", "E"):
            found = None
            for j in range(nxt, len(matches)):
                if matches[j][2] == exp:
                    found = j
                    break
            if found is None:
                break
            chain.append(matches[found])
            nxt = found + 1
        if len(chain) >= 4:
            if best_chain is None or len(chain) > len(best_chain):
                best_chain = chain
            if len(chain) == 5:
                break
    if best_chain is None:
        return None

    enun = text[: best_chain[0][0]].strip()
    alts: dict[str, str] = {}
    for idx, (_st, en, lt) in enumerate(best_chain):
        end_pos = best_chain[idx + 1][0] if idx + 1 < len(best_chain) else len(text)
        val = re.sub(r"\s+", " ", text[en:end_pos]).strip()
        # Garante <u> balanceado na alternativa
        if val.count("<u>") != val.count("</u>"):
            val = re.sub(r"</?u>", "", val)
        alts[lt] = val
    # Corte de seguranca caso "ATENÇÃO: O texto a seguir" tenha ficado colado dentro de (E)
    if "E" in alts:
        m_at = re.search(r"\s*(?:ATEN[CÇ][AÃ]O\s*:\s*O\s+texto\s+a\s+seguir|O\s+texto\s+a\s+seguir\s+refere-se).*$", alts["E"], re.I)
        if m_at:
            alts["E"] = alts["E"][:m_at.start()].strip()
    if enun.count("<u>") != enun.count("</u>"):
        enun = re.sub(r"</?u>", "", enun)
    return enun, alts


def parse_gabarito_pdf(gab_path: str, cargo_hint: str, cover_text: str) -> tuple[dict[int, str] | None, str]:
    """Cruza o PDF de gabarito oficial localizando o cargo e Tipo 1 sem ambiguidade.

    Suporta tanto layout vertical (1\\nA\\n2\\nB) quanto grade horizontal
    (1 2 3 ... 20\\nA B C ... E).
    """
    doc = pymupdf.open(gab_path)
    full_text = "\n".join(pg.get_text("text") for pg in doc)
    lines = [l.strip() for l in full_text.splitlines() if l.strip()]

    header_re = re.compile(
        r"(?:\s[-–]\s*(?:PROVA\s+)?(?:TIPO\s*[1-5]|1|2|3|4|5)\s*(?:[-–]\s*Turno|\s*$)|"
        r"(?:PROVA\s+)?TIPO\s*[1-5]\s*[-–]?\s*(?:Turno|\s*$)|"
        r"TIPO\s*[1-5]\s*[–-]\s*(?:Cor\s*)?(?:Branca|Verde|Amarela|Azul|Rosa))",
        re.I,
    )

    sections: list[tuple[str, dict[int, str]]] = []
    cur_hdr: str | None = None
    cur_map: dict[int, str] = {}
    pending_num: int | None = None
    pending_nums_row: list[int] = []

    def flush():
        if cur_hdr and len(cur_map) >= 10:
            sections.append((cur_hdr, dict(cur_map)))

    for ln in lines:
        if header_re.search(ln) and len(ln) >= 10 and not re.match(r"^\d+\s+[A-E*]$", ln):
            # Ignora titulos genericos tipo "GABARITO DEFINITIVO - PROVA TIPO 1" sem nome do cargo se logo vier outro
            if re.match(r"^(?:gabarito|concurso|edital|p[aá]gina)\b", ln, re.I):
                continue
            flush()
            cur_hdr = ln
            cur_map = {}
            pending_num = None
            pending_nums_row = []
            continue
        if cur_hdr is None:
            continue

        # Caso 1: pares inline "1 A 2 B ..."
        pairs = re.findall(r"\b(\d{1,3})\s+([A-E*]|ANULADA)\b", ln, re.I)
        if len(pairs) >= 1 and not pending_nums_row:
            # Garante que nao e apenas um numero isolado
            if re.fullmatch(r"(?:\d{1,3}\s+(?:[A-E*]|ANULADA)\s*)+", ln, re.I):
                for n_s, ans in pairs:
                    n = int(n_s)
                    if 1 <= n <= 120:
                        cur_map[n] = "*" if ans.upper() in ("*", "ANULADA") else ans.upper()
                pending_num = None
                continue

        # Caso 2: grade horizontal (uma linha ou sequencia de numeros seguida por sequencia de letras)
        if re.match(r"^\d{1,3}$", ln):
            n = int(ln)
            if 1 <= n <= 120:
                if pending_num is None and not pending_nums_row:
                    pending_num = n
                elif pending_num is not None and n == pending_num + 1:
                    # Comecou uma linha horizontal de numeros (ex: 1, 2, 3, ...)
                    pending_nums_row = [pending_num, n]
                    pending_num = None
                elif pending_nums_row and n == pending_nums_row[-1] + 1:
                    pending_nums_row.append(n)
                else:
                    pending_num = n
                    pending_nums_row = []
            continue

        if re.match(r"^([A-E*]|ANULADA|–|-)$", ln, re.I):
            ans = ln.upper()
            val = "*" if ans in ("*", "ANULADA", "–", "-") else ans
            if pending_nums_row:
                cur_map[pending_nums_row.pop(0)] = val
            elif pending_num is not None:
                cur_map[pending_num] = val
                pending_num = None
            continue

        # Caso 2b: linha com varios numeros separados por espaco "1 2 3 4 ..."
        toks = ln.split()
        if len(toks) >= 4 and all(re.match(r"^\d{1,3}$", t) for t in toks):
            pending_nums_row = [int(t) for t in toks if 1 <= int(t) <= 120]
            pending_num = None
            continue
        if pending_nums_row and len(toks) >= 4 and all(re.match(r"^([A-E*]|–|-)$", t, re.I) for t in toks):
            for t in toks:
                if pending_nums_row:
                    cur_map[pending_nums_row.pop(0)] = "*" if t in ("*", "–", "-") else t.upper()
            continue

    flush()
    if not sections:
        return None, "nenhuma_secao_gabarito_encontrada"

    def tokens(s: str) -> set[str]:
        return {w for w in norm_text(s).split() if len(w) >= 3 and w not in STOP_WORDS}

    hint_toks = tokens(cargo_hint)
    cover_toks = tokens(cover_text[:1800])

    t1_sections = [s for s in sections if not re.search(r"(?:tipo\s*[2345]\b|-\s*[2345]\s*-)", s[0], re.I)]
    pool = t1_sections if t1_sections else sections

    scored: list[tuple[int, str, dict[int, str]]] = []
    for hdr, mp in pool:
        ht = tokens(hdr)
        sc = 10 * len(hint_toks & ht) + 2 * len(cover_toks & ht)
        if re.search(r"(tipo\s*1\b|-\s*1\s*-|branca)", hdr, re.I):
            sc += 5
        if re.search(r"\b(tecnico|assistente|auxiliar|medio|agente\s+de\s+apoio)\b", norm_text(hdr)) and not re.search(
            r"\b(tecnico|assistente|auxiliar|medio|agente\s+de\s+apoio)\b", norm_text(cargo_hint)
        ):
            sc -= 30
        scored.append((sc, hdr, mp))

    scored.sort(key=lambda x: x[0], reverse=True)
    best_sc, best_hdr, best_map = scored[0]
    if len(pool) > 1 and best_sc < 8:
        return None, f"gabarito_ambiguo (best='{best_hdr}' sc={best_sc})"
    return best_map, best_hdr


def load_existing_hashes() -> set[str]:
    hashes: set[str] = set()
    if os.path.exists("app/data/questoes.json"):
        d = json.load(open("app/data/questoes.json", encoding="utf-8"))
        for q in d.get("questoes", []):
            if q.get("hash"):
                hashes.add(q["hash"])
    for fp in glob.glob("staging/provas/*.json"):
        try:
            d = json.load(open(fp, encoding="utf-8"))
            for q in d.get("questoes", []):
                if q.get("hash"):
                    hashes.add(q["hash"])
        except Exception:
            pass
    return hashes


def process_exam(entry: dict[str, Any], existing_hashes: set[str], tema6_scan_only: bool = False) -> dict[str, Any]:
    pid = entry["prova_id"]
    p_path = f"raw_pdfs/{pid}_prova.pdf"
    g_path = f"raw_pdfs/{pid}_gabarito.pdf"

    ok_p, msg_p = download_if_needed(entry["url_prova"], p_path)
    if not ok_p:
        log_fail(pid, f"download_prova: {msg_p}")
        return {"ok": False, "prova_id": pid}
    ok_g, msg_g = download_if_needed(entry["url_gabarito"], g_path)
    if not ok_g:
        log_fail(pid, f"download_gabarito: {msg_g}")
        return {"ok": False, "prova_id": pid}

    try:
        doc_p = pymupdf.open(p_path)
    except Exception as e:
        log_fail(pid, f"open_prova_pdf: {e}")
        return {"ok": False, "prova_id": pid}

    if len(doc_p) < 3:
        log_fail(pid, f"pdf_poucas_paginas ({len(doc_p)})")
        return {"ok": False, "prova_id": pid}

    # Fail-fast: PDF escaneado sem texto selecionavel
    sample_chars = sum(len(doc_p[i].get_text("text").strip()) for i in range(min(4, len(doc_p))))
    if sample_chars < 400:
        log_fail(pid, f"pdf_sem_texto_selecionavel ({sample_chars} chars)")
        return {"ok": False, "prova_id": pid}

    cover_text = doc_p[0].get_text("text")
    pt_lines, status = extract_portuguese_block(doc_p)
    if pt_lines is None:
        log_fail(pid, status)
        return {"ok": False, "prova_id": pid}

    # Checa presenca de termos de dicionario/verbete (Frente B)
    full_pt_plain = re.sub(r"</?u>", "", "\n".join(x[0] for x in pt_lines))
    t6_hits = TEMA6_KW_RE.findall(full_pt_plain)
    if tema6_scan_only:
        print(f"[SCAN B] {pid:28s} | tema6_hits={len(t6_hits)} | terms={sorted(set(h.lower() for h in t6_hits))}")
        return {"ok": bool(t6_hits), "prova_id": pid, "tema6_hits": len(t6_hits)}

    textos_base, raw_qs = parse_questions_and_texts(pid, pt_lines)
    if len(raw_qs) < 4:
        log_fail(pid, f"poucas_questoes_extraidas ({len(raw_qs)})")
        return {"ok": False, "prova_id": pid}

    # Cruza gabarito
    gab_map, gab_hdr = parse_gabarito_pdf(g_path, entry["cargo_label"], cover_text)
    if gab_map is None:
        log_fail(pid, gab_hdr)
        return {"ok": False, "prova_id": pid}

    # Verifica cobertura >= 80%
    matched = sum(1 for q in raw_qs if q["numero_original"] in gab_map)
    if matched / len(raw_qs) < 0.80:
        log_fail(pid, f"cobertura_gabarito_baixa ({matched}/{len(raw_qs)} em '{gab_hdr}')")
        return {"ok": False, "prova_id": pid}

    # Monta questoes validas
    valid_qs: list[dict[str, Any]] = []
    skipped: dict[str, int] = {}
    used_tb: set[str] = set()
    local_hashes: set[str] = set()

    def skip(reason: str):
        skipped[reason] = skipped.get(reason, 0) + 1

    # Inferir nome legivel do cargo pela capa ou pelo label
    cargo_clean = re.sub(r"\s*-\s*Tipo\s*1.*$", "", entry["cargo_label"], flags=re.I).strip()
    prova_nome = f"{entry['orgao']} - {cargo_clean}" if cargo_clean and cargo_clean.lower() not in ("tipo 1",) else entry["orgao"]

    for q in raw_qs:
        num = q["numero_original"]
        ans = gab_map.get(num)
        if not ans:
            skip("sem_gabarito")
            continue
        if ans == "*":
            skip("anulada")
            continue
        if ans not in q["alternativas"]:
            skip("gabarito_fora_alternativas")
            continue
        enun = q["enunciado"]
        alts = q["alternativas"]
        blob_plain = re.sub(r"</?u>", "", enun + " " + " ".join(alts.values()))
        if q.get("has_img_near") or VISUAL_ABSENT_RE.search(blob_plain):
            skip("imagem_ou_quadro")
            continue
        # Se pede sublinhado mas nenhum <u> foi capturado na questao
        if UNDERLINE_CUE_RE.search(enun) and "<u>" not in enun and all("<u>" not in v for v in alts.values()):
            skip("sublinhado_ausente")
            continue
        # Checa qualidade minima
        if len(re.sub(r"</?u>", "", enun)) < 18 or any(len(re.sub(r"</?u>", "", v)) < 2 for v in alts.values()):
            skip("texto_curto_invalido")
            continue

        h = make_hash(enun)
        if h in existing_hashes or h in local_hashes:
            skip("duplicata_hash")
            continue
        local_hashes.add(h)

        tb_id = q["texto_base_id"]
        if tb_id and tb_id in textos_base:
            used_tb.add(tb_id)
        else:
            tb_id = None

        is_t6_candidate = bool(TEMA6_KW_RE.search(blob_plain))
        valid_qs.append({
            "id": f"{pid}_Q{num:02d}",
            "hash": h,
            "prova": prova_nome,
            "ano": int(entry["ano"]),
            "nivel": "superior",
            "numero_original": num,
            "texto_base_id": tb_id,
            "enunciado": enun,
            "alternativas": alts,
            "gabarito": ans,
            "gabarito_status": entry["gabarito_status"],
            "tema_id": None,
            "tema_slug": None,
            "tema_nome": None,
            "subtemas": [],
            "comentario": "",
            "sublinhado_recuperado": False,
            "arquivo_origem": os.path.basename(p_path),
            "tema6_candidate": is_t6_candidate,
        })

    if not valid_qs:
        log_fail(pid, f"zero_questoes_validas_pos_filtro (skipped={skipped})")
        return {"ok": False, "prova_id": pid}

    # Mantem apenas textos_base efetivamente usados
    kept_tb = {k: v for k, v in textos_base.items() if k in used_tb}
    out_obj = {
        "prova_id": pid,
        "orgao": entry["orgao"],
        "ano": int(entry["ano"]),
        "frente": entry["frente"],
        "gabarito_status": entry["gabarito_status"],
        "gabarito_header_matched": gab_hdr,
        "url_prova": entry["url_prova"],
        "url_gabarito": entry["url_gabarito"],
        "skipped": skipped,
        "textos_base": kept_tb,
        "questoes": valid_qs,
    }
    os.makedirs("staging/provas", exist_ok=True)
    out_path = f"staging/provas/{pid}.json"
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out_obj, fh, ensure_ascii=False, indent=2)

    existing_hashes.update(local_hashes)
    t6_cnt = sum(1 for q in valid_qs if q["tema6_candidate"])
    print(f"[SAVED {entry['frente']}] {pid:28s} | {len(valid_qs):2d} qts (T6_cand={t6_cnt}) | tb={len(kept_tb)} | {entry['gabarito_status']} | gab='{gab_hdr[:45]}' | skip={skipped}")
    return {"ok": True, "prova_id": pid, "count": len(valid_qs), "t6_cand": t6_cnt}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", nargs="*", help="Lista especifica de prova_id da staging/queue.json")
    ap.add_argument("--frente", choices=["A", "B"])
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--tema6-scan-only", action="store_true")
    args = ap.parse_args()

    queue = json.load(open("staging/queue.json", encoding="utf-8"))["items"]
    if args.ids:
        id_set = set(args.ids)
        targets = [x for x in queue if x["prova_id"] in id_set]
    elif args.frente:
        targets = [x for x in queue if x["frente"] == args.frente]
    else:
        targets = queue

    existing = load_existing_hashes()
    ok_cnt = 0
    total_q = 0
    for e in targets:
        if ok_cnt >= args.limit:
            break
        if not args.tema6_scan_only and os.path.exists(f"staging/provas/{e['prova_id']}.json"):
            print(f"[SKIP EXIST] {e['prova_id']}")
            continue
        res = process_exam(e, existing, tema6_scan_only=args.tema6_scan_only)
        if res["ok"]:
            ok_cnt += 1
            total_q += res.get("count", 0)
    print(f"\nResumo execucao: {ok_cnt} provas OK, {total_q} questoes novas salvas em staging/provas/")


if __name__ == "__main__":
    main()
