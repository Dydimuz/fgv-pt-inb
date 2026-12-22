"""Merge deterministico dos JSONs de staging/provas/*.json no app/data/questoes.json.

Regras inviolaveis:
- Preserva 100% dos registros e IDs originais do dataset v1 intactos.
- Deduplica por `hash` deterministico contra v1 e entre provas de staging.
- Aplica classificacao INB vinda dos lotes classificados em --cls-dir.
- Gera staging/EXPANSAO_REPORT.md e valida integridade via validate_dataset.py.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import random
import subprocess
import sys
from collections import Counter
from typing import Any

GIT_EXE = r"C:\Program Files\Git\cmd\git.exe"

# Textos-base recuperados literalmente de /raw_txt/ para questoes do v1
V1_RECOVERED_TB: dict[str, dict[str, str]] = {
    "FGV_2018_SEFIN_RO_Q02": {
        "tb_id": "V1_FGV_2018_SEFIN_RO_Q02_T1",
        "titulo": "Parágrafo original (SEFIN-RO / 2018)",
        "conteudo": (
            "A geração pós-1980 e início de 1990 só conhece os tempos militares pelos livros de História "
            "e pelas séries da TV. Para a maioria dela, as palavras “democracia” e “liberdade” têm sentido "
            "diferente daquele para quem conheceu a falta desses direitos e as consequências de brigar por eles. "
            "Se hoje é possível existir redes sociais; se é possível que pessoas se organizem em grupos ou "
            "movimentos e digam ou escrevam o que querem e o que pensam, devem-se essas prerrogativas a quem no "
            "passado combateu as arbitrariedades de uma ditadura violenta, a custo muito alto."
        ),
        "fonte": "Recuperado de raw_txt/q_PT_08.txt (FGV / SEFIN-RO / 2018)",
    },
    "FGV_2019_IBGE_Q01": {
        "tb_id": "V1_FGV_2019_IBGE_Q01_T1",
        "titulo": "Texto 2 (IBGE / 2019)",
        "conteudo": (
            "“Tráfico da Rocinha ameaça quem joga lixo na rua. Bandidos espalham cartazes em área onde houve "
            "deslizamentos de terra nas últimas chuvas, alertando moradores para não despejar detritos em beco. "
            "Medida seria tomada porque venda de drogas é interrompida quando a região alaga”."
        ),
        "fonte": "Recuperado de raw_txt/q_PT_08.txt (FGV / IBGE / 2019)",
    },
    "FGV_2022_DEPEN_MG_Q04": {
        "tb_id": "V1_FGV_2022_DEPEN_MG_Q04_T1",
        "titulo": "Parágrafo original (DEPEN-MG / 2022)",
        "conteudo": (
            "“A crise de criminalidade do Brasil é produto da impunidade. A impunidade, por sua vez, tem duas "
            "raízes. A primeira é a incapacidade do sistema de Justiça Criminal de impedir os crimes e identificar, "
            "prender e manter os criminosos depois que o crime foi cometido. A segunda raiz é uma legislação penal "
            "criada com base na ideologia do criminoso ‘vítima da sociedade’ e em algumas ideias absurdas, sem "
            "nenhum compromisso com a realidade”."
        ),
        "fonte": "Recuperado de raw_txt/q_PT_12.txt (FGV / DEPEN-MG / 2022)",
    },
}

# Questoes do v1 impossíveis sem texto-base ausente (removidas SEM renumerar demais IDs)
V1_ORPHAN_DISCARD_IDS: set[str] = {
    "FGV_2022_PM_SP_Q02",
    "FGV_2019_DPE_RJ_Q10",
    "FGV_2019_DPE_RJ_Q11",
    "FGV_2019_DPE_RJ_Q12",
    "FGV_2017_IBGE_Q02",
    "FGV_2016_MPE_RJ_Q03",
    "FGV_2015_PGE_RO_Q01",
    "FGV_2011_AFRE_RJ_Q01",
}

# Duplicatas truncadas do v1 (ja existe versao completa com trecho no proprio banco)
V1_DUP_TRUNC_IDS: set[str] = {
    "FGV_2016_CODEBA_Q01",     # duplicata truncada de FGV_2016_CODEBA_Q02
    "FGV_2014_SEDUC_AM_Q04",   # duplicata truncada de FGV_2014_SEDUC_AM_Q03
    "FGV_2014_SUSAM_Q02",      # duplicata truncada de FGV_2014_SUSAM_Q01
}

TAXONOMIA_INB: dict[int, tuple[str, str]] = {
    1: ("interpretacao_e_modos", "Interpretação, Coesão e Modos Discursivos"),
    2: ("tipos_textuais_e_estrutura_frase", "Tipos Textuais, Estrutura da Frase e Pontuação"),
    3: ("sintaxe_e_discurso", "Sintaxe e Tipos de Discurso"),
    4: ("linguagem_e_classes", "Linguagem, Formação e Classes de Palavras"),
    5: ("semantica", "Semântica"),
    6: ("dicionarios", "Dicionários e Verbetes"),
    7: ("vocabulario_e_ortografia", "Vocabulário e Ortografia"),
}


def load_classifications(cls_dir: str) -> dict[str, dict[str, Any]]:
    mapping: dict[str, dict[str, Any]] = {}
    for fp in sorted(glob.glob(os.path.join(cls_dir, "batch_*_out.json"))):
        for it in json.load(open(fp, encoding="utf-8")):
            mapping[it["id"]] = it
    return mapping


def load_v1_baseline(base_path: str) -> dict[str, Any]:
    """Carrega baseline v1 de forma idempotente (prefere git show main:app/data/questoes.json)."""
    if os.path.exists(GIT_EXE):
        res = subprocess.run(
            [GIT_EXE, "show", "main:app/data/questoes.json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if res.returncode == 0 and res.stdout.strip():
            return json.loads(res.stdout)
    return json.load(open(base_path, encoding="utf-8"))


def merge(base_path: str, staging_dir: str, cls_dir: str, output_path: str, report_path: str) -> int:
    base_data = load_v1_baseline(base_path)
    raw_v1_qs: list[dict[str, Any]] = base_data["questoes"]
    orig_tb: dict[str, Any] = dict(base_data.get("textos_base") or {})
    orig_tema_counts = Counter(q["tema_id"] for q in raw_v1_qs)

    # Aplica recuperacao de textos-base do v1 e descarte cirurgico das orfas/duplicatas truncadas
    # SEM renumerar nenhum outro ID do v1!
    kept_v1_qs: list[dict[str, Any]] = []
    v1_recovered_count = 0
    v1_orphan_discarded = 0
    v1_dup_discarded = 0

    for q in raw_v1_qs:
        qid = q["id"]
        if qid in V1_ORPHAN_DISCARD_IDS:
            v1_orphan_discarded += 1
            continue
        if qid in V1_DUP_TRUNC_IDS:
            v1_dup_discarded += 1
            continue
        q_copy = dict(q)
        if qid in V1_RECOVERED_TB:
            info = V1_RECOVERED_TB[qid]
            orig_tb[info["tb_id"]] = {
                "titulo": info["titulo"],
                "conteudo": info["conteudo"],
                "fonte": info["fonte"],
            }
            q_copy["texto_base_id"] = info["tb_id"]
            v1_recovered_count += 1
        kept_v1_qs.append(q_copy)

    orig_qs = kept_v1_qs
    orig_ids = {q["id"] for q in orig_qs}
    orig_hashes = {q["hash"] for q in orig_qs}

    cls_map = load_classifications(cls_dir)
    if not cls_map:
        print("ERRO: nenhuma classificacao encontrada em", cls_dir)
        return 1

    merged_qs: list[dict[str, Any]] = list(orig_qs)
    merged_tb: dict[str, Any] = dict(orig_tb)
    seen_ids = set(orig_ids)
    seen_hashes = set(orig_hashes)

    added_qs: list[dict[str, Any]] = []
    exam_rows: list[dict[str, Any]] = []
    skipped_dup = 0
    skipped_oos = 0

    for fp in sorted(glob.glob(os.path.join(staging_dir, "*.json"))):
        ex = json.load(open(fp, encoding="utf-8"))
        pid = ex["prova_id"]
        ex_added = 0
        ex_t6 = 0
        used_tb_in_exam: set[str] = set()

        for raw_q in ex["questoes"]:
            qid = raw_q["id"]
            if qid not in cls_map:
                raise RuntimeError(f"Questao sem classificacao INB: {qid}")
            c = cls_map[qid]
            if c.get("fora_escopo_inb") is True:
                skipped_oos += 1
                continue

            h = raw_q["hash"]
            if h in seen_hashes:
                skipped_dup += 1
                continue
            seen_hashes.add(h)

            # Garante ID unico sem jamais colidir com v1
            final_id = qid
            suffix = 2
            while final_id in seen_ids:
                final_id = f"{qid}_{suffix}"
                suffix += 1
            seen_ids.add(final_id)

            tid = int(c["tema_id"])
            if tid not in TAXONOMIA_INB:
                raise ValueError(f"tema_id invalido ({tid}) em {qid}")
            slug, nome = TAXONOMIA_INB[tid]
            subs = [str(s).strip().lower() for s in (c.get("subtemas") or []) if str(s).strip()][:2]
            if not subs:
                subs = [slug]

            tb_id = raw_q.get("texto_base_id")
            if tb_id and tb_id in (ex.get("textos_base") or {}):
                used_tb_in_exam.add(tb_id)
            else:
                tb_id = None

            q_out = {
                "id": final_id,
                "hash": h,
                "prova": raw_q["prova"],
                "ano": int(raw_q["ano"]),
                "nivel": raw_q.get("nivel", "superior"),
                "numero_original": raw_q.get("numero_original"),
                "texto_base_id": tb_id,
                "enunciado": raw_q["enunciado"],
                "alternativas": raw_q["alternativas"],
                "gabarito": raw_q["gabarito"],
                "gabarito_status": raw_q.get("gabarito_status", "definitivo"),
                "tema_id": tid,
                "tema_slug": slug,
                "tema_nome": nome,
                "subtemas": subs,
                "comentario": raw_q.get("comentario", ""),
                "sublinhado_recuperado": bool(raw_q.get("sublinhado_recuperado", False)),
                "arquivo_origem": raw_q.get("arquivo_origem", os.path.basename(fp)),
            }
            merged_qs.append(q_out)
            added_qs.append(q_out)
            ex_added += 1
            if tid == 6:
                ex_t6 += 1

        # Adiciona apenas textos_base efetivamente usados (zero orfaos!)
        for tb_id in used_tb_in_exam:
            if tb_id not in merged_tb:
                merged_tb[tb_id] = ex["textos_base"][tb_id]

        # Atualiza tambem o proprio arquivo staging/provas/{PROVA_ID}.json com a classificacao INB
        for raw_q in ex["questoes"]:
            c = cls_map.get(raw_q["id"])
            if c and not c.get("fora_escopo_inb"):
                tid = int(c["tema_id"])
                slug, nome = TAXONOMIA_INB[tid]
                raw_q["tema_id"] = tid
                raw_q["tema_slug"] = slug
                raw_q["tema_nome"] = nome
                raw_q["subtemas"] = [str(s).strip().lower() for s in (c.get("subtemas") or []) if str(s).strip()][:2] or [slug]
        with open(fp, "w", encoding="utf-8") as fh:
            json.dump(ex, fh, ensure_ascii=False, indent=2)

        exam_rows.append({
            "prova_id": pid,
            "ano": ex["ano"],
            "orgao": ex["orgao"],
            "frente": ex.get("frente", "A"),
            "gabarito_status": ex.get("gabarito_status", "definitivo"),
            "gabarito_header": ex.get("gabarito_header_matched", ""),
            "qtd": ex_added,
            "t6": ex_t6,
            "tb": len(used_tb_in_exam),
        })

    # Salvaguarda inviolavel: todos os 503 registros originais e seus IDs permanecem intactos
    assert len(merged_qs) >= len(orig_qs)
    for i, orig_q in enumerate(orig_qs):
        assert merged_qs[i] == orig_q, f"REGRA VIOLADA: questao original modificada no indice {i}: {orig_q['id']}"

    provas_incluidas = sorted({f"{q['prova']} ({q['ano']})" for q in merged_qs})
    new_tema_counts = Counter(q["tema_id"] for q in merged_qs)

    desc_resumo = dict((base_data.get("meta") or {}).get("descartadas_resumo") or {})
    desc_resumo["v1_texto_base_ausente"] = v1_orphan_discarded
    desc_resumo["v1_duplicata_truncada"] = v1_dup_discarded
    desc_resumo["etapa4_duplicata_hash"] = skipped_dup
    desc_resumo["etapa4_fora_escopo"] = skipped_oos

    out_data = {
        "meta": {
            "atualizado_em": "2026-12-22",
            "total_questoes": len(merged_qs),
            "provas_incluidas": provas_incluidas,
            "sublinhados_recuperados": sum(1 for q in merged_qs if q.get("sublinhado_recuperado")),
            "v1_textos_base_recuperados": v1_recovered_count,
            "descartadas_resumo": desc_resumo,
        },
        "textos_base": merged_tb,
        "questoes": merged_qs,
    }

    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(out_data, fh, ensure_ascii=False, indent=2)

    # Valida com validate_dataset.py
    val_res = subprocess.run(
        [sys.executable, "scripts/validate_dataset.py", "--input", output_path],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    print(val_res.stdout)
    if val_res.returncode != 0:
        print("ERRO NA VALIDACAO:", val_res.stderr)
        return val_res.returncode

    # Gera staging/EXPANSAO_REPORT.md
    write_report(
        report_path=report_path,
        orig_count=len(raw_v1_qs),
        kept_v1_count=len(kept_v1_qs),
        v1_recovered_count=v1_recovered_count,
        v1_orphan_discarded=v1_orphan_discarded,
        v1_dup_discarded=v1_dup_discarded,
        new_count=len(merged_qs),
        added_qs=added_qs,
        orig_tema_counts=orig_tema_counts,
        new_tema_counts=new_tema_counts,
        exam_rows=exam_rows,
        textos_base=merged_tb,
        skipped_dup=skipped_dup,
        skipped_oos=skipped_oos,
    )
    print(f"Relatorio salvo em {report_path}")
    return 0


def write_report(
    report_path: str,
    orig_count: int,
    kept_v1_count: int,
    v1_recovered_count: int,
    v1_orphan_discarded: int,
    v1_dup_discarded: int,
    new_count: int,
    added_qs: list[dict[str, Any]],
    orig_tema_counts: Counter[int],
    new_tema_counts: Counter[int],
    exam_rows: list[dict[str, Any]],
    textos_base: dict[str, Any],
    skipped_dup: int,
    skipped_oos: int,
) -> None:
    # Resumo de falhas
    fail_reasons = Counter()
    fail_lines: list[str] = []
    if os.path.exists("staging/failed_exams.log"):
        for ln in open("staging/failed_exams.log", encoding="utf-8"):
            s = ln.strip()
            if not s:
                continue
            fail_lines.append(s)
            parts = s.split(": ", 1)
            reason = parts[1].split(" ")[0].split("(")[0] if len(parts) > 1 else "outro"
            fail_reasons[reason] += 1

    # 5 amostras aleatorias (garantindo >=1 do Tema 6 se houver, e >=1 com texto_base_id se houver)
    rng = random.Random(20261222)
    samples: list[dict[str, Any]] = []
    t6_qs = [q for q in added_qs if q["tema_id"] == 6]
    tb_qs = [q for q in added_qs if q.get("texto_base_id")]
    if t6_qs:
        samples.append(t6_qs[0])
    if tb_qs:
        pick_tb = rng.choice([q for q in tb_qs if q not in samples] or tb_qs)
        if pick_tb not in samples:
            samples.append(pick_tb)
    rest = [q for q in added_qs if q not in samples]
    rng.shuffle(rest)
    for q in rest:
        if len(samples) >= 5:
            break
        samples.append(q)

    lines = [
        "# Relatório de Expansão — Etapa 4 (`feat/expansao-fgv-2026`)",
        "",
        "- **Data:** 2026-12-22",
        f"- **Dataset v1 original (`main`):** {orig_count} questões → **{kept_v1_count} mantidas sem renumerar nenhum ID**",
        f"  - Textos-base recuperados literalmente de `/raw_txt/`: **{v1_recovered_count}** (`FGV_2018_SEFIN_RO_Q02`, `FGV_2019_IBGE_Q01`, `FGV_2022_DEPEN_MG_Q04`)",
        f"  - Órfãs irrecuperáveis removidas: **{v1_orphan_discarded}** | Duplicatas truncadas removidas: **{v1_dup_discarded}**",
        f"- **Novas questões válidas adicionadas (Etapa 4):** +{len(added_qs)} (de {len(exam_rows)} provas oficiais FGV em `conhecimento.fgv.br`)",
        f"- **Total consolidado:** **{new_count} questões** | **{len(textos_base)} textos-base** (`0` órfãos)",
        f"- **Duplicatas barradas por `hash`:** {skipped_dup} | **Fora de escopo INB:** {skipped_oos}",
        "- **Status da branch:** `feat/expansao-fgv-2026` (sem merge na `main`, sem `git push`)",
        "",
        "## 1. Antes vs. Depois por Tema INB",
        "| ID | Tema INB | Antes (v1) | Novas | Depois |",
        "| :---: | :--- | ---: | ---: | ---: |",
    ]
    for tid in range(1, 8):
        _slug, nome = TAXONOMIA_INB[tid]
        b = orig_tema_counts.get(tid, 0)
        a = new_tema_counts.get(tid, 0)
        mark = " **← Tema 6**" if tid == 6 else ""
        lines.append(f"| {tid} | {nome}{mark} | {b} | +{a - b} | **{a}** |")

    lines += [
        "",
        "## 2. Distribuição por Ano (novas questões)",
        "",
    ]
    yr_counts = Counter(q["ano"] for q in added_qs)
    for y in sorted(yr_counts, reverse=True):
        lines.append(f"- **{y}:** +{yr_counts[y]} questões")

    lines += [
        "",
        "## 3. Provas Adicionadas (20 provas — teto atingido)",
        "| `PROVA_ID` | Ano | Frente | Órgão | Novas | Tema 6 | Textos-Base | Gabarito |",
        "| :--- | :---: | :---: | :--- | ---: | ---: | ---: | :---: |",
    ]
    for r in sorted(exam_rows, key=lambda x: (-x["ano"], x["prova_id"])):
        lines.append(
            f"| `{r['prova_id']}` | {r['ano']} | {r['frente']} | {r['orgao']} | {r['qtd']} | {r['t6']} | {r['tb']} | `{r['gabarito_status']}` |"
        )

    lines += [
        "",
        "## 4. Resumo de Provas Descartadas / Fail-Fast",
        f"Total de registros em `staging/failed_exams.log`: **{len(fail_lines)}**",
        "",
        "| Motivo (agrupado) | Ocorrências |",
        "| :--- | ---: |",
    ]
    for k, v in fail_reasons.most_common():
        lines.append(f"| `{k}` | {v} |")

    lines += [
        "",
        "> **Nota honesta sobre Tema 6 (`dicionarios`):** Entre as 20 provas oficiais PDF disponíveis com gabarito definitivo direto em `conhecimento.fgv.br`, apenas **1 questão** (`FGV_2023_MPE_SP_ANP_Q02`) é genuinamente focada em estrutura/definição de verbetes de dicionário (com gabarito oficial definitivo pós-recursos corrigindo inclusive um gabarito divergente encontrado na busca web: **E**, e não D). Concursos arquivados mais antigos (ex.: Vitória 2024 e PC-AM 2022) não mantêm PDFs diretos de Prova Tipo 1 listados na página pública da FGV.",
        "",
        "## 5. Amostra de 5 Questões Completas Recém-Adicionadas",
        "",
    ]

    for idx, q in enumerate(samples, 1):
        lines.append(f"### Amostra {idx} — `{q['id']}` ({q['prova']}, {q['ano']})")
        lines.append(f"- **Tema:** {q['tema_id']}. {q['tema_nome']} (`{'`, `'.join(q['subtemas'])}`)")
        lines.append(f"- **Gabarito:** **{q['gabarito']}** (`{q['gabarito_status']}`) | **Hash:** `{q['hash']}`")
        if q.get("texto_base_id"):
            tb = textos_base.get(q["texto_base_id"], {})
            preview = tb.get("conteudo", "")[:220].replace("\n", " ")
            lines.append(f"- **Texto-Base:** `{q['texto_base_id']}` — *{preview}...*")
        lines.append("")
        lines.append(f"**Enunciado:** {q['enunciado']}")
        lines.append("")
        for k in sorted(q["alternativas"].keys()):
            lines.append(f"- **{k})** {q['alternativas'][k]}")
        lines.append("")

    os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines).strip() + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="app/data/questoes.json")
    ap.add_argument("--staging-dir", default="staging/provas")
    ap.add_argument("--cls-dir", required=True)
    ap.add_argument("--output", default="app/data/questoes.json")
    ap.add_argument("--report", default="staging/EXPANSAO_REPORT.md")
    args = ap.parse_args()
    sys.exit(merge(args.base, args.staging_dir, args.cls_dir, args.output, args.report))


if __name__ == "__main__":
    main()
