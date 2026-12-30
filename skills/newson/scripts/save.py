"""Grava o rascunho em produção. Sem --confirm, só mostra o que faria.

  save.py draft.json              mostra
  save.py draft.json --confirm    grava, depois do OK da pessoa

  create      cria o feed e o newson dele
  add_newson  cria o newson de um feed que já existe
  debug       guarda uma cópia do newson atual e o troca
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from copy import deepcopy

import common


def validate(draft: dict) -> None:
    from palver_toolbox.toolbox.datasources.newson_config_utils import (
        NewsonValidationError,
        parse_newson,
    )

    if draft.get("mode") not in ("create", "add_newson", "debug"):
        raise common.SkillError(f"Modo desconhecido: {draft.get('mode')!r}.")
    if draft["mode"] != "create" and not draft.get("feed_id"):
        raise common.SkillError("O rascunho não tem feed_id.")
    try:
        parse_newson(draft["newson"])
    except NewsonValidationError as error:
        raise common.SkillError(f"Newson inválido: {error}")
    cells = draft["newson"]["article_listing"]["extraction"].get("listing_cells") or []
    for cell in cells:
        main = cell.get("article_path" if cell.get("type") == "json" else "article_selector")
        if not main:
            raise common.SkillError("Há uma listing cell sem seletor.")
    if not cells:
        raise common.SkillError("O newson não tem listing cell: ele não listaria nada.")


def fingerprint(draft: dict) -> str:
    """O OK vale para este conteúdo. Se ele mudar, o código muda."""
    content = {k: draft.get(k) for k in ("mode", "feed_id", "portal_id", "feed", "newson")}
    raw = json.dumps(content, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:10]


async def check_current(draft: dict) -> list[dict]:
    """Para se o banco não está mais como estava quando o rascunho nasceu."""
    if draft["mode"] == "create":
        return []
    stored = await common.stored_newsons(draft["feed_id"])
    if draft["mode"] == "add_newson" and stored:
        raise common.SkillError("Alguém criou um newson para este feed. Rode load.py de novo.")
    if draft["mode"] == "debug" and (
        not stored or stored[0] != draft.get("previous_newson")
    ):
        raise common.SkillError("O newson mudou no banco desde o load.py. Rode load.py de novo.")
    return stored


async def create_feed(draft: dict) -> str:
    from palver_toolbox.database import feeds_collection
    from palver_toolbox.model.datasources.news import FeedModel

    model = FeedModel(**{k: v for k, v in draft["feed"].items() if k != "_id"})
    document = model.dict(by_alias=True, exclude={"old_kind"})
    document.pop("_id", None)
    result = await feeds_collection.objects.insert_one(document)
    return str(result.inserted_id)


async def save(draft: dict) -> dict:
    from palver_toolbox.toolbox.datasources.newson_config_utils import (
        save_newson_for_feed,
    )

    stored = await check_current(draft)
    result: dict = {}
    newson = deepcopy(draft["newson"])
    feed_id = draft["feed_id"]

    if draft["mode"] == "create":
        feed_id = await create_feed(draft)
        result["created_feed"] = feed_id
    elif draft["mode"] == "debug":
        backup = common.BACKUP_DIR / f"{feed_id}-{common.stamp()}.json"
        result["backup"] = str(common.write_json(backup, stored[0]))

    try:
        saved = await save_newson_for_feed(
            newson, feed_id=feed_id, portal_id=draft["portal_id"]
        )
    except Exception as error:
        if draft["mode"] == "create":
            raise common.SkillError(
                f"O feed {feed_id} foi criado, mas o newson falhou: {error}. "
                f"Continue com load.py --feed-id {feed_id}."
            )
        raise
    return {**result, "feed_id": feed_id, "newson_id": str(saved.oid)}


async def read_back(feed_id: str) -> dict:
    from bson import ObjectId
    from palver_toolbox.database import feeds_collection

    feed = await feeds_collection.objects.find_one({"_id": ObjectId(feed_id)})
    newsons = await common.stored_newsons(feed_id)
    if not feed or not newsons:
        raise common.SkillError(f"Não encontrei o feed {feed_id} e o newson dele ao reler.")
    return {"feed": common.json_safe(feed), "newson": newsons[0]}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("draft")
    p.add_argument(
        "--confirm", metavar="CODIGO", help="o código mostrado na prévia que a pessoa aprovou"
    )
    return p


async def main() -> int:
    args = parser().parse_args()
    common.setup(read_only=not args.confirm)
    common.capture_logs()
    draft = common.read_draft(args.draft)
    validate(draft)

    # Nome escolhido pela pessoa ("dominio business - Newson") fica como está.
    # Feed antigo pode não ter domain; o nome só é refeito ao criar.
    numbered = draft["mode"] == "create" and re.fullmatch(
        rf"{re.escape(draft['feed']['domain'])} \d+ - Newson", draft["feed"]["name"]
    )
    if numbered:
        # O próximo número é o de agora: outro feed pode ter nascido no meio.
        name = common.next_feed_name(
            draft["feed"]["domain"], await common.feed_names(draft["feed"]["domain"])
        )
        draft["feed"]["name"] = name
        draft["newson"]["root"]["feed_name"] = name
    code = fingerprint(draft)

    if not args.confirm:
        await check_current(draft)
        common.show(
            {
                "wrote": False,
                "mode": draft["mode"],
                "feed": draft["feed"] if draft["mode"] == "create" else "não muda",
                "previous_newson": draft.get("previous_newson"),
                "newson": draft["newson"],
                "confirm": code,
            }
        )
        return 0

    if args.confirm != code:
        raise common.SkillError(
            "O código não bate com este rascunho. Mostre a prévia de novo e peça outro OK."
        )
    result = await save(draft)
    common.show({"wrote": True, **result, **await read_back(result["feed_id"])})
    return 0


if __name__ == "__main__":
    common.run(main)
