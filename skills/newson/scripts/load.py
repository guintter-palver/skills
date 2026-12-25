"""Lê portal, feed e newson e monta o rascunho. Não grava nada no banco.

  load.py --feed-id <id>
  load.py --portal-id <id> --url https://exemplo.com.br/noticias
  load.py --portal-id <id> --url "https://exemplo.com.br/{CATEGORY}/{PAGE}" \
          --param CATEGORY=politica,economia --param PAGE=1-6
"""

from __future__ import annotations

import argparse
import asyncio
import re

import common

FEED_TEMPLATE = {
    "url": "",
    "name": " - Newson",
    "kind": "universal",
    "portal_id": "",
    "description": "",
    "last_sync": "2026-04-18 13:08:17.045643",
    "heartbeat_at": None,
    "taken_at": "2026-04-18 13:08:11.450000",
    "finished_at": "2026-04-18 13:09:40.831000",
    "in_nats": False,
    "priority": "high",
    "status": "READY",
    "local": False,
    "domain": "",
}


def parse_params(items: list[str], *, same_level: bool = False) -> dict:
    """PAGE=1-6 vira iter_range; CATEGORY=a,b,c vira category_range."""
    params: dict = {}
    for index, item in enumerate(items):
        name, separator, value = item.partition("=")
        if not separator or not re.fullmatch(r"\w+", name) or not value.strip():
            raise common.SkillError(
                f"Parâmetro inválido: {item!r}. Use NOME=1-6 ou NOME=a,b,c."
            )
        level = 1 if same_level else index + 1
        numbers = re.fullmatch(r"\s*(\d+)-(\d+)\s*", value)
        if numbers:
            start, stop = map(int, numbers.groups())
            if stop < start:
                raise common.SkillError(f"Intervalo invertido em {item!r}.")
            params[name] = {
                "type": "iter_range", "level": level,
                "start": start, "stop": stop, "step": 1,
            }
        else:
            params[name] = {
                "type": "category_range", "level": level,
                "categories": [v.strip() for v in value.split(",") if v.strip()],
            }
    return params


def check_placeholders(url: str, params: dict) -> None:
    raw = set(re.findall(r"\{([^{}]*)\}", url))
    bad = sorted(name for name in raw if not re.fullmatch(r"\w+", name))
    if bad:
        raise common.SkillError(
            f"Nome de parâmetro inválido na url: {bad}. Use só letras, números e _."
        )
    if raw != set(params):
        raise common.SkillError(
            f"A url usa {sorted(raw)} e --param define {sorted(params)}. Eles precisam ser iguais."
        )


def new_feed(portal: dict, url: str, *, api: bool, names: list[str]) -> dict:
    domain = common.bare_domain(portal["url"] if api else url)
    return {
        **FEED_TEMPLATE,
        "url": url,
        "name": common.next_feed_name(domain, names),
        "portal_id": portal["_id"],
        "domain": domain,
    }


def new_newson(feed: dict, feed_id: str | None, base: str, params: dict) -> dict:
    from types import SimpleNamespace

    from palver_toolbox.toolbox.datasources.newson_config_utils import (
        build_default_newson_config,
    )

    fields = {**feed, "oid": feed_id or "", "domain": common.site_root(base)}
    newson = build_default_newson_config(portal=None, feed=SimpleNamespace(**fields))
    newson.pop("_id", None)
    if params:
        newson["article_listing"]["request"]["params_config"] = params
    return newson


async def build_draft(args) -> dict:
    from bson import ObjectId
    from palver_toolbox.database import feeds_collection, portals_collection

    def oid(value: str, label: str) -> ObjectId:
        if not ObjectId.is_valid(value):
            raise common.SkillError(f"{label} inválido: {value!r}.")
        return ObjectId(value)

    params = parse_params(args.param, same_level=args.same_level)
    warnings = [w for w in [common.node_warning()] if w]
    feed, previous = None, None
    portal_id = args.portal_id

    if args.feed_id:
        feed = await feeds_collection.objects.find_one({"_id": oid(args.feed_id, "feed_id")})
        if not feed:
            raise common.SkillError(f"Feed {args.feed_id} não existe.")
        feed = common.json_safe(feed)
        if feed.get("kind") != "universal":
            raise common.SkillError(
                f"O feed é do tipo {feed.get('kind')!r}. Esta skill só trata 'universal'."
            )
        portal_id = feed["portal_id"]
        if feed.get("status") != "READY":
            warnings.append(f"O feed está {feed.get('status')}.")
        stored = await common.stored_newsons(args.feed_id)
        if len(stored) > 1:
            warnings.append(f"O feed tem {len(stored)} newsons. O rascunho usa o primeiro.")
        previous = stored[0] if stored else None
    elif not (portal_id and args.url):
        raise common.SkillError("Passe --feed-id, ou --portal-id com --url.")

    portal = await portals_collection.objects.find_one({"_id": oid(str(portal_id), "portal_id")})
    if not portal:
        raise common.SkillError(f"Portal {portal_id} não existe.")
    portal = common.json_safe(portal)

    same_url: list[dict] = []
    if feed:
        mode = "debug" if previous else "add_newson"
        url = args.url or feed["url"]
        if previous:
            newson = {k: v for k, v in previous.items() if k != "_id"}
            if args.url:
                check_placeholders(url, params)
                newson["article_listing"]["request"].update(
                    url=url, params_config=params or None
                )
        else:
            check_placeholders(url, params)
            base = portal["url"] if args.api else url
            newson = new_newson({**feed, "url": url}, args.feed_id, base, params)
    else:
        mode = "create"
        check_placeholders(args.url, params)
        domain = common.bare_domain(portal["url"] if args.api else args.url)
        names = await common.feed_names(domain)
        feed = new_feed(portal, args.url, api=args.api, names=names)
        base = portal["url"] if args.api else args.url
        newson = new_newson(feed, None, base, params)
        variants = {args.url, args.url.rstrip("/"), args.url.rstrip("/") + "/"}
        cursor = feeds_collection.objects.find(
            {"url": {"$in": sorted(variants)}}, {"name": 1, "kind": 1, "status": 1}
        )
        same_url = [common.json_safe(doc) async for doc in cursor]
        if same_url:
            warnings.append("Já existe feed com esta url. Pergunte antes de criar outro.")

    return {
        "mode": mode,
        "feed_id": args.feed_id,
        "portal_id": str(portal_id),
        "portal": {k: portal.get(k) for k in ("_id", "name", "url", "domain")},
        "feed": feed,
        "newson": newson,
        "previous_newson": previous,
        "same_url_feeds": same_url,
        "warnings": warnings,
    }


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--feed-id")
    p.add_argument("--portal-id")
    p.add_argument("--url")
    p.add_argument("--api", action="store_true", help="a url é uma API; o domínio vem do portal")
    p.add_argument("--param", action="append", default=[], metavar="NOME=VALORES")
    p.add_argument("--same-level", action="store_true", help="casa os valores um a um")
    return p


async def main() -> int:
    args = parser().parse_args()
    common.setup()
    common.capture_logs()
    try:
        draft = await asyncio.wait_for(build_draft(args), timeout=40)
    except asyncio.TimeoutError:
        raise common.SkillError("O Mongo não respondeu. Conecte o Tailscale e tente de novo.")
    path = common.write_json(
        common.WORK_DIR / f"{draft['feed'].get('domain') or 'feed'}-{common.stamp()}" / "draft.json",
        draft,
    )
    common.show({"draft": str(path), **draft})
    return 0


if __name__ == "__main__":
    common.run(main)
