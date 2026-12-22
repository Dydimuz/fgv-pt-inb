"""Extrator multi-materias FGV em PDF (layout 2 colunas + gabarito oficial).

Reaproveita o motor vetorial de scripts/parse_fgv_pdf.py para extrair blocos especificos de:
1) Normas (Temas 1, 2, 4, 5, 6 de PDFs locais 2024-2026 + Tema 3 de AMAZUL 2025).
2) Geologia FGV (lacunas de Mineralogia, Topografia, Cartografia, Geodesia: MPU 2025 + CPRM 2025).
3) Ingles (max 3 provas FGV 2024-2026 -> teto ~30 questoes).

Respeita FAIL-FAST e salva cada prova incrementalmente em staging/{normas,geologia_fgv,ingles}/.
"""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Any

import pymupdf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import parse_fgv_pdf as pp


def log_normas_fail(tag: str, reason: str) -> None:
    os.makedirs("staging", exist_ok=True)
    with open("staging/failed_normas.log", "a", encoding="utf-8") as fh:
        fh.write(f"[{tag}] {reason}\n")
    print(f"[FAIL-FAST {tag}] {reason}")


def extract_all_questions_from_pdf(
    doc: pymupdf.Document,
    start_page_idx: int = 1,
    end_page_idx: int | None = None,
) -> list[dict[str, Any]]:
    """Extrai todas as questoes numeradas em layout 2 colunas dentro do intervalo de paginas."""
    if end_page_idx is None:
        end_page_idx = len(doc)

    # Junta todas as linhas com indice de pagina e texto puro
    all_lines: list[tuple[str, bool, int]] = []
    for pidx in range(start_page_idx, min(end_page_idx, len(doc))):
        pg = doc[pidx]
        if len(pg.get_text("text").strip()) < 30:
            continue
        for _col, _y0, _x0, txt, img_near in pp.extract_page_lines_with_underlines(pg):
            all_lines.append((txt, img_near, pidx + 1))

    # Localiza inicio de cada questao (numero isolado 1..100 em ordem crescente)
    q_starts: list[tuple[int, int]] = []
    for i, (txt, _img, _pn) in enumerate(all_lines):
        plain = re.sub(r"</?u>", "", txt).strip()
        if re.match(r"^\d{1,3}$", plain):
            num = int(plain)
            if 1 <= num <= 100:
                if not q_starts:
                    q_starts.append((i, num))
                elif q_starts[-1][1] < num <= q_starts[-1][1] + 5:
                    q_starts.append((i, num))

    out: list[dict[str, Any]] = []
    for qi, (si, qnum) in enumerate(q_starts):
        ei = q_starts[qi + 1][0] if qi + 1 < len(q_starts) else len(all_lines)
        q_slice = all_lines[si + 1 : ei]
        has_img = any(x[1] for x in q_slice)
        # Corta eventual titulo de proxima disciplina colado apos (E)
        alt_e_idx = None
        for idx, (ln, _im, _pn) in enumerate(q_slice):
            if re.match(r"^\s*\([DE]\)\s+", re.sub(r"</?u>", "", ln)):
                alt_e_idx = idx
        if alt_e_idx is not None:
            for idx in range(alt_e_idx + 1, len(q_slice)):
                pl = re.sub(r"</?u>", "", q_slice[idx][0]).strip()
                if pp.NEXT_SUBJECT_RE.match(pl) and len(pl) <= 65:
                    q_slice = q_slice[:idx]
                    break
        q_text = pp.join_wrapped_lines([x[0] for x in q_slice])
        alt_split = pp.split_fgv_alternatives(q_text)
        if alt_split is None:
            continue
        enun, alts = alt_split
        # Remove eventuais residuos curtos de titulo de materia no final de (E)
        if "E" in alts:
            alts["E"] = re.sub(r"\s*(?:RACIOC[IÍ]NIO\s+L[OÓ]GICO|L[IÍ]NGUA\s+INGLESA|CONHECIMENTOS\s+ESPEC[IÍ]FICOS|LEGISLA[CÇ][AÃ]O|DIREITO\s+ADMINISTRATIVO|INFORM[AÁ]TICA|NO[CÇ][OÕ]ES\s+DE).*$", "", alts["E"], flags=re.I).strip()
        # Ignora se parecer dependencia de imagem ou texto longo demais sem contexto
        plain_blob = re.sub(r"</?u>", "", enun + " " + " ".join(alts.values()))
        if has_img or pp.VISUAL_ABSENT_RE.search(plain_blob):
            continue
        if len(re.sub(r"</?u>", "", enun)) < 20 or any(len(re.sub(r"</?u>", "", v)) < 2 for v in alts.values()):
            continue
        out.append({
            "numero_original": qnum,
            "enunciado": enun,
            "alternativas": alts,
            "page": all_lines[si][2],
        })
    return out


