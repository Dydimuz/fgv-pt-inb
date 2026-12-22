"""Refatora os datasets para o agregador GeoQuestoes com filtro opcional INB 2026.

- Adiciona `editais: ["inb_2026"]` nas questoes dentro do edital INB 2026.
- Remove questoes de cursinho/ineditas (`PROF. RENÊ`, `INÉDITA`) de `geologia.json`,
  movendo-as para `staging/geologia_fora_edital.json`.
- Integra questoes reais fora do edital INB (Geologia temas 8..13 e Normas tema 7)
  com `editais: []` para ficarem disponiveis no modo "Banco Completo".
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter

MATERIAS_PATH = "app/data/materias.json"


def norm(text: str) -> str:
    s = unicodedata.normalize("NFKD", str(text or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s.lower()).strip()


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", norm(text)).strip("_")
    return s[:40] or "outros"


def is_cursinho_ou_inedita(q: dict) -> bool:
    banca = norm(q.get("banca", ""))
    prova = norm(q.get("prova", ""))
    if "prof. rene" in banca or "prof rene" in banca or "rene" == banca:
        return True
    if "inedita" in banca:
        return True
    if "prof. rene" in prova or "prof rene" in prova or "inedita" in prova:
        return True
    return False


def has_essential_image(q: dict) -> bool:
    blob = norm(str(q.get("prova", "")) + " " + str(q.get("enunciado", "")))
    return "imagem essencial" in blob


def is_english_leak(q: dict) -> bool:
    enun = str(q.get("enunciado", ""))
    return bool(
        re.search(
            r"\b(the text|according to the|mark the statements|true \(t\) or false \(f\)|choose the alternative|based on the information|the modal verb|in the passage|5th paragraph)\b",
            enun,
            re.I,
        )
    )


def has_valid_structure(q: dict) -> tuple[bool, str]:
    tipo_q = q.get("tipo_questao") or "multipla_escolha"
    alts = q.get("alternativas") or {}
    keys = set(alts.keys())
    if tipo_q == "certo_errado":
        if keys != {"C", "E"}:
            return False, f"alts_ce_invalidas:{sorted(keys)}"
    else:
        if keys not in ({"A", "B", "C", "D"}, {"A", "B", "C", "D", "E"}):
            return False, f"alts_mc_invalidas:{sorted(keys)}"
    if any(not isinstance(v, str) or not v.strip() for v in alts.values()):
        return False, "alt_vazia"
    gab = q.get("gabarito")
    if gab not in alts or len(str(gab)) != 1:
        return False, f"gabarito_invalido:{gab}"
    if not str(q.get("enunciado") or "").strip():
        return False, "enunciado_vazio"
    return True, ""


def classify_geo_extra(q: dict) -> tuple[int, list[str]]:
    subj = norm(q.get("subject_origem") or "")
    subtopic = norm(q.get("subtopic_origem") or "")
    blob = norm(
        " ".join(
            [
                str(q.get("subject_origem") or ""),
                str(q.get("subtopic_origem") or ""),
                str(q.get("arquivo_origem") or ""),
                str(q.get("enunciado") or ""),
            ]
        )
    )

    # 1) Mapeamento direto por subject_origem quando existir
    if subj in ("geofisica i", "geofisica ii"):
        return 8, [slugify(subtopic) if subtopic else "metodos_geofisicos"]
    if subj in ("geologia de engenharia", "prospeccao geotecnica", "mecanica dos solos", "mecanica de rochas", "solos"):
        return 9, [slugify(subtopic) if subtopic else slugify(subj)]
    if subj in ("bacias sedimentares brasileiras", "geologia do brasil", "estratigrafia de sequencias", "geologia sedimentar"):
        return 10, [slugify(subtopic) if subtopic else slugify(subj)]
    if subj in ("petrologia metamorfica", "geologia estrutural"):
        return 11, [slugify(subtopic) if subtopic else slugify(subj)]
    if subj in ("geoquimica", "geologia economica", "prospeccao mineral", "legislacao mineral"):
        return 12, [slugify(subtopic) if subtopic else slugify(subj)]
    if subj in ("paleontologia", "hidrogeologia"):
        return 13, [slugify(subtopic) if subtopic else slugify(subj)]

    # 2) Heuristica por palavras-chave (para FGV PDFs sem subject_origem)
    if re.search(r"\b(geofisic|sismic|gravimetri|magnetometri|eletrorresistiv|eletromagnet|radiometri|perfilagem)\b", blob):
        return 8, ["metodos_geofisicos"]
    if re.search(r"\b(geotecni|mecanica dos solos|mecanica de rochas|talude|spt|barragem|estabilidade de encosta|fundacao|aterro|compactacao)\b", blob):
        return 9, ["geotecnia"]
    if re.search(r"\b(bacia sedimentar|bacias sedimentares|craton|pre-sal|estratigraf|discordancia|trato de sistemas|provincia estrutural|geologia do brasil)\b", blob):
        return 10, ["bacias_estratigrafia"]
    if re.search(r"\b(metamorf|xistosidade|foliacao|gnai|milonit|falha|dobra|estereograma|folha estrutural|lineacao|fratura)\b", blob):
        return 11, ["metamorfica_estrutural"]
    if re.search(r"\b(geoquimic|deposito mineral|minerio|metalogen|prospeccao|lavra|codigo de mineracao|anm|dnpm|jazida)\b", blob):
        return 12, ["geoquimica_economica"]
    if re.search(r"\b(fossil|paleontolog|icnologia|ammonoid|trilobita|bioestratigraf)\b", blob):
        return 13, ["paleontologia"]

    return 13, ["geologia_extra"]


def load_tax_map() -> dict[str, dict[int, tuple[str, str]]]:
    cfg = json.load(open(MATERIAS_PATH, encoding="utf-8"))
    out: dict[str, dict[int, tuple[str, str]]] = {}
    for m in cfg["materias"]:
        out[m["id"]] = {int(t["id"]): (t["slug"], t["nome"]) for t in m["temas"]}
    return out


def main() -> None:
    tax_map = load_tax_map()

    # 1. PORTUGUES (100% IDs preservados)
    pt = json.load(open("app/data/portugues.json", encoding="utf-8"))
    for q in pt["questoes"]:
        q["editais"] = ["inb_2026"]
    pt["meta"]["atualizado_em"] = "2026-12-22"
    pt["meta"]["total_inb_2026"] = len(pt["questoes"])
    json.dump(pt, open("app/data/portugues.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[PORTUGUES] total={len(pt['questoes'])} | inb_2026={len(pt['questoes'])}")

    # 2. INGLES
    ing = json.load(open("app/data/ingles.json", encoding="utf-8"))
    for q in ing["questoes"]:
        q["editais"] = ["inb_2026"]
    ing["meta"]["atualizado_em"] = "2026-12-22"
    ing["meta"]["total_inb_2026"] = len(ing["questoes"])
    json.dump(ing, open("app/data/ingles.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[INGLES] total={len(ing['questoes'])} | inb_2026={len(ing['questoes'])}")

    # 3. GEOLOGIA
    geo_tax = tax_map["geologia"]
    geo_doc = json.load(open("app/data/geologia.json", encoding="utf-8"))
    geo_fe_doc = json.load(open("staging/geologia_fora_edital.json", encoding="utf-8"))

    final_geo: list[dict] = []
    excluded_geo: list[dict] = []
    seen_ids: set[str] = set()
    seen_hashes: set[str] = set()

    removed_cursinho_inb = 0
    for q in geo_doc["questoes"]:
        item = dict(q)
        if is_cursinho_ou_inedita(item):
            item["excluida_motivo"] = "cursinho_ou_inedita"
            excluded_geo.append(item)
            removed_cursinho_inb += 1
            continue
        item["editais"] = ["inb_2026"]
        final_geo.append(item)
        seen_ids.add(item["id"])
        seen_hashes.add(item["hash"])

    added_extra_geo = 0
    skipped_fe_cursinho = 0
    skipped_fe_img = 0
    skipped_fe_invalid = 0
    skipped_fe_dup = 0

    for q in geo_fe_doc["questoes"]:
        item = dict(q)
        # Evita re-processar se o script for rodado mais de uma vez
        if item.get("excluida_motivo") == "cursinho_ou_inedita" or is_cursinho_ou_inedita(item):
            item["excluida_motivo"] = "cursinho_ou_inedita"
            excluded_geo.append(item)
            skipped_fe_cursinho += 1
            continue
        if has_essential_image(item):
            item["excluida_motivo"] = "imagem_essencial"
            excluded_geo.append(item)
            skipped_fe_img += 1
            continue
        ok, reason = has_valid_structure(item)
        if not ok:
            item["excluida_motivo"] = reason
            excluded_geo.append(item)
            skipped_fe_invalid += 1
            continue
        if item["hash"] in seen_hashes or item["id"] in seen_ids:
            skipped_fe_dup += 1
            continue

        tid, subs = classify_geo_extra(item)
        slug, nome = geo_tax[tid]
        clean = {
            "id": item["id"],
            "hash": item["hash"],
            "materia": "geologia",
            "banca": str(item.get("banca") or "Não informada").strip(),
            "tipo_questao": item.get("tipo_questao") or "multipla_escolha",
            "prova": item.get("prova") or "Concurso Público",
            "ano": item.get("ano"),
            "nivel": item.get("nivel") or "superior",
            "numero_original": item.get("numero_original"),
            "texto_base_id": item.get("texto_base_id"),
            "enunciado": item["enunciado"],
            "alternativas": item["alternativas"],
            "gabarito": item["gabarito"],
            "gabarito_status": item.get("gabarito_status") if item.get("gabarito_status") in ("definitivo", "preliminar") else "definitivo",
            "tema_id": tid,
            "tema_slug": slug,
            "tema_nome": nome,
            "subtemas": [s for s in subs if s][:2] or [slug],
            "comentario": str(item.get("comentario") or ""),
            "sublinhado_recuperado": bool(item.get("sublinhado_recuperado", False)),
            "arquivo_origem": item.get("arquivo_origem") or "",
            "editais": [],
        }
        # Sanitiza possivel negrito integral / marcador residual em alternativas
        clean["alternativas"] = {
            k: re.sub(r"^\*\*([^*]+)\*\*([.;:,!?]*)$", r"\1\2", v.strip())
            for k, v in clean["alternativas"].items()
        }
        final_geo.append(clean)
        seen_ids.add(clean["id"])
        seen_hashes.add(clean["hash"])
        added_extra_geo += 1

    # Deduplica excluded_geo por id/hash
    dedup_excl_geo: list[dict] = []
    seen_excl: set[str] = set()
    for q in excluded_geo:
        key = q.get("hash") or q.get("id")
        if key in seen_excl:
            continue
        seen_excl.add(key)
        dedup_excl_geo.append(q)

    geo_provas = sorted({f"{q['banca']} - {q['prova']} ({q['ano']})" for q in final_geo})
    geo_inb_count = sum(1 for q in final_geo if "inb_2026" in q.get("editais", []))
    geo_doc["meta"]["atualizado_em"] = "2026-12-22"
    geo_doc["meta"]["total_questoes"] = len(final_geo)
    geo_doc["meta"]["total_inb_2026"] = geo_inb_count
    geo_doc["meta"]["total_extra_banco_completo"] = len(final_geo) - geo_inb_count
    geo_doc["meta"]["excluidas_staging"] = len(dedup_excl_geo)
    geo_doc["meta"]["provas_incluidas"] = geo_provas
    geo_doc["questoes"] = final_geo

    json.dump(geo_doc, open("app/data/geologia.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(
        {
            "meta": {
                "atualizado_em": "2026-12-22",
                "total_excluidas": len(dedup_excl_geo),
                "motivos": dict(Counter(q.get("excluida_motivo", "outro") for q in dedup_excl_geo)),
            },
            "questoes": dedup_excl_geo,
        },
        open("staging/geologia_fora_edital.json", "w", encoding="utf-8"),
        ensure_ascii=False,
        indent=2,
    )

    print(
        f"[GEOLOGIA] total={len(final_geo)} | inb_2026={geo_inb_count} | extra={added_extra_geo} "
        f"| cursinho_removidas_inb={removed_cursinho_inb} | excl_fe_cursinho={skipped_fe_cursinho} "
        f"| excl_fe_img={skipped_fe_img} | excl_fe_invalid={skipped_fe_invalid} | dups={skipped_fe_dup}"
    )
    print("  Temas Geologia:", dict(sorted(Counter(q["tema_id"] for q in final_geo).items())))

    # 4. NORMAS
    norm_tax = tax_map["normas"]
    norm_doc = json.load(open("app/data/normas.json", encoding="utf-8"))
    norm_fe_doc = json.load(open("staging/normas_fora_edital.json", encoding="utf-8"))

    final_norm: list[dict] = []
    excluded_norm: list[dict] = []
    seen_norm_ids: set[str] = set()
    seen_norm_hashes: set[str] = set()

    for q in norm_doc["questoes"]:
        item = dict(q)
        item["editais"] = ["inb_2026"]
        final_norm.append(item)
        seen_norm_ids.add(item["id"])
        seen_norm_hashes.add(item["hash"])

    added_extra_norm = 0
    excl_norm_eng = 0
    excl_norm_invalid = 0
    excl_norm_dup = 0
    for q in norm_fe_doc["questoes"]:
        item = dict(q)
        if is_english_leak(item):
            item["excluida_motivo"] = "ingles_vazado"
            excluded_norm.append(item)
            excl_norm_eng += 1
            continue
        ok, reason = has_valid_structure(item)
        if not ok:
            item["excluida_motivo"] = reason
            excluded_norm.append(item)
            excl_norm_invalid += 1
            continue
        if item["hash"] in seen_norm_hashes or item["id"] in seen_norm_ids:
            excl_norm_dup += 1
            continue
        slug, nome = norm_tax[7]
        item.pop("fora_edital", None)
        item.pop("motivo_fora_edital", None)
        item["materia"] = "normas"
        item["banca"] = item.get("banca") or "FGV"
        item["tipo_questao"] = item.get("tipo_questao") or "multipla_escolha"
        item["tema_id"] = 7
        item["tema_slug"] = slug
        item["tema_nome"] = nome
        item["subtemas"] = ["legislacao_especifica"]
        item["editais"] = []
        final_norm.append(item)
        seen_norm_ids.add(item["id"])
        seen_norm_hashes.add(item["hash"])
        added_extra_norm += 1

    norm_inb_count = sum(1 for q in final_norm if "inb_2026" in q.get("editais", []))
    norm_provas = sorted({f"{q['banca']} - {q['prova']} ({q['ano']})" for q in final_norm})
    norm_doc["meta"]["atualizado_em"] = "2026-12-22"
    norm_doc["meta"]["total_questoes"] = len(final_norm)
    norm_doc["meta"]["total_inb_2026"] = norm_inb_count
    norm_doc["meta"]["total_extra_banco_completo"] = len(final_norm) - norm_inb_count
    norm_doc["meta"]["excluidas_staging"] = len(excluded_norm)
    norm_doc["meta"]["provas_incluidas"] = norm_provas
    norm_doc["questoes"] = final_norm

    json.dump(norm_doc, open("app/data/normas.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(
        {
            "meta": {
                "atualizado_em": "2026-12-22",
                "total_excluidas": len(excluded_norm),
            },
            "questoes": excluded_norm,
        },
        open("staging/normas_fora_edital.json", "w", encoding="utf-8"),
        ensure_ascii=False,
        indent=2,
    )

    print(
        f"[NORMAS] total={len(final_norm)} | inb_2026={norm_inb_count} | extra={added_extra_norm} "
        f"| excl_ingles={excl_norm_eng} | excl_invalid={excl_norm_invalid} | dups={excl_norm_dup}"
    )
    print("  Temas Normas:", dict(sorted(Counter(q["tema_id"] for q in final_norm).items())))


if __name__ == "__main__":
    main()
