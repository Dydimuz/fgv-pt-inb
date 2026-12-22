"""Auditoria reproduzivel dos arquivos raw_txt/q_PT_*.txt."""

from __future__ import annotations

import glob
import hashlib
import os
import re
import unicodedata
from collections import Counter


def norm_text(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def extract_year(s: str) -> int | None:
    years = re.findall(r"\b(199\d|200\d|201\d|202\d)\b", s)
    return int(years[-1]) if years else None


def classify_banca(banca_raw: str) -> str:
    b = banca_raw.upper()
    if re.search(r"\bFGV\b", b):
        return "FGV"
    for other in (
        "CESPE", "CEBRASPE", "FCC", "VUNESP", "CESGRANRIO", "QUADRIX",
        "IBFC", "IADES", "AOCP", "IDECAN", "CONSULPLAN", "FUNDEP",
        "UFPR", "FUNDATEC", "INÉDITA", "INEDITA",
    ):
        if re.search(r"\b" + other + r"\b", b):
            return other
    return "SEM_BANCA_EXPLICITA"


def quick_extract_items(path: str) -> tuple[str, list[tuple[str, str, str, str]]]:
    name = os.path.basename(path)
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()

    items: list[tuple[str, str, str, str]] = []

    if name in ("q_PT_13.txt", "q_PT_14.txt", "q_PT_15.txt"):
        for blk in re.split(r"(?=^####\s+)", text, flags=re.M)[1:]:
            if "| **Banca**" not in blk and "| **Conteúdo" not in blk:
                continue

            def gf(pattern: str) -> str:
                m = re.search(r"\|\s*\*\*" + pattern + r"\*\*\s*\|\s*(.*?)\s*\|", blk)
                return m.group(1).strip() if m else ""

            items.append((
                gf("Banca"),
                gf("Conteúdo da Questão") + "\n" + gf(r"Alternativas(?:\s*\([^)]*\))?"),
                gf("Gabarito"),
                gf("Comentários"),
            ))
        return "Tabela Chave-Valor", items

    if name in ("q_PT_02.txt", "q_PT_05.txt", "q_PT_06.txt", "q_PT_08.txt"):
        for line in text.splitlines():
            if not line.strip().startswith("|"):
                continue
            parts = [p.strip() for p in line.strip().strip("|").split("|")]
            if len(parts) < 3:
                continue
            if parts[0].startswith(":---") or parts[0].startswith("---") or "Banca" in parts[0]:
                continue
            banca = re.sub(r"\*\*", "", parts[0]).strip()
            items.append((banca, parts[1], parts[2], parts[3] if len(parts) > 3 else ""))
        return "Tabela 4 colunas", items

    if name in ("q_PT_04.txt", "q_PT_07.txt"):
        for line in text.splitlines():
            if not line.strip().startswith("|"):
                continue
            parts = [p.strip() for p in line.strip().strip("|").split("|")]
            if len(parts) < 2:
                continue
            if parts[0].startswith(":---") or parts[0].startswith("---") or parts[0] == "Banca":
                continue
            banca = re.sub(r"\*\*", "", parts[0]).strip()
            cell = parts[1]
            m_gab = re.search(r"\*\*Gabarito:?\*\*:?\s*([^<\n]+)", cell, re.I)
            gab = m_gab.group(1).strip() if m_gab else ""
            m_com = re.search(r"\*\*Comentários:?\*\*(.*)", cell, re.I)
            com = m_com.group(1).strip() if m_com else ""
            body = cell.split("**Gabarito")[0].split("**Comentários")[0]
            items.append((banca, body, gab, com))
        return "Tabela 2 colunas", items

    if name == "q_PT_01.txt":
        for blk in re.split(r"(?=^###\s+Quest[aã]o\s+\d+)", text, flags=re.M)[1:]:
            m_b = re.search(r"\*\*Banca:\*\*\s*(.+)", blk)
            if not m_b:
                continue
            m_gab = re.search(r"\*\*Gabarito:\*\*\s*(.+)", blk)
            m_com = re.search(r"\*\*Comentários:\*\*\s*(.+)", blk, re.S)
            m_body = re.search(r"\*\*Conteúdo da Questão:\*\*\s*(.*?)(?=\*\*Gabarito:|\Z)", blk, re.S)
            items.append((
                m_b.group(1).strip(),
                m_body.group(1).strip() if m_body else "",
                m_gab.group(1).strip() if m_gab else "",
                m_com.group(1).strip() if m_com else "",
            ))
        return "Blocos ### Questão", items

    if name == "q_PT_03.txt":
        for blk in re.split(r"(?=^####\s+)", text, flags=re.M)[1:]:
            m_b = re.search(r"\*\*Banca(?:/Ano)?:\*\*\s*(.+)", blk)
            if not m_b:
                continue
            m_gab = re.search(r"\*\*Gabarito:\*\*\s*(.+)", blk)
            m_com = re.search(r"\*\*Comentários:\*\*\s*(.+)", blk, re.S)
            m_body = re.search(r"\*\*Conteúdo da Questão:\*\*\s*(.*?)(?=\*\*Gabarito:|\Z)", blk, re.S)
            items.append((
                m_b.group(1).strip(),
                m_body.group(1).strip() if m_body else "",
                m_gab.group(1).strip() if m_gab else "",
                m_com.group(1).strip() if m_com else "",
            ))
        return "Blocos #### N.", items

    if name in ("q_PT_09.txt", "q_PT_12.txt"):
        for blk in re.split(r"(?=^####\s+)", text, flags=re.M)[1:]:
            if "**Banca:**" not in blk and "**Conteúdo" not in blk:
                continue
            hdr = blk.splitlines()[0]
            m_b = re.search(r"\*\*Banca:\*\*\s*(.+)", blk)
            banca = f"{hdr} | {m_b.group(1).strip()}" if m_b else hdr
            m_gab = re.search(r"\*\*Gabarito:\*\*\s*(.+)", blk)
            m_com = re.search(r"\*\*Comentários:\*\*\s*(.+)", blk, re.S)
            m_body = re.search(r"\*\*Conteúdo[^:]*:\*\*\s*(.*?)(?=\*\s+\*\*Gabarito:|\*\*Gabarito:|\Z)", blk, re.S)
            items.append((
                banca,
                m_body.group(1).strip() if m_body else "",
                m_gab.group(1).strip() if m_gab else "",
                m_com.group(1).strip() if m_com else "",
            ))
        return "Blocos #### + Bullets", items

    if name in ("q_PT_10.txt", "q_PT_11.txt"):
        for blk in re.split(r"(?=^####\s+)", text, flags=re.M)[1:]:
            if "**Conteúdo da Questão:**" not in blk:
                continue
            hdr = blk.splitlines()[0]
            banca = re.sub(r"^####\s*\d*\.?\s*", "", hdr).strip()
            m_gab = re.search(r"\*\*Gabarito:\*\*\s*(.+)", blk)
            m_com = re.search(r"\*\*Comentários:\*\*\s*(.+)", blk, re.S)
            m_body = re.search(r"\*\*Conteúdo da Questão:\*\*\s*(.*?)(?=\*\*Gabarito:|\Z)", blk, re.S)
            items.append((
                banca,
                m_body.group(1).strip() if m_body else "",
                m_gab.group(1).strip() if m_gab else "",
                m_com.group(1).strip() if m_com else "",
            ))
        return "Blocos #### N. (FGV)", items

    return "Desconhecido", items


def main() -> None:
    files = sorted(glob.glob(os.path.join("raw_txt", "q_PT_*.txt")))
    if not files:
        print("Nenhum arquivo encontrado em raw_txt/q_PT_*.txt")
        return

    bancas = Counter()
    anos_fgv = Counter()
    hashes_fgv = Counter()
    total = 0
    fgv_total = 0

    print(f"{'Arquivo':12s} | {'Qts':4s} | {'FGV':4s} | {'SemGab':6s} | Formato")
    print("-" * 70)
    for path in files:
        fmt, items = quick_extract_items(path)
        fgv_cnt = 0
        no_gab = 0
        for banca, body, gab, _com in items:
            total += 1
            cat = classify_banca(banca)
            bancas[cat] += 1
            if not gab.strip():
                no_gab += 1
            if cat == "FGV":
                fgv_cnt += 1
                fgv_total += 1
                anos_fgv[extract_year(banca)] += 1
                h = hashlib.sha1(norm_text(body)[:100].encode("utf-8")).hexdigest()[:16]
                hashes_fgv[h] += 1
        print(f"{os.path.basename(path):12s} | {len(items):4d} | {fgv_cnt:4d} | {no_gab:6d} | {fmt}")

    print("-" * 70)
    print(f"Total: {total} | FGV explicita: {fgv_total}")
    print("Bancas:", dict(bancas.most_common()))
    print("FGV por ano:", {k: anos_fgv[k] for k in sorted(anos_fgv, key=lambda x: (x is None, x or 0))})
    dups = sum(v - 1 for v in hashes_fgv.values() if v > 1)
    print(f"Duplicatas estimadas FGV (hash 100 chars): {dups}")


if __name__ == "__main__":
    main()