def extract_ingles_section(doc: pymupdf.Document) -> tuple[dict[str, dict[str, str]], list[dict[str, Any]]]:
    """Extrai o bloco de Lingua Inglesa (incluindo texto-base principal)."""
    all_lines: list[tuple[str, bool]] = []
    started = False
    for pidx in range(1, len(doc)):
        pg = doc[pidx]
        if len(pg.get_text("text").strip()) < 30:
            continue
        for _col, _y0, _x0, txt, img_near in pp.extract_page_lines_with_underlines(pg):
            plain = re.sub(r"</?u>", "", txt).strip()
            if not started:
                if re.match(r"^\s*(?:L[ií]ngua\s+Inglesa|Ingl[eê]s)\s*$", plain, re.I):
                    started = True
                    continue
                continue
            if len(all_lines) >= 12 and pp.NEXT_SUBJECT_RE.match(plain) and len(plain) <= 60 and not plain.endswith((".", ",", ";", "?", "!")):
                return pp.parse_questions_and_texts("TMP", all_lines)
            all_lines.append((txt, img_near))
    if started and len(all_lines) >= 15:
        return pp.parse_questions_and_texts("TMP", all_lines)
    return {}, []


def parse_amazul_gabarito(gab_path: str, cargo_kw: str) -> tuple[dict[int, str] | None, str]:
    """Parser especifico/tolerante para o PDF de gabarito da AMAZUL 2025."""
    doc = pymupdf.open(gab_path)
    full = "\n".join(pg.get_text("text") for pg in doc)
    # Tenta primeiro o parser padrao
    mp, hdr = pp.parse_gabarito_pdf(gab_path, cargo_kw, "")
    if mp is not None:
        return mp, hdr
    # Fallback: busca direta pela linha do cargo e coleta proximos 60 pares numero/letra
    lines = [l.strip() for l in full.splitlines() if l.strip()]
    idx = -1
    for i, ln in enumerate(lines):
        if cargo_kw.lower() in ln.lower() and not re.match(r"^\d+", ln):
            idx = i
            break
    if idx == -1:
        return None, f"cargo_nao_encontrado ({cargo_kw})"
    gmap: dict[int, str] = {}
    pending = None
    for ln in lines[idx + 1 : idx + 220]:
        if re.match(r"^\d{1,3}$", ln):
            n = int(ln)
            if 1 <= n <= 80:
                pending = n
        elif pending is not None and re.match(r"^([A-E*])$", ln, re.I):
            gmap[pending] = ln.upper()
            pending = None
        elif len(gmap) >= 40 and re.search(r"(tipo\s*1|analista|especialista|engenheiro|t[eé]cnico|operador)", ln, re.I):
            break
    if len(gmap) >= 30:
        return gmap, lines[idx]
    return None, f"poucos_itens_gab ({len(gmap)})"


