"""Prepara lotes e faz merge da classificacao INB de Geologia (dentro vs fora do edital).

Uso:
  py scripts/classify_geologia.py --prepare-batches --input <parsed.json> --out-dir <dir> --batches 7
  py scripts/classify_geologia.py --merge-batches --parsed <parsed.json> --batches-dir <dir> --out-in app/data/geologia.json --out-fora staging/geologia_fora_edital.json
"""

from __future__ import annotations

import argparse
import glob
import json
import os
from collections import Counter
from typing import Any

TAXONOMIA_GEO: dict[int, tuple[str, str]] = {
    1: ("geologia_geral", "Geologia Geral, Hidrogeologia e Ambiental"),
    2: ("mineralogia", "Mineralogia e Cristalografia"),
    3: ("topografia", "Topografia"),
    4: ("cartografia", "Cartografia"),
    5: ("geodesia", "Geodésia e GNSS/SIRGAS2000"),
    6: ("petrografia_ignea", "Petrografia Ígnea e Magmatismo"),
    7: ("sedimentologia", "Sedimentologia e Intemperismo"),
}


def prepare(input_path: str, out_dir: str, n_batches: int) -> None:
    qs = json.load(open(input_path, encoding="utf-8"))["questoes"]
    os.makedirs(out_dir, exist_ok=True)
    for old in glob.glob(os.path.join(out_dir, "geo_b*.json")):
        os.remove(old)

    bs = (len(qs) + n_batches - 1) // n_batches
    for i in range(n_batches):
        chunk = qs[i * bs : (i + 1) * bs]
        if not chunk:
            continue
        slim = [
            {
                "id": q["id"],
                "subject_origem": q.get("subject_origem", ""),
                "subtopic_origem": q.get("subtopic_origem", ""),
                "banca": q["banca"],
                "ano": q["ano"],
                "enunciado": q["enunciado"][:600],
                "alternativas_resumo": " | ".join(f"{k}) {v[:90]}" for k, v in list(q["alternativas"].items())[:5]),
            }
            for q in chunk
        ]
        fp = os.path.join(out_dir, f"geo_b{i + 1:02d}.json")
        json.dump(slim, open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"Gerado {fp}: {len(slim)} questoes")


def merge(parsed_path: str, batches_dir: str, out_in: str, out_fora: str) -> None:
    parsed = json.load(open(parsed_path, encoding="utf-8"))
    qs = parsed["questoes"]
    cls_map: dict[str, dict[str, Any]] = {}
    for fp in sorted(glob.glob(os.path.join(batches_dir, "geo_b*_out.json"))):
        for it in json.load(open(fp, encoding="utf-8")):
            cls_map[it["id"]] = it

    missing = [q["id"] for q in qs if q["id"] not in cls_map]
    if missing:
        raise RuntimeError(f"Faltam {len(missing)} IDs nos lotes classificados: {missing[:10]}")

    in_edital: list[dict[str, Any]] = []
    fora_edital: list[dict[str, Any]] = []

    for q in qs:
        c = cls_map[q["id"]]
        if not c.get("in_edital", False):
            fora_edital.append({
                **q,
                "materia": "geologia",
                "motivo_fora_edital": c.get("motivo_fora_edital") or q.get("subject_origem") or "fora_escopo_inb",
            })
            continue
        tid = int(c["tema_id"])
        if tid not in TAXONOMIA_GEO:
            raise ValueError(f"tema_id invalido ({tid}) em {q['id']}")
        slug, nome = TAXONOMIA_GEO[tid]
        subs = [str(s).strip().lower() for s in (c.get("subtemas") or []) if str(s).strip()][:2] or [slug]
        in_edital.append({
            "id": q["id"],
            "hash": q["hash"],
            "materia": "geologia",
            "banca": q["banca"],
            "tipo_questao": q["tipo_questao"],
            "prova": q["prova"],
            "ano": q["ano"],
            "nivel": q.get("nivel", "superior"),
            "numero_original": q.get("numero_original"),
            "texto_base_id": None,
            "enunciado": q["enunciado"],
            "alternativas": q["alternativas"],
            "gabarito": q["gabarito"],
            "gabarito_status": q.get("gabarito_status", "definitivo"),
            "tema_id": tid,
            "tema_slug": slug,
            "tema_nome": nome,
            "subtemas": subs,
            "comentario": q.get("comentario", ""),
            "sublinhado_recuperado": False,
            "arquivo_origem": q["arquivo_origem"],
        })

    provas = sorted({f"{q['banca']} - {q['prova']} ({q['ano'] or 's/a'})" for q in in_edital})
    dataset = {
        "meta": {
            "atualizado_em": "2026-12-22",
            "materia": "geologia",
            "total_questoes": len(in_edital),
            "fora_edital_separadas": len(fora_edital),
            "provas_incluidas": provas,
            "descartadas_resumo": parsed.get("descartes", {}),
        },
        "textos_base": {},
        "questoes": in_edital,
    }
    os.makedirs(os.path.dirname(os.path.abspath(out_in)), exist_ok=True)
    json.dump(dataset, open(out_in, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    os.makedirs(os.path.dirname(os.path.abspath(out_fora)), exist_ok=True)
    json.dump(
        {"total": len(fora_edital), "por_motivo": dict(Counter(x["motivo_fora_edital"] for x in fora_edital)), "questoes": fora_edital},
        open(out_fora, "w", encoding="utf-8"),
        ensure_ascii=False,
        indent=2,
    )

    print(f"=== MERGE GEOLOGIA CONCLUIDO ===")
    print(f"Dentro do edital -> {out_in}: {len(in_edital)} questoes")
    print(f"Fora do edital   -> {out_fora}: {len(fora_edital)} questoes")
    tc = Counter(q["tema_id"] for q in in_edital)
    for tid in range(1, 8):
        slug, nome = TAXONOMIA_GEO[tid]
        print(f"  {tid}. {nome} ({slug}): {tc.get(tid, 0)}")
    print("Bancas (dentro):", dict(Counter(q["banca"] for q in in_edital).most_common(10)))
    print("Tipos (dentro):", dict(Counter(q["tipo_questao"] for q in in_edital)))


def main() -> None:
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare-batches", action="store_true")
    mode.add_argument("--merge-batches", action="store_true")
    ap.add_argument("--input")
    ap.add_argument("--out-dir")
    ap.add_argument("--batches", type=int, default=7)
    ap.add_argument("--parsed")
    ap.add_argument("--batches-dir")
    ap.add_argument("--out-in", default="app/data/geologia.json")
    ap.add_argument("--out-fora", default="staging/geologia_fora_edital.json")
    args = ap.parse_args()
    if args.prepare_batches:
        prepare(args.input, args.out_dir, args.batches)
    else:
        merge(args.parsed, args.batches_dir, args.out_in, args.out_fora)


if __name__ == "__main__":
    main()
