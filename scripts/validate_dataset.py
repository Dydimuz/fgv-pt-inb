"""Validador rigido de integridade para datasets INB (single-subject e multi-materias)."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter

TAXONOMIA_INB = {
    1: ("interpretacao_e_modos", "Interpretação, Coesão e Modos Discursivos"),
    2: ("tipos_textuais_e_estrutura_frase", "Tipos Textuais, Estrutura da Frase e Pontuação"),
    3: ("sintaxe_e_discurso", "Sintaxe e Tipos de Discurso"),
    4: ("linguagem_e_classes", "Linguagem, Formação e Classes de Palavras"),
    5: ("semantica", "Semântica"),
    6: ("dicionarios", "Dicionários e Verbetes"),
    7: ("vocabulario_e_ortografia", "Vocabulário e Ortografia"),
}


def load_taxonomia(materias_path: str | None, materia_id: str | None) -> dict[int, tuple[str, str]]:
    if materias_path and os.path.exists(materias_path) and materia_id:
        with open(materias_path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        for m in cfg.get("materias", []):
            if m.get("id") == materia_id:
                return {int(t["id"]): (t["slug"], t["nome"]) for t in m["temas"]}
    return TAXONOMIA_INB


def validate(path: str, materias_path: str | None = None, multi_strict: bool = False) -> int:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)

    errors: list[str] = []
    warnings: list[str] = []

    for key in ("meta", "textos_base", "questoes"):
        if key not in data:
            errors.append(f"Chave obrigatoria ausente na raiz: {key}")
    if errors:
        print("ERROS:", errors)
        return 1

    meta = data["meta"]
    qs = data["questoes"]
    materia_id = meta.get("materia") or ("portugues" if not multi_strict else None)
    tax = load_taxonomia(materias_path, materia_id)

    if meta.get("total_questoes") != len(qs):
        errors.append(f"meta.total_questoes ({meta.get('total_questoes')}) != len(questoes) ({len(qs)})")

    seen_ids: set[str] = set()
    seen_hashes: set[str] = set()

    for q in qs:
        qid = q.get("id", "<SEM_ID>")
        if qid in seen_ids:
            errors.append(f"ID duplicado: {qid}")
        seen_ids.add(qid)

        h = q.get("hash", "")
        if not h or h in seen_hashes:
            errors.append(f"Hash ausente ou duplicado em {qid}: {h}")
        seen_hashes.add(h)

        tipo_q = q.get("tipo_questao", "multipla_escolha")
        if multi_strict:
            if q.get("materia") not in ("geologia", "portugues", "normas", "ingles"):
                errors.append(f"materia invalida em {qid}: {q.get('materia')}")
            if not str(q.get("banca") or "").strip():
                errors.append(f"banca ausente em {qid}")
            if tipo_q not in ("multipla_escolha", "certo_errado"):
                errors.append(f"tipo_questao invalido em {qid}: {tipo_q}")
            if not isinstance(q.get("editais"), list):
                errors.append(f"editais ausente ou invalido em {qid}: {q.get('editais')}")
            banca_l = str(q.get("banca") or "").lower()
            prova_l = str(q.get("prova") or "").lower()
            if any(k in banca_l or k in prova_l for k in ("prof. renê", "prof. rene", "inédita", "inedita")):
                errors.append(f"Questao de cursinho/inedita encontrada em {qid}: {q.get('banca')} | {q.get('prova')}")

        alts = q.get("alternativas") or {}
        keys = set(alts.keys())
        if tipo_q == "certo_errado":
            if keys != {"C", "E"}:
                errors.append(f"Alternativas C/E invalidas em {qid}: {sorted(keys)}")
        else:
            if keys not in ({"A", "B", "C", "D"}, {"A", "B", "C", "D", "E"}):
                errors.append(f"Alternativas invalidas em {qid}: {sorted(keys)}")

        for k, v in alts.items():
            if not isinstance(v, str) or not v.strip():
                errors.append(f"Alternativa vazia em {qid}[{k}]")
                continue
            if re.match(r"^\*\*[^*]+\*\*[.;:,!?]*$", v.strip()):
                errors.append(f"Possivel leak de gabarito (negrito integral) em {qid}[{k}]: {v[:60]}")
            if re.search(r"\(\s*gabarito\s*\)", v, re.I):
                errors.append(f"Marcador (Gabarito) residual em {qid}[{k}]")
            if re.search(r"n[aã]o\s+est[aã]o\s+dispon[ií]veis", v, re.I):
                errors.append(f"Alternativa truncada em {qid}[{k}]")
            if v.count("<u>") != v.count("</u>"):
                errors.append(f"Tags <u> desbalanceadas em {qid}[{k}]")

        enun = q.get("enunciado", "")
        if not enun.strip():
            errors.append(f"Enunciado vazio em {qid}")
        if enun.count("<u>") != enun.count("</u>"):
            errors.append(f"Tags <u> desbalanceadas no enunciado de {qid}")

        gab = q.get("gabarito")
        if gab not in alts or len(str(gab)) != 1:
            errors.append(f"Gabarito invalido em {qid}: {gab}")
        if q.get("gabarito_status") not in ("definitivo", "preliminar"):
            errors.append(f"gabarito_status invalido em {qid}: {q.get('gabarito_status')}")

        tb_id = q.get("texto_base_id")
        if tb_id is not None:
            tb = (data.get("textos_base") or {}).get(tb_id)
            if not tb or not str(tb.get("conteudo", "")).strip():
                errors.append(f"texto_base_id orfao ou vazio em {qid}: {tb_id}")

        tid = q.get("tema_id")
        if tid not in tax:
            errors.append(f"tema_id invalido em {qid}: {tid}")
        else:
            exp_slug, exp_nome = tax[tid]
            if q.get("tema_slug") != exp_slug or q.get("tema_nome") != exp_nome:
                errors.append(f"tema_slug/tema_nome inconsistente em {qid}: ({q.get('tema_slug')}, {q.get('tema_nome')}) != ({exp_slug}, {exp_nome})")

        sub = q.get("subtemas") or []
        if not (1 <= len(sub) <= 2):
            errors.append(f"Quantidade de subtemas invalida em {qid}: {sub}")

        blob = enun + " " + " ".join(alts.values())
        for bad in ("[Tirinha]", "[O cartaz]", "[Charge]", "ANULADA"):
            if bad.lower() in blob.lower():
                warnings.append(f"Termo suspeito '{bad}' em {qid}")

        # Verifica ocorrencias bizarras de OCR/colagem
        if "senhor dos aneis" in blob.lower():
            warnings.append(f"Artefato de OCR detectado em {qid}: 'senhor dos aneis'")

    print(f"=== VALIDACAO: {path} (materia={materia_id or 'padrao'}) ===")
    print(f"Total questoes: {len(qs)} | Provas distintas: {len(meta.get('provas_incluidas', []))}")
    if multi_strict:
        inb_cnt = sum(1 for q in qs if "inb_2026" in (q.get("editais") or []))
        print(f"Modelos: Banco Completo={len(qs)} | INB 2026={inb_cnt} | Extras={len(qs) - inb_cnt}")
    print(f"Textos-base: {len(data.get('textos_base', {}))}")
    print(f"Gabarito status: {dict(Counter(q.get('gabarito_status', 'desconhecido') for q in qs))}")
    print(f"Tipos: {dict(Counter(q.get('tipo_questao', 'multipla_escolha') for q in qs))}")
    if any("banca" in q for q in qs):
        print(f"Top bancas: {Counter(q.get('banca', 'desconhecida') for q in qs).most_common(10)}")
    print(f"Com comentario: {sum(1 for q in qs if str(q.get('comentario') or '').strip())}")
    print(f"Sublinhados recuperados: {sum(1 for q in qs if q.get('sublinhado_recuperado'))}")
    if meta.get("descartadas_resumo"):
        print(f"Descartadas resumo: {meta.get('descartadas_resumo', {})}")

    print("\n--- Distribuicao por Tema ---")
    tc = Counter(q["tema_id"] for q in qs)
    for tid in sorted(tax.keys()):
        slug, nome = tax[tid]
        print(f"  {tid}. {nome} ({slug}): {tc.get(tid, 0)}")

    print("\n--- Distribuicao por Ano ---")
    ac = Counter(q["ano"] for q in qs)
    recent = sum(v for k, v in ac.items() if isinstance(k, int) and k >= 2023)
    older = sum(v for k, v in ac.items() if isinstance(k, int) and k < 2023)
    sem_ano = sum(v for k, v in ac.items() if not isinstance(k, int))
    print(f"  2023-2026: {recent} | Anteriores (<=2022): {older} | Sem ano: {sem_ano}")
    print("  Detalhado:", {k: ac[k] for k in sorted((k for k in ac if isinstance(k, int)))})

    print("\n--- Distribuicao por Nivel ---")
    print(" ", dict(Counter(q["nivel"] for q in qs)))

    if warnings:
        print(f"\nAVISOS ({len(warnings)}):")
        for w in warnings[:20]:
            print("  !", w)

    if errors:
        print(f"\nFALHOU COM {len(errors)} ERRO(S):")
        for e in errors[:30]:
            print("  X", e)
        return 1

    print("\nSTATUS: 100% APROVADO (0 erros criticos)")

    if not multi_strict:
        # 2 amostras completas (modo legado PT)
        sample_2025 = next((q for q in qs if q["ano"] == 2025 and not q.get("sublinhado_recuperado")), None)
        sample_u = next((q for q in qs if q.get("sublinhado_recuperado")), None)
        print("\n=== AMOSTRA 1 (Questao 2025) ===")
        if sample_2025:
            print(json.dumps(sample_2025, ensure_ascii=False, indent=2))
        print("\n=== AMOSTRA 2 (Questao com sublinhado recuperado <u>...</u>) ===")
        if sample_u:
            print(json.dumps(sample_u, ensure_ascii=False, indent=2))
    return 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="app/data/questoes.json")
    ap.add_argument("--materias", default=None, help="Caminho para app/data/materias.json (valida schema multi-materias)")
    args = ap.parse_args()
    sys.exit(validate(args.input, args.materias, multi_strict=bool(args.materias)))


if __name__ == "__main__":
    main()
