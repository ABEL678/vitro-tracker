# -*- coding: utf-8 -*-
"""Сборка выходного .xlsm для функции «Добавить статусы СО и ВОР».

Единственный путь правки — точечная замена sheetN.xml листа с основной
таблицей (vitro.xlsm_patch). openpyxl не используется ни на выходе, ни
как промежуточный шаг: drawings, tables, vbaProject.bin, styles.xml и
прочие части переносятся байт-в-байт.

КОНТРАКТ ВОЗВРАТА (вызывающий код в vitro/ui/so_vr.py читает .get):
  {"payload": bytes, "sheet": str}   — успех;
  {"error": str}                     — ошибка (в т.ч. нет таблицы);
  {"sheets": [...]}                  — нужно выбрать лист вручную.
"""
from __future__ import annotations

import hashlib
import time
import zipfile

from vitro.xlsm_patch import enrich_xlsm_in_place
from vitro.xlsm_sheet_pick import sheet_name_for_part


def _part_hashes(data: bytes) -> dict[str, str]:
    with zipfile.ZipFile(__import__("io").BytesIO(data)) as zf:
        return {info.filename: hashlib.sha256(zf.read(info.filename)).hexdigest()
                for info in zf.infolist()}


def build_enriched_xlsm(source_bytes: bytes, sheet_name: str | None,
                        sovr_data, is_xlsm: bool) -> dict:
    """Обогатить книгу статусами СО/ВОР, не ломая её структуру."""
    t_all = time.perf_counter()
    try:
        payload = enrich_xlsm_in_place(source_bytes, sheet_name, sovr_data, is_xlsm)
        if payload == source_bytes:
            raise RuntimeError(
                "правка не изменила файл: детект шапки/лист/правку XML проверьте")

        # Контроль целостности: различаться должны ровно 1–2 части
        # (sheetN.xml и, при необходимости, его rels). Иначе — не отдаём
        # пользователю повреждённую книгу.
        before = _part_hashes(source_bytes)
        after = _part_hashes(payload)
        diff = sorted(k for k in set(before) | set(after)
                      if before.get(k) != after.get(k))
        print(f"[enrich] sha256 частей: различается {len(diff)}: {diff}",
              flush=True)
        if len(diff) > 2:
            raise RuntimeError(
                f"правка затронула {len(diff)} частей архива вместо 1–2: {diff}")

        part = diff[0] if len(diff) == 1 else next(
            (k for k in diff if "worksheets/sheet" in k), None)
        name = sheet_name_for_part(source_bytes, part)
        print(f"[enrich] [TIMING] build_enriched_xlsm: "
              f"{time.perf_counter() - t_all:.2f} с", flush=True)
        return {"payload": payload, "sheet": name}
    except Exception as exc:  # noqa: BLE001
        print(f"[enrich] ошибка: {exc}", flush=True)
        return {"error": f"Обогащение не выполнено: {exc}"}
