"""Prepara lotes para classificacao INB / recuperacao de sublinhado e faz o merge final.

Uso:
  py scripts/classify_inb.py --prepare-batches --input <parsed.json> --out-dir <batches_dir> --batch-size 90
  py scripts/classify_inb.py --merge-batches --parsed <parsed.json> --batches-dir <batches_out_dir> --output app/data/questoes.json
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
from collections import Counter
from typing import Any

TAXONOMIA_INB: dict[int, tuple[str, str]] = {
    1: ("interpretacao_e_modos", "Interpretação, Coesão e Modos Discursivos"),
    2: ("tipos_textuais_e_estrutura_frase", "Tipos Textuais, Estrutura da Frase e Pontuação"),
    3: ("sintaxe_e_discurso", "Sintaxe e Tipos de Discurso"),
    4: ("linguagem_e_classes", "Linguagem, Formação e Classes de Palavras"),
    5: ("semantica", "Semântica"),
    6: ("dicionarios", "Dicionários e Verbetes"),
    7: ("vocabulario_e_ortografia", "Vocabulário e Ortografia"),
}

UNDERLINE_CUE_RE = re.compile(
    r"\b(sublinhad\w*|grifad\w*|em\s+destaque|destacad\w*)\b",
    re.I,
)

# Hashes de questoes com artefato grave de OCR/colagem descartadas sem deslocar IDs
# a8370ae92b4a89ba: FGV_2022_PC_AM_Q05 ("m senhor dos aneis versão estendiauseu")
OCR_BLOCKLIST_HASHES: set[str] = {"a8370ae92b4a89ba"}


def convert_bold_to_underline_when_cued(enunciado: str, alternativas: dict[str, str]) -> tuple[str, dict[str, str]]:
    """Converte **termo** inline para <u>termo</u> quando a questao menciona sublinhado/grifado."""
    if not UNDERLINE_CUE_RE.search(enunciado):
        return enunciado, alternativas

    def bold_to_u(s: str) -> str:
        # Nao tocar se ja tem <u>
        if "<u>" in s:
            return s
        stripped = re.sub(r"\*\*|\*", "", s).strip()
        if not stripped:
            return s

        def repl(m: re.Match[str]) -> str:
            inner = m.group(1)
            # Evita transformar trechos longos do enunciado (ex: "**assinale a frase que...**")
            if re.search(r"\b(assinale|identifique|marque|indique|julgue|n[aã]o\s+est[aá]|exceto|corret[ao]|incorret[ao])\b", inner, re.I):
                return m.group(0)
            if len(inner.strip()) >= max(35, int(0.65 * len(stripped))):
                return m.group(0)
            return f"<u>{inner}</u>"

        return re.sub(r"\*\*([^*]+)\*\*", repl, s)

    new_alts = {k: bold_to_u(v) for k, v in alternativas.items()}
    # No enunciado, converte **termo** apenas se nao parecer instrucao em negrito e se houver
    # menos de 3 alternativas ja marcadas (ou se mencionar "termo sublinhado" no singular).
    new_enun = enunciado
    if re.search(r"\b(?:termo|voc[aá]bulo|palavra|express[aã]o|forma(?:\s+verbal)?|segmento|trecho|elemento|conector)\s+(?:sublinhad\w*|grifad\w*|destacad\w*)\b", enunciado, re.I):
        if sum(1 for v in new_alts.values() if "<u>" in v) < 3:
            new_enun = bold_to_u(enunciado)
    return new_enun, new_alts


def strip_u_tags(s: str) -> str:
    return re.sub(r"</?u>", "", s, flags=re.I)


def verify_u_integrity(orig: str, updated: str) -> bool:
    """Garante que APENAS tags <u> e </u> foram adicionadas, sem alterar uma letra."""
    if updated.count("<u>") != updated.count("</u>"):
        return False
    a = re.sub(r"\s+", " ", strip_u_tags(orig)).strip()
    b = re.sub(r"\s+", " ", strip_u_tags(updated)).strip()
    return a == b


def prepare_batches(input_path: str, out_dir: str, batch_size: int) -> None:
    with open(input_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    qs = data["questoes"]
    os.makedirs(out_dir, exist_ok=True)
    # Limpa lotes anteriores
    for old in glob.glob(os.path.join(out_dir, "batch_*.json")):
        os.remove(old)

    total_batches = (len(qs) + batch_size - 1) // batch_size
    for idx in range(total_batches):
        chunk = qs[idx * batch_size : (idx + 1) * batch_size]
        slim = [
            {
                "id": q["id"],
                "prova": q["prova"],
                "ano": q["ano"],
                "subtema_origem": q.get("subtema_origem", ""),
                "enunciado": q["enunciado"],
                "alternativas": q["alternativas"],
                "gabarito": q["gabarito"],
                "comentario": q.get("comentario", ""),
                "precisa_recuperar_sublinhado": q.get("precisa_recuperar_sublinhado", False),
            }
            for q in chunk
        ]
        bpath = os.path.join(out_dir, f"batch_{idx + 1:02d}.json")
        with open(bpath, "w", encoding="utf-8") as fh:
            json.dump(slim, fh, ensure_ascii=False, indent=2)
        n_u = sum(1 for x in slim if x["precisa_recuperar_sublinhado"])
        print(f"Gerado {bpath} ({len(slim)} questoes, {n_u} precisam recuperar sublinhado)")


def merge_batches(parsed_path: str, batches_dir: str, output_path: str) -> None:
    with open(parsed_path, "r", encoding="utf-8") as fh:
        parsed_data = json.load(fh)
    parsed_qs = parsed_data["questoes"]
    parsed_by_id = {q["id"]: q for q in parsed_qs}

    out_files = sorted(glob.glob(os.path.join(batches_dir, "batch_*_out.json")))
    if not out_files:
        raise FileNotFoundError(f"Nenhum batch_*_out.json encontrado em {batches_dir}")

    cls_by_id: dict[str, dict[str, Any]] = {}
    for fp in out_files:
        with open(fp, "r", encoding="utf-8") as fh:
            items = json.load(fh)
        for it in items:
            qid = it["id"]
            if qid in cls_by_id:
                raise ValueError(f"ID duplicado nos lotes de classificacao: {qid} ({fp})")
            cls_by_id[qid] = it

    missing = [qid for qid in parsed_by_id if qid not in cls_by_id]
    if missing:
        raise RuntimeError(f"Faltam {len(missing)} IDs nos lotes classificados: {missing[:15]}")

    final_qs: list[dict[str, Any]] = []
    discard_extra = Counter()
    u_recovered = 0
    u_integrity_errors: list[str] = []

    for q in parsed_qs:
        qid = q["id"]
        c = cls_by_id[qid]

        if q.get("hash") in OCR_BLOCKLIST_HASHES:
            discard_extra["ocr_corrompido"] += 1
            continue

        # Descarta fora de escopo INB
        if c.get("fora_escopo_inb") is True:
            discard_extra["fora_escopo_inb"] += 1
            continue

        tema_id = int(c["tema_id"])
        if tema_id not in TAXONOMIA_INB:
            raise ValueError(f"tema_id invalido ({tema_id}) em {qid}")
        tema_slug, tema_nome = TAXONOMIA_INB[tema_id]

        subtemas = c.get("subtemas") or []
        if not isinstance(subtemas, list):
            subtemas = [str(subtemas)]
        subtemas = [str(s).strip().lower() for s in subtemas if str(s).strip()][:2]
        if not subtemas:
            subtemas = [tema_slug]

        enun = q["enunciado"]
        alts = dict(q["alternativas"])
        sublinhado_recuperado = False

        if q.get("precisa_recuperar_sublinhado"):
            status = str(c.get("sublinhado_status", "")).strip().lower()
            if status == "irrecuperavel":
                discard_extra["sublinhado_irrecuperavel"] += 1
                continue
            elif status == "recuperado":
                ok = True
                enun_u = c.get("enunciado_u")
                alts_u = c.get("alternativas_u")
                if enun_u:
                    if verify_u_integrity(enun, enun_u):
                        enun = enun_u
                    else:
                        u_integrity_errors.append(f"{qid}:enunciado_u")
                        ok = False
                if alts_u and isinstance(alts_u, dict):
                    new_alts = dict(alts)
                    for k, v_u in alts_u.items():
                        if k not in alts:
                            u_integrity_errors.append(f"{qid}:alt_key_{k}")
                            ok = False
                            break
                        if verify_u_integrity(alts[k], v_u):
                            new_alts[k] = v_u
                        else:
                            u_integrity_errors.append(f"{qid}:alt_{k}_u")
                            ok = False
                            break
                    if ok:
                        alts = new_alts
                if ok and (enun_u or alts_u):
                    sublinhado_recuperado = True
                    u_recovered += 1
                elif not ok:
                    # Nao aceita edicao corrompida
                    discard_extra["sublinhado_erro_integridade"] += 1
                    continue
            else:
                # Nao veio recuperado nem irrecuperavel
                discard_extra["sublinhado_irrecuperavel"] += 1
                continue

        # Sanitiza marcador residual "(gabarito)" eventualmente preso dentro de **...**
        alts = {
            k: re.sub(
                r"\s*;?\s*\(\s*(?:gabarito|corret[ao]|resposta(?:\s+correta)?)\s*\)\.?\s*$",
                "",
                v,
                flags=re.I,
            ).strip()
            for k, v in alts.items()
        }

        # Converte **termo** inline em <u>termo</u> quando a questao fala em sublinhado/grifado
        enun, alts = convert_bold_to_underline_when_cued(enun, alts)

        final_qs.append({
            "id": qid,
            "hash": q["hash"],
            "prova": q["prova"],
            "ano": q["ano"],
            "nivel": q["nivel"],
            "numero_original": q["numero_original"],
            "texto_base_id": None,
            "enunciado": enun,
            "alternativas": alts,
            "gabarito": q["gabarito"],
            "gabarito_status": "definitivo",
            "tema_id": tema_id,
            "tema_slug": tema_slug,
            "tema_nome": tema_nome,
            "subtemas": subtemas,
            "comentario": q.get("comentario", ""),
            "sublinhado_recuperado": sublinhado_recuperado,
            "arquivo_origem": q["arquivo_origem"],
        })

    if u_integrity_errors:
        print(f"AVISO INTEGRIDADE <u> ({len(u_integrity_errors)}):", u_integrity_errors[:20])

    descartadas_resumo = dict(parsed_data.get("descartadas", {}))
    for k, v in discard_extra.items():
        descartadas_resumo[k] = descartadas_resumo.get(k, 0) + v

    provas_incluidas = sorted({f"{q['prova']} ({q['ano']})" for q in final_qs})

    dataset = {
        "meta": {
            "atualizado_em": "2026-12-21",
            "total_questoes": len(final_qs),
            "provas_incluidas": provas_incluidas,
            "sublinhados_recuperados": u_recovered,
            "descartadas_resumo": descartadas_resumo,
        },
        "textos_base": {},
        "questoes": final_qs,
    }

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(dataset, fh, ensure_ascii=False, indent=2)

    print(f"=== MERGE CONCLUIDO -> {output_path} ===")
    print(f"Total final: {len(final_qs)} | Provas distintas: {len(provas_incluidas)}")
    print(f"Sublinhados recuperados: {u_recovered}")
    print(f"Descartes extras nesta etapa: {dict(discard_extra)}")
    temas = Counter((q["tema_id"], q["tema_nome"]) for q in final_qs)
    for tid in range(1, 8):
        slug, nome = TAXONOMIA_INB[tid]
        print(f"  Tema {tid} ({slug}): {temas.get((tid, nome), 0)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare-batches", action="store_true")
    mode.add_argument("--merge-batches", action="store_true")
    ap.add_argument("--input")
    ap.add_argument("--out-dir")
    ap.add_argument("--batch-size", type=int, default=90)
    ap.add_argument("--parsed")
    ap.add_argument("--batches-dir")
    ap.add_argument("--output")
    args = ap.parse_args()

    if args.prepare_batches:
        if not args.input or not args.out_dir:
            ap.error("--prepare-batches requer --input e --out-dir")
        prepare_batches(args.input, args.out_dir, args.batch_size)
    else:
        if not args.parsed or not args.batches_dir or not args.output:
            ap.error("--merge-batches requer --parsed, --batches-dir e --output")
        merge_batches(args.parsed, args.batches_dir, args.output)


if __name__ == "__main__":
    main()
