"""Descobre e verifica pares reais (Prova Tipo 1 + Gabarito) em conhecimento.fgv.br.

Salva a fila verificada em staging/queue.json e falhas em staging/failed_exams.log.
Respeita regra FAIL-FAST: 1 tentativa por URL com timeout curto.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any
from urllib.parse import urljoin

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36"
}

# Prioridade Frente A: 2026/2025 estatais, pesquisa, agencias, mineracao/geologia, engenharia, analistas
FRENTE_A_SLUGS = [
    ("amazul", 2025, "AMAZUL"),
    ("cprm", 2025, "CPRM"),
    ("spaguas26", 2026, "SP-AGUAS"),
    ("dataprev26", 2026, "DATAPREV"),
    ("navbrasil26", 2026, "NAV-BRASIL"),
    ("agesan25", 2025, "AGESAN"),
    ("tcepe", 2025, "TCE-PE"),
    ("tcesc26", 2026, "TCE-SC"),
    ("mpes26", 2026, "MP-ES"),
    ("rfb26", 2026, "RFB"),
    ("ebserh26", 2026, "EBSERH"),
    ("alero25", 2025, "ALE-RO"),
    ("aleam25", 2025, "ALE-AM"),
    ("alerj2025", 2025, "ALERJ"),
    ("dperj2026", 2026, "DPE-RJ"),
    ("tjscservidor26", 2026, "TJ-SC"),
    ("tjrjservidores25", 2025, "TJ-RJ"),
    ("tjpr25", 2025, "TJ-PR"),
    ("tjgo2025", 2025, "TJ-GO"),
    ("tjto25", 2025, "TJ-TO"),
    ("tjce25", 2025, "TJ-CE"),
    ("tjrs25", 2025, "TJ-RS"),
    ("cgesp2025", 2025, "CGE-SP"),
    ("dpero25", 2025, "DPE-RO"),
    ("mpgo25", 2025, "MP-GO"),
    ("mprj2025", 2025, "MP-RJ"),
    ("pcpr26", 2026, "PC-PR"),
    ("pcpi25", 2025, "PC-PI"),
    ("pms2026", 2026, "PREF-SALVADOR"),
    ("prefeiturademacae26", 2026, "PREF-MACAE"),
    ("tjpb26", 2026, "TJ-PB"),
    ("seappr25", 2025, "SEAP-PR"),
    ("mpu2025", 2025, "MPU"),
    ("epe24", 2024, "EPE"),
    ("inpe23", 2023, "INPE"),
    ("dataprev24", 2024, "DATAPREV"),
    ("adab24", 2024, "ADAB"),
    ("psabdi", 2025, "ABDI"),
    ("agenersa2022", 2022, "AGENERSA"),
]

# Prioridade Frente B: caca cirurgica ao Tema 6 (dicionarios / verbetes) em provas 2022-2024
FRENTE_B_SLUGS = [
    ("pcam21", 2022, "PC-AM"),
    ("mpsp", 2023, "MPE-SP"),
    ("prefvitoria", 2024, "PREF-VITORIA"),
    ("semevitoria24", 2024, "SEME-VITORIA"),
    ("mpgo22", 2022, "MP-GO"),
    ("senado22", 2022, "SENADO"),
    ("tcees22", 2022, "TCE-ES"),
    ("rfb22", 2022, "RFB"),
    ("cgmrj23", 2023, "CGM-RJ"),
    ("csjt23", 2023, "CSJT"),
    ("alesc23", 2023, "ALESC"),
    ("alema23", 2023, "ALE-MA"),
    ("cgesc22", 2022, "CGE-SC"),
    ("sefazam22", 2022, "SEFAZ-AM"),
    ("sefazes22", 2022, "SEFAZ-ES"),
    ("tjdft22", 2022, "TJDFT"),
    ("tjpe22", 2022, "TJ-PE"),
    ("tjto22", 2022, "TJ-TO"),
    ("mpsc22", 2022, "MP-SC"),
    ("pcmg24", 2024, "PC-MG"),
    ("tcerr24", 2024, "TCE-RR"),
    ("trt24", 2024, "TRT-24"),
    ("tjam24", 2024, "TJ-AM"),
    ("cage-rs2024", 2024, "CAGE-RS"),
    ("iphan24", 2024, "IPHAN"),
]

# Evita cargos de nivel medio, professor de portugues/letras, medico especifico, etc.
EXCLUDED_LINK_RE = re.compile(
    r"(professor.*portugu|letras|pedagog|n[ií]vel\s*m[eé]dio|fundamental|"
    r"t[eé]cnico|assistente|auxiliar|agente\s*de\s*apoio|motorista|merendeir|"
    r"guarda\s*municipal|soldado|bombeiro|edital|retifica|cronograma|resultado|"
    r"convoca|loca(?:l|is)\s*de\s*prova|homologa|isenc|isen[cç]|recurso|deferid|"
    r"indeferid|inscrit|demanda|concorr|nota|discursiv|reda[cç][aã]o|pr[aá]tic|"
    r"t[ií]tulo|heteroidentifica|per[ií]cia|taf|psicot|exame\s*m[eé]dic|"
    r"avalia[cç][aã]o|comunicado|errata|aviso|ata\b|estat[ií]stica|"
    r"sub\s*judice|subj[uú]dice|curso\s*de\s*forma|formacao|gabarito\s*comentado|"
    r"tipo\s*[2345]\b|tipo-[2345]\b|cor\s*(?:verde|amarela|azul|rosa|cinza)|"
    r"ampliad|braille|libras|ledor|caderno\s*especial)",
    re.I,
)

PREFERRED_CARGO_RE = re.compile(
    r"(ge[oó]log|geoci[eê]nc|miner|ambiental|nuclear|radioprot|engenheir|"
    r"pesquisad|especialista|cientist|analista|auditor|economist|estat[ií]st|"
    r"qu[ií]mic|f[ií]sic|bi[oó]log|arquitet|consultor|superior|oficial|"
    r"administrador|contador|delegado|perito|investigador|escriv|defensor|"
    r"procurador|controlador|gestor)",
    re.I,
)

GAB_DEF_RE = re.compile(
    r"(gabarito.*definitiv|definitiv.*gabarito|p[oó]s[- ]?recurso|gabarito\s*final|"
    r"gabaritos?\s*definitivos?)",
    re.I,
)
GAB_PREL_RE = re.compile(r"(gabarito|gabaritos)", re.I)


def fetch_html(url: str, timeout: int = 12) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def verify_pdf_url(url: str, timeout: int = 10) -> tuple[bool, str]:
    try:
        req = urllib.request.Request(url, headers={**HEADERS, "Range": "bytes=0-1023"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status not in (200, 206):
                return False, f"HTTP {resp.status}"
            head = resp.read(16)
            ct = (resp.headers.get("Content-Type") or "").lower()
            if head.startswith(b"%PDF-") or "pdf" in ct:
                return True, f"OK {resp.status}"
            return False, f"not_pdf ct={ct}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def extract_anchors(html: str, base_url: str) -> list[tuple[str, str]]:
    anchors = []
    for m in re.finditer(r'<a[^>]+href=["\']([^"\']+\.pdf[^"\']*)["\'][^>]*>(.*?)</a>', html, re.I | re.S):
        href = urljoin(base_url, m.group(1).strip())
        label = re.sub(r"<[^>]+>", " ", m.group(2))
        label = re.sub(r"\s+", " ", label).strip()
        anchors.append((href, label))
    return anchors


def score_prova_link(href: str, label: str) -> int:
    blob = f"{label} {href.split('/')[-1]}"
    if GAB_PREL_RE.search(blob):
        return -999
    if EXCLUDED_LINK_RE.search(blob):
        return -999
    # Precisa parecer uma prova objetiva
    if not re.search(r"(tipo[\s_-]*1|branca|prova\s*objetiva|caderno|prova)", blob, re.I):
        # Ainda aceita se tiver cargo preferencial claro no nome do arquivo PDF
        if not PREFERRED_CARGO_RE.search(blob):
            return -999
    score = 0
    if re.search(r"(tipo[\s_-]*1\b|branca\b|tipo1\b|_t1\b|-t1\b)", blob, re.I):
        score += 40
    if re.search(r"(ge[oó]log|ambiental|nuclear|radioprot|miner)", blob, re.I):
        score += 50
    elif re.search(r"(engenheir|pesquisad|especialista|qu[ií]mic|f[ií]sic)", blob, re.I):
        score += 30
    elif re.search(r"(analista|auditor|consultor|perito|superior)", blob, re.I):
        score += 20
    elif PREFERRED_CARGO_RE.search(blob):
        score += 10
    # Penaliza provas de direito puro / promotor / juiz (muitas vezes nao tem portugues)
    if re.search(r"(juiz|promotor|notarial|titularidade|procurador\s*da\s*rep)", blob, re.I):
        score -= 60
    # Penaliza medico/saude muito especifico se houver engenharia/analista
    if re.search(r"(m[eé]dic|enfermeir|odont|psic[oó]log|fisioterap|nutricion)", blob, re.I):
        score -= 8
    return score


def pick_gabarito(anchors: list[tuple[str, str]], prova_href: str, prova_label: str) -> tuple[str | None, str, str]:
    """Escolhe melhor gabarito (prioriza definitivo, depois preliminar)."""
    cands = []
    p_slug_words = set(re.findall(r"[a-z]{4,}", f"{prova_label} {prova_href.split('/')[-1]}".lower()))
    p_slug_words -= {"tipo", "prova", "concurso", "branca", "objetiva", "default", "files", "concursos", "para", "cargo"}

    for href, label in anchors:
        blob = f"{label} {href.split('/')[-1]}"
        if not GAB_PREL_RE.search(blob):
            continue
        if re.search(r"(retifica|altera|recurso.*indeferid|comentario|discursiv|reda[cç][aã]o|pr[aá]tic|anula[cç][aã]o\s*de\s*recurso|esp[eé]cie)", blob, re.I):
            continue
        if re.search(r"(edital|cronograma|resultado\s*final)", blob, re.I) and "gabarito" not in label.lower():
            continue
        # Penaliza gabarito especifico de tipo 2/3/4/5 se o arquivo nao for geral
        if re.search(r"(tipo[\s_-]*[2345]\b|cor\s*(?:verde|amarela|azul|rosa))", blob, re.I) and not re.search(r"gabaritos?\b", blob, re.I):
            continue

        status = "definitivo" if GAB_DEF_RE.search(blob) else "preliminar"
        score = 100 if status == "definitivo" else 30
        if re.search(r"(tipo[\s_-]*1\b|branca\b|todos\s*os\s*cargos|gabaritos)", blob, re.I):
            score += 20
        if re.search(r"(superior|analista|engenheir|especialista|auditor|ge[oó]log)", blob, re.I):
            score += 10
        if re.search(r"(n[ií]vel\s*m[eé]dio|fundamental)", blob, re.I):
            score -= 40
        # Similaridade de palavras com a prova escolhida
        g_words = set(re.findall(r"[a-z]{4,}", blob.lower()))
        score += 5 * len(p_slug_words & g_words)
        # Preferir PDF mais novo em lista (geralmente FGV lista definitivo por ultimo ou com ano)
        cands.append((score, status, href, label))

    if not cands:
        return None, "", ""
    cands.sort(key=lambda x: x[0], reverse=True)
    _, status, href, label = cands[0]
    return href, status, label


def scan_contest(slug: str, year_hint: int, orgao: str, frente: str) -> dict[str, Any]:
    page_url = f"https://conhecimento.fgv.br/concursos/{slug}"
    try:
        html = fetch_html(page_url, timeout=12)
    except Exception as e:
        return {"ok": False, "slug": slug, "reason": f"page_fetch_fail: {type(e).__name__}: {e}"}

    anchors = extract_anchors(html, page_url)
    if not anchors:
        return {"ok": False, "slug": slug, "reason": "no_pdf_links"}

    # Detecta ano real da pagina/titulo se possivel
    m_title = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m_title.group(1))).strip() if m_title else orgao
    years_in_title = re.findall(r"\b(202[0-6])\b", title)
    year = int(years_in_title[-1]) if years_in_title else year_hint

    scored_provas = []
    seen_p = set()
    for href, label in anchors:
        if href in seen_p:
            continue
        seen_p.add(href)
        sc = score_prova_link(href, label)
        if sc > 0:
            scored_provas.append((sc, href, label))

    if not scored_provas:
        return {"ok": False, "slug": slug, "reason": f"no_matching_prova_pdf (total_pdfs={len(anchors)})"}

    scored_provas.sort(key=lambda x: x[0], reverse=True)
    _, p_href, p_label = scored_provas[0]
    g_href, g_status, g_label = pick_gabarito(anchors, p_href, p_label)
    if not g_href:
        return {"ok": False, "slug": slug, "reason": "no_gabarito_pdf"}

    # Verifica HTTP 200 + %PDF- em ambos
    ok_p, msg_p = verify_pdf_url(p_href)
    if not ok_p:
        return {"ok": False, "slug": slug, "reason": f"prova_verify_fail: {msg_p} ({p_href})"}
    ok_g, msg_g = verify_pdf_url(g_href)
    if not ok_g:
        return {"ok": False, "slug": slug, "reason": f"gab_verify_fail: {msg_g} ({g_href})"}

    # Extrai ano do nome do PDF se disponivel (ex: 2025/2026)
    yr_pdf = re.findall(r"\b(202[1-6])\b", p_label + " " + p_href)
    if yr_pdf:
        year = max(year, int(yr_pdf[-1])) if int(yr_pdf[-1]) <= 2026 else year

    prova_id = f"FGV_{year}_{re.sub(r'[^A-Z0-9]+', '_', orgao.upper()).strip('_')}"
    return {
        "ok": True,
        "entry": {
            "prova_id": prova_id,
            "slug": slug,
            "frente": frente,
            "orgao": orgao,
            "cargo_label": p_label or p_href.split("/")[-1],
            "ano": year,
            "url_page": page_url,
            "url_prova": p_href,
            "url_gabarito": g_href,
            "gabarito_label": g_label or g_href.split("/")[-1],
            "gabarito_status": g_status,
            "score": scored_provas[0][0],
        },
    }


def main() -> None:
    os.makedirs("staging", exist_ok=True)
    tasks = [(s, y, o, "A") for s, y, o in FRENTE_A_SLUGS] + [(s, y, o, "B") for s, y, o in FRENTE_B_SLUGS]

    found_a = []
    found_b = []
    failures = []
    seen_ids = set()

    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(scan_contest, s, y, o, f): (s, f) for s, y, o, f in tasks}
        for fut in as_completed(futs):
            res = fut.result()
            if res["ok"]:
                e = res["entry"]
                pid = e["prova_id"]
                if pid in seen_ids:
                    pid = f"{pid}_{e['slug'].upper()}"
                    e["prova_id"] = pid
                seen_ids.add(pid)
                if e["frente"] == "A":
                    found_a.append(e)
                else:
                    found_b.append(e)
                print(f"[OK {e['frente']}] {pid:28s} | {e['gabarito_status']:10s} | {e['cargo_label'][:52]}")
            else:
                failures.append(f"[FETCH] {res['slug']}: {res['reason']}")

    found_a.sort(key=lambda x: (-x["ano"], -x["score"], x["prova_id"]))
    found_b.sort(key=lambda x: (-x["ano"], -x["score"], x["prova_id"]))

    queue = found_a + found_b
    with open("staging/queue.json", "w", encoding="utf-8") as fh:
        json.dump({"total": len(queue), "frente_a": len(found_a), "frente_b": len(found_b), "items": queue}, fh, ensure_ascii=False, indent=2)

    with open("staging/failed_exams.log", "w", encoding="utf-8") as fh:
        for line in sorted(failures):
            fh.write(line + "\n")

    print(f"\n=== QUEUE GERADA: {len(queue)} pares verificados (Frente A={len(found_a)}, Frente B={len(found_b)}) | Falhas fetch={len(failures)} ===")


if __name__ == "__main__":
    main()
