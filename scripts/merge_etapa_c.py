"""Consolida classificacoes da Etapa C em app/data/normas.json e app/data/geologia.json."""

from __future__ import annotations

import glob
import json
import os
from collections import Counter

SCRATCH = r"C:\Users\tomaz\.gemini\antigravity\brain\da628d0b-722c-4b20-bb0f-45d96f695786\scratch\multi"
MATERIAS_PATH = "app/data/materias.json"


def load_tax(materia_id: str) -> dict[int, tuple[str, str]]:
    with open(MATERIAS_PATH, encoding="utf-8") as fh:
        cfg = json.load(fh)
    for m in cfg["materias"]:
        if m["id"] == materia_id:
            return {t["id"]: (t["slug"], t["nome"]) for t in m["temas"]}
    raise KeyError(f"Materia nao encontrada: {materia_id}")


def load_staging_dir(pattern: str) -> tuple[dict[str, dict], dict[str, dict]]:
    qs: dict[str, dict] = {}
    tbs: dict[str, dict] = {}
    for p in sorted(glob.glob(pattern)):
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        for tid, tb in (d.get("textos_base") or {}).items():
            tbs[tid] = tb
        for q in d.get("questoes", []):
            qs[q["id"]] = q
    return qs, tbs


def main() -> None:
    # 1. NORMAS -> app/data/normas.json + staging/normas_fora_edital.json
    norm_tax = load_tax("normas")
    norm_raw, norm_tbs = load_staging_dir("staging/normas/*.json")
    norm_cls: dict[str, dict] = {}
    for fn in ("norm_b01_out.json", "norm_b02_out.json"):
        path = os.path.join(SCRATCH, "norm_out", fn)
        with open(path, encoding="utf-8") as fh:
            for r in json.load(fh):
                norm_cls[r["id"]] = r

    norm_in: list[dict] = []
    norm_out: list[dict] = []
    seen_hashes: set[str] = set()
    seen_ids: set[str] = set()
    norm_dups = 0

    for qid in sorted(norm_raw.keys()):
        q = dict(norm_raw[qid])
        r = norm_cls.get(qid)
        if not r:
            raise ValueError(f"Classificacao ausente para {qid}")
        if not r.get("in_edital"):
            q["fora_edital"] = True
            q["motivo_fora_edital"] = r.get("motivo_fora_edital", "Fora do edital INB")
            norm_out.append(q)
            continue
        h = q["hash"]
        if h in seen_hashes or qid in seen_ids:
            norm_dups += 1
            continue
        seen_hashes.add(h)
        seen_ids.add(qid)
        tid = int(r["tema_id"])
        slug, nome = norm_tax[tid]
        subs = [str(s).strip() for s in (r.get("subtemas") or []) if str(s).strip()][:2]
        if not subs:
            subs = [slug]
        q["materia"] = "normas"
        q["banca"] = q.get("banca") or "FGV"
        q["tipo_questao"] = q.get("tipo_questao") or "multipla_escolha"
        q["tema_id"] = tid
        q["tema_slug"] = slug
        q["tema_nome"] = nome
        q["subtemas"] = subs
        norm_in.append(q)

    used_norm_tbs = {k: v for k, v in norm_tbs.items() if any(q.get("texto_base_id") == k for q in norm_in)}
    norm_provas = sorted({f"{q['banca']} - {q['prova']} ({q['ano']})" for q in norm_in})
    norm_doc = {
        "meta": {
            "atualizado_em": "2026-12-22",
            "materia": "normas",
            "total_questoes": len(norm_in),
            "fora_edital_separadas": len(norm_out),
            "duplicatas_hash": norm_dups,
            "provas_incluidas": norm_provas,
        },
        "textos_base": used_norm_tbs,
        "questoes": norm_in,
    }
    with open("app/data/normas.json", "w", encoding="utf-8") as fh:
        json.dump(norm_doc, fh, ensure_ascii=False, indent=2)
    with open("staging/normas_fora_edital.json", "w", encoding="utf-8") as fh:
        json.dump(
            {
                "meta": {
                    "atualizado_em": "2026-12-22",
                    "total_fora_edital": len(norm_out),
                },
                "questoes": norm_out,
            },
            fh,
            ensure_ascii=False,
            indent=2,
        )

    print(f"=== NORMAS CONSOLIDADO ===")
    print(f"In-scope: {len(norm_in)} | Fora edital: {len(norm_out)} | Dups: {norm_dups}")
    print("Temas:", dict(sorted(Counter(q["tema_id"] for q in norm_in).items())))
    print("Gabarito status:", dict(Counter(q["gabarito_status"] for q in norm_in)))
    print("Bancas:", dict(Counter(q["banca"] for q in norm_in)))
    print("Anos:", dict(sorted(Counter(q["ano"] for q in norm_in).items())))

    # 2. GEOLOGIA FGV GAPS -> append into app/data/geologia.json
    geo_tax = load_tax("geologia")
    with open("app/data/geologia.json", encoding="utf-8") as fh:
        geo_doc = json.load(fh)
    with open("staging/geologia_fora_edital.json", encoding="utf-8") as fh:
        geo_fora_doc = json.load(fh)

    existing_geo_qs = geo_doc["questoes"]
    existing_geo_hashes = {q["hash"] for q in existing_geo_qs}
    existing_geo_ids = {q["id"] for q in existing_geo_qs}
    existing_fora_hashes = {q["hash"] for q in geo_fora_doc.get("questoes", [])}

    geo_fgv_raw, geo_fgv_tbs = load_staging_dir("staging/geologia_fgv/*.json")
    with open(os.path.join(SCRATCH, "geo_out", "geo_fgv_out.json"), encoding="utf-8") as fh:
        geo_fgv_cls = {r["id"]: r for r in json.load(fh)}

    added_geo = 0
    added_fora = 0
    geo_dups = 0
    for qid in sorted(geo_fgv_raw.keys()):
        q = dict(geo_fgv_raw[qid])
        r = geo_fgv_cls.get(qid)
        if not r:
            raise ValueError(f"Classificacao ausente para {qid}")
        if not r.get("in_edital"):
            if q["hash"] not in existing_fora_hashes:
                q["fora_edital"] = True
                q["motivo_fora_edital"] = r.get("motivo_fora_edital", "Fora do edital INB")
                geo_fora_doc["questoes"].append(q)
                existing_fora_hashes.add(q["hash"])
                added_fora += 1
            continue
        if q["hash"] in existing_geo_hashes or qid in existing_geo_ids:
            geo_dups += 1
            continue
        tid = int(r["tema_id"])
        slug, nome = geo_tax[tid]
        subs = [str(s).strip() for s in (r.get("subtemas") or []) if str(s).strip()][:2]
        if not subs:
            subs = [slug]
        q["materia"] = "geologia"
        q["banca"] = q.get("banca") or "FGV"
        q["tipo_questao"] = q.get("tipo_questao") or "multipla_escolha"
        q["tema_id"] = tid
        q["tema_slug"] = slug
        q["tema_nome"] = nome
        q["subtemas"] = subs
        existing_geo_qs.append(q)
        existing_geo_hashes.add(q["hash"])
        existing_geo_ids.add(qid)
        added_geo += 1

    # Merge any referenced textos_base
    geo_tbs = dict(geo_doc.get("textos_base") or {})
    for tid, tb in geo_fgv_tbs.items():
        if any(q.get("texto_base_id") == tid for q in existing_geo_qs):
            geo_tbs[tid] = tb

    geo_provas = sorted({f"{q['banca']} - {q['prova']} ({q['ano']})" for q in existing_geo_qs})
    geo_doc["textos_base"] = geo_tbs
    geo_doc["meta"]["atualizado_em"] = "2026-12-22"
    geo_doc["meta"]["total_questoes"] = len(existing_geo_qs)
    geo_doc["meta"]["fora_edital_separadas"] = len(geo_fora_doc["questoes"])
    geo_doc["meta"]["provas_incluidas"] = geo_provas
    geo_doc["meta"]["fgv_pdf_adicionadas"] = added_geo
    geo_doc["meta"]["fgv_pdf_duplicatas"] = geo_dups

    geo_fora_doc.setdefault("meta", {})
    geo_fora_doc["meta"]["atualizado_em"] = "2026-12-22"
    geo_fora_doc["meta"]["total_fora_edital"] = len(geo_fora_doc["questoes"])

    with open("app/data/geologia.json", "w", encoding="utf-8") as fh:
        json.dump(geo_doc, fh, ensure_ascii=False, indent=2)
    with open("staging/geologia_fora_edital.json", "w", encoding="utf-8") as fh:
        json.dump(geo_fora_doc, fh, ensure_ascii=False, indent=2)

    print(f"\n=== GEOLOGIA CONSOLIDADO ===")
    print(f"Total: {len(existing_geo_qs)} (+{added_geo} FGV 2025, {geo_dups} dups) | Fora edital total: {len(geo_fora_doc['questoes'])} (+{added_fora})")
    print("Temas:", dict(sorted(Counter(q["tema_id"] for q in existing_geo_qs).items())))
    print("FGV total:", sum(1 for q in existing_geo_qs if (q.get("banca") or "").upper() == "FGV"))
    print("Tipos:", dict(Counter(q["tipo_questao"] for q in existing_geo_qs)))
    print("Top bancas:", Counter(q["banca"] for q in existing_geo_qs).most_common(10))


if __name__ == "__main__":
    main()