def save_filtered_exam(
    out_path: str,
    meta: dict[str, Any],
    items: list[dict[str, Any]],
    gab_map: dict[int, str],
    prefix: str,
    materia: str,
    kw_filter: re.Pattern[str] | None = None,
    textos_base: dict[str, Any] | None = None,
) -> int:
    seen_h: set[str] = set()
    kept: list[dict[str, Any]] = []
    used_tb: set[str] = set()

    for q in items:
        num = q["numero_original"]
        ans = gab_map.get(num)
        if not ans or ans == "*" or ans not in q["alternativas"]:
            continue
        blob = q["enunciado"] + " " + " ".join(q["alternativas"].values())
        if kw_filter and not kw_filter.search(re.sub(r"</?u>", "", blob)):
            continue
        h = pp.make_hash(q["enunciado"])
        if h in seen_h:
            continue
        seen_h.add(h)
        tb_id = q.get("texto_base_id")
        if tb_id and textos_base and tb_id in textos_base:
            used_tb.add(tb_id)
        else:
            tb_id = None
        kept.append({
            "id": f"{prefix}_Q{num:02d}",
            "hash": h,
            "materia": materia,
            "banca": meta.get("banca", "FGV"),
            "tipo_questao": "multipla_escolha",
            "prova": meta["prova"],
            "ano": int(meta["ano"]),
            "nivel": "superior",
            "numero_original": num,
            "texto_base_id": tb_id,
            "enunciado": q["enunciado"],
            "alternativas": q["alternativas"],
            "gabarito": ans,
            "gabarito_status": meta.get("gabarito_status", "definitivo"),
            "comentario": "",
            "sublinhado_recuperado": False,
            "arquivo_origem": meta["arquivo_origem"],
        })

    if not kept:
        return 0
    kept_tb = {k: v for k, v in (textos_base or {}).items() if k in used_tb}
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    json.dump({**meta, "textos_base": kept_tb, "questoes": kept}, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return len(kept)


def main() -> None:
    os.makedirs("staging/normas", exist_ok=True)
    os.makedirs("staging/geologia_fgv", exist_ok=True)
    os.makedirs("staging/ingles", exist_ok=True)

    # 1) Downloads diretos de PDFs oficiais FGV (AMAZUL 2025 + CPRM 2025 Geologia/Cartografia/Geoprocessamento)
    remote_specs = [
        # Normas Tema 3 (Seguranca Nuclear / Protecao Radiologica)
        ("AMAZUL_2025_RADIOPROT", "https://conhecimento.fgv.br/sites/default/files/concursos/ok-especialista-de-radioprotecao-cnse231-tipo-1.pdf", "https://conhecimento.fgv.br/sites/default/files/concursos/gabarito-oficial-preliminar-amazul-tecnicoanalistaespecialistaok.pdf", "Especialista de Radioproteção", 2025, "preliminar", "AMAZUL - Especialista de Radioproteção"),
        ("AMAZUL_2025_ENG_NUC", "https://conhecimento.fgv.br/sites/default/files/concursos/ok-engenheiro-nuclear-cnse229-tipo-1.pdf", "https://conhecimento.fgv.br/sites/default/files/concursos/gabarito-oficial-preliminar-amazul-tecnicoanalistaespecialistaok.pdf", "Engenheiro Nuclear", 2025, "preliminar", "AMAZUL - Engenheiro Nuclear"),
        # Geologia FGV (Temas 2, 3, 4, 5: Cartografia, Topografia, Geodesia, Mineralogia)
        ("CPRM_2025_CARTO", "https://conhecimento.fgv.br/sites/default/files/concursos/analista-em-geociencias-cartografia-cns02e07-tipo-1.pdf", "https://conhecimento.fgv.br/sites/default/files/concursos/gabarito-definitivo-cprm.pdf", "Analista em Geociências - Cartografia", 2025, "definitivo", "CPRM - Analista em Geociências (Cartografia)"),
        ("CPRM_2025_GEOPROC", "https://conhecimento.fgv.br/sites/default/files/concursos/analista-em-geociencias-geoprocessamento-cns02e22-tipo-1.pdf", "https://conhecimento.fgv.br/sites/default/files/concursos/gabarito-definitivo-cprm.pdf", "Analista em Geociências - Geoprocessamento", 2025, "definitivo", "CPRM - Analista em Geociências (Geoprocessamento)"),
        ("CPRM_2025_GEO_ORD", "https://conhecimento.fgv.br/sites/default/files/concursos/pesquisador-em-geociencias-geologia-ordenamento-territorial-area-de-risco-cns01e03-tipo-1.pdf", "https://conhecimento.fgv.br/sites/default/files/concursos/gabarito-definitivo-cprm.pdf", "Pesquisador em Geociências - Geologia - Ordenamento Territorial", 2025, "definitivo", "CPRM - Pesquisador em Geociências (Ordenamento)"),
        ("CPRM_2025_GEO_SED", "https://conhecimento.fgv.br/sites/default/files/concursos/pesquisador-em-geociencias-geologia-sedimentologia-estratigrafia-e-analise-tectonica-de-bacias-sedimentares-cns01e04-tipo-1.pdf", "https://conhecimento.fgv.br/sites/default/files/concursos/gabarito-definitivo-cprm.pdf", "Pesquisador em Geociências - Geologia - Sedimentologia", 2025, "definitivo", "CPRM - Pesquisador em Geociências (Sedimentologia)"),
    ]

    for pid, p_url, g_url, cargo_kw, ano, g_status, prova_nome in remote_specs:
        p_path = f"raw_pdfs/{pid}_prova.pdf"
        g_path = f"raw_pdfs/{pid}_gabarito.pdf"
        ok_p, mp = pp.download_if_needed(p_url, p_path)
        ok_g, mg = pp.download_if_needed(g_url, g_path)
        if not (ok_p and ok_g):
            log_normas_fail(pid, f"download p={mp} g={mg}")
            continue

        doc = pymupdf.open(p_path)
        if pid.startswith("AMAZUL"):
            gab_map, hdr = parse_amazul_gabarito(g_path, cargo_kw)
        else:
            gab_map, hdr = pp.parse_gabarito_pdf(g_path, cargo_kw, doc[0].get_text("text"))
        if gab_map is None:
            log_normas_fail(pid, f"gabarito: {hdr}")
            continue

        all_qs = extract_all_questions_from_pdf(doc, start_page_idx=1)
        if pid.startswith("AMAZUL"):
            # Tema 3 (seguranca_nuclear: ANSN, CNEN, NN 3.01, radioprotecao, ALARA, dose, seguranca nuclear)
            nuc_re = re.compile(
                r"\b(cnen|ansn|nn[\s-]*3\.01|ne[\s-]*1\.04|prote[cç][aã]o\s+radiol[oó]gica|radioprote[cç][aã]o|"
                r"alara|justifica[cç][aã]o|otimiza[cç][aã]o|limita[cç][aã]o\s+de\s+dose|dose\s+(?:efetiva|equivalente|absorvida)|"
                r"sievert|becquerel|gray\b|rejeito\w*\s+radioativ|material\s+nuclear|instala[cç][aã]o\s+nuclear|"
                r"seguran[cç]a\s+nuclear|supervisor\s+de\s+radioprote|expos[ií][cç][aã]o\s+(?:ocupacional|m[eé]dica|do\s+p[uú]blico)|"
                r"monitora[cç][aã]o\s+individual|blindagem|descontamina[cç][aã]o|licenciamento\s+nuclear|lei\s*14\.?222)\b",
                re.I,
            )
            cnt = save_filtered_exam(
                f"staging/normas/{pid}.json",
                {"prova_id": pid, "prova": prova_nome, "ano": ano, "banca": "FGV", "gabarito_status": g_status, "gabarito_header": hdr, "arquivo_origem": os.path.basename(p_path)},
                all_qs, gab_map, f"NORM_FGV_{pid}", "normas", kw_filter=nuc_re
            )
            print(f"[NORMAS-T3] {pid}: {cnt} questoes (de {len(all_qs)} extraidas) | gab='{hdr[:45]}'")
        else:
            # Geologia FGV (Temas 2, 3, 4, 5 + 1, 6, 7)
            geo_re = re.compile(
                r"\b(mineral|cristal|silicato|quartzo|feldspato|clivagem|mohs|birrefring|pleocro|gemina|polimorf|"
                r"topograf|nivelamento|taqueom|planim[eé]tr|altim[eé]tr|teodolito|esta[cç][aã]o\s+total|curvas?\s+de\s+n[ií]vel|azimute|rumo|"
                r"cartograf|proje[cç][aã]o|mercator|\butm\b|coordenadas?\s+geogr|escala\s+(?:num|gr[aá]f|1:|cartogr)|carta\s+topogr|"
                r"geod[eé]si|sirgas|datum|datuns|sad[\s-]*69|wgs[\s-]*84|\bgnss\b|\bgps\b|elipsoide|geoide|sgb\b|"
                r"[ií]gne[ao]|magm[aá]tic|streckeisen|iugs|cipw|pirocl[aá]stic|vulcan|granito|basalto|"
                r"sediment|intemperismo|granulometr|wentworth|arenito|folhelho|carbonat|eros[aã]o|deposi[cç][aã]o|"
                r"aqu[ií]fero|hidrogeol|fre[aá]tic|tect[oô]nic|placas)\b",
                re.I,
            )
            cnt = save_filtered_exam(
                f"staging/geologia_fgv/{pid}.json",
                {"prova_id": pid, "prova": prova_nome, "ano": ano, "banca": "FGV", "gabarito_status": g_status, "gabarito_header": hdr, "arquivo_origem": os.path.basename(p_path)},
                all_qs, gab_map, f"GEO_FGV_{pid}", "geologia", kw_filter=geo_re
            )
            print(f"[GEO-FGV]   {pid}: {cnt} questoes (de {len(all_qs)} extraidas) | gab='{hdr[:45]}'")

    # 2) Geologia FGV de MPU 2025 Perito em Geologia (ja local!)
    if os.path.exists("raw_pdfs/FGV_2025_MPU_prova.pdf"):
        doc = pymupdf.open("raw_pdfs/FGV_2025_MPU_prova.pdf")
        gab_map, hdr = pp.parse_gabarito_pdf("raw_pdfs/FGV_2025_MPU_gabarito.pdf", "Analista do MPU - Perito em Geologia", doc[0].get_text("text"))
        if gab_map:
            all_qs = extract_all_questions_from_pdf(doc, start_page_idx=12)
            cnt = save_filtered_exam(
                "staging/geologia_fgv/MPU_2025_GEO.json",
                {"prova_id": "MPU_2025_GEO", "prova": "MPU - Perito em Geologia", "ano": 2025, "banca": "FGV", "gabarito_status": "definitivo", "gabarito_header": hdr, "arquivo_origem": "FGV_2025_MPU_prova.pdf"},
                all_qs, gab_map, "GEO_FGV_MPU_2025", "geologia"
            )
            print(f"[GEO-FGV]   MPU_2025_GEO: {cnt} questoes (de {len(all_qs)} extraidas)")

    # 3) Normas Temas 1, 2, 4, 5, 6 dos PDFs FGV 2024-2026 ja baixados localmente!
    normas_re = re.compile(
        r"\b(art\.\s*37|lei\s*(?:n[º°o.]*\s*)?(?:9\.?784|12\.?846|11\.?129|8\.?429|14\.?230|12\.?527|13\.?709|6\.?938|12\.?305|9\.?605|14\.?133)|"
        r"anticorrup[cç][aã]o|improbidade|lei\s+de\s+acesso\s+[àa]\s+informa|conflito\s+de\s+interesses|"
        r"governan[cç]a\s+corporativa|integridade|compliance|codigo\s+de\s+[eé]tica|processo\s+administrativo|"
        r"\blgpd\b|dados\s+pessoais|dados\s+sens[ií]veis|controlador|encarregado|dpo\b|seguran[cç]a\s+da\s+informa[cç][aã]o|"
        r"phishing|ransomware|malware|criptografia|autentica[cç][aã]o|firewall|backup|"
        r"nr[\s-]*0?1\b|\bgro\b|\bpgr\b|gerenciamento\s+de\s+riscos\s+ocupacionais|preven[cç][aã]o\s+de\s+acidentes|epi\b|cipa\b|"
        r"pnma|pol[ií]tica\s+nacional\s+do\s+meio\s+ambiente|licenciamento\s+ambiental|eia\b|rima\b|"
        r"res[ií]duos\s+s[oó]lidos|res[ií]duos\s+industriais|sustentabilidade|log[ií]stica\s+reversa|poluidor-pagador|"
        r"iso\s*9001|iso\s*14001|ciclo\s+pdca|gest[aã]o\s+da\s+qualidade|gest[aã]o\s+de\s+processos|bpm\b|six\s+sigma|5s\b)\b",
        re.I,
    )

    local_normas = [
        ("FGV_2026_DATAPREV", "Analista de Processamento", 2026, "DATAPREV - Analista de Processamento", 7),
        ("FGV_2024_DATAPREV", "Engenheiro de Segurança do Trabalho", 2024, "DATAPREV - Eng. Segurança do Trabalho", 6),
        ("FGV_2026_TJ_SC", "Analista Administrativo", 2026, "TJ-SC - Analista Administrativo", 6),
        ("FGV_2025_TJ_RS", "Analista do Poder Judiciário - Área Administrativa", 2025, "TJ-RS - Analista Administrativo", 8),
        ("FGV_2025_CPRM", "Pesquisador em Geociências - Engenharia Ambiental", 2025, "CPRM - Pesq. Geociências (Eng. Ambiental)", 7),
        ("FGV_2024_IPHAN", "Analista Ambiental", 2024, "IPHAN - Analista Ambiental", 5),
        ("FGV_2025_TCE_PE", "Analista de Controle Externo-Contas Públicas", 2025, "TCE-PE - Analista de Controle Externo", 6),
        ("FGV_2025_SEAP_PR", "Auditor Fiscal", 2025, "SEAP-PR - Auditor Fiscal", 7),
        ("FGV_2025_DPE_RO", "Analista de Redes e Comunicação de Dados", 2025, "DPE-RO - Analista", 4),
        ("FGV_2026_MP_ES", "Agente Especializado - Engenheiro de Dados", 2026, "MP-ES - Engenheiro de Dados", 4),
    ]
    for pid, cargo_kw, ano, prova_nome, sp in local_normas:
        p_path = f"raw_pdfs/{pid}_prova.pdf"
        g_path = f"raw_pdfs/{pid}_gabarito.pdf"
        if not (os.path.exists(p_path) and os.path.exists(g_path)):
            continue
        doc = pymupdf.open(p_path)
        gab_map, hdr = pp.parse_gabarito_pdf(g_path, cargo_kw, doc[0].get_text("text"))
        if gab_map is None:
            log_normas_fail(pid, f"gabarito_local: {hdr}")
            continue
        all_qs = extract_all_questions_from_pdf(doc, start_page_idx=sp)
        cnt = save_filtered_exam(
            f"staging/normas/{pid}.json",
            {"prova_id": pid, "prova": prova_nome, "ano": ano, "banca": "FGV", "gabarito_status": "definitivo", "gabarito_header": hdr, "arquivo_origem": os.path.basename(p_path)},
            all_qs, gab_map, f"NORM_{pid}", "normas", kw_filter=normas_re
        )
        print(f"[NORMAS]    {pid}: {cnt} questoes (de {len(all_qs)} extraidas)")

    # 4) Ingles (opcional — ate 3 provas FGV 2024-2026 -> max 30 questoes)
    ing_targets = [
        ("FGV_2026_DATAPREV", "Analista de Processamento", 2026, "DATAPREV - Analista de Processamento"),
        ("FGV_2025_CPRM", "Pesquisador em Geociências - Engenharia Ambiental", 2025, "CPRM - Pesq. Geociências (Eng. Ambiental)"),
        ("FGV_2024_DATAPREV", "Engenheiro de Segurança do Trabalho", 2024, "DATAPREV - Eng. Segurança do Trabalho"),
    ]
    ing_total = 0
    for pid, cargo_kw, ano, prova_nome in ing_targets:
        if ing_total >= 30:
            break
        p_path = f"raw_pdfs/{pid}_prova.pdf"
        g_path = f"raw_pdfs/{pid}_gabarito.pdf"
        if not (os.path.exists(p_path) and os.path.exists(g_path)):
            continue
        doc = pymupdf.open(p_path)
        gab_map, hdr = pp.parse_gabarito_pdf(g_path, cargo_kw, doc[0].get_text("text"))
        if gab_map is None:
            continue
        tbs, qs = extract_ingles_section(doc)
        # Re-prefixa textos_base para nao colidir com portugues.json!
        new_tbs = {}
        tb_remap = {}
        for k, v in tbs.items():
            nk = f"ING_{pid}_{k.split('_')[-1]}"
            new_tbs[nk] = v
            tb_remap[k] = nk
        for q in qs:
            if q.get("texto_base_id") in tb_remap:
                q["texto_base_id"] = tb_remap[q["texto_base_id"]]
        cnt = save_filtered_exam(
            f"staging/ingles/{pid}.json",
            {"prova_id": f"ING_{pid}", "prova": prova_nome, "ano": ano, "banca": "FGV", "gabarito_status": "definitivo", "gabarito_header": hdr, "arquivo_origem": os.path.basename(p_path)},
            qs, gab_map, f"ING_{pid}", "ingles", textos_base=new_tbs
        )
        ing_total += cnt
        print(f"[INGLES]    {pid}: {cnt} questoes | tb={len(new_tbs)}")


if __name__ == "__main__":
    main()
