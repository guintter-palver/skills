"""Testa o newson do rascunho com o código real do crawler, só em memória.

  dry_run.py draft.json                      listagem + 3 notícias
  dry_run.py draft.json --articles 0         só a listagem
  dry_run.py draft.json --runs 2             o teste inteiro, duas vezes
  dry_run.py draft.json --html p.html --article-url https://...   só a extração

Não usa os jobs do crawler: eles gravam no Mongo, no Elastic e no Nucleus.
"""

from __future__ import annotations

import argparse
import asyncio
import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import common

BROWSERS = {"patchright", "camoufox", "js_fetch", "zendriver"}
CONTROL_YEAR = 1998
PARALLEL_LISTINGS = 3


def record_requests() -> list[dict]:
    """Anota qual estratégia respondeu cada pedido do crawler."""
    from palver_toolbox.utils.requesters.universal_requester import UniversalRequester

    from news_crawler.config import config

    original = UniversalRequester.do_universal_request
    calls: list[dict] = []

    async def recorded(self, method, url, *args, **kwargs):
        unflare = bool(config.unflarer_url) and url == config.unflarer_url
        call = {
            "url": (kwargs.get("json") or {}).get("url") if unflare else url,
            "strategy": None,
            "status": None,
            "proxy": False,
        }
        calls.append(call)
        response = await original(self, method, url, *args, **kwargs)
        call["strategy"] = "unflare" if unflare else response.strategy_used
        call["status"] = response.status_code
        call["proxy"] = bool(response.proxy_used)
        return response

    UniversalRequester.do_universal_request = recorded
    return calls


def render(template: str | None, params: dict) -> str | None:
    for name, value in params.items():
        template = (template or "").replace(f"{{{name}}}", str(value))
    return template


async def combinations(config) -> list[dict]:
    from news_crawler.newson.params_utils import get_iterlist_from_newson

    return await get_iterlist_from_newson(config) or [{}]


def build_context(draft: dict, newson: dict):
    from palver_toolbox.model.datasources.news import FeedModel, PortalModel

    from news_crawler.entities.newson_config import NewsonConfig
    from news_crawler.models.newson_context import NewsonContext

    portal = {k: v for k, v in (draft.get("portal") or {}).items() if v is not None}
    try:
        return NewsonContext(
            portal=PortalModel.construct(oid=portal.get("_id"), **portal),
            feed=FeedModel(**draft["feed"]),
            newson_config=NewsonConfig(**newson),
        )
    except ValueError as error:
        raise common.SkillError(f"O rascunho não passa na validação do crawler:\n{error}")


async def list_one(draft: dict, params: dict, gate: asyncio.Semaphore):
    """Uma combinação de página/categoria, com a url já preenchida."""
    from copy import deepcopy

    from palver_toolbox.logger import logger

    from news_crawler.newson.listing_fetcher import ArticleListFetcher

    newson = deepcopy(draft["newson"])
    request = newson["article_listing"]["request"]
    request["url"] = render(request["url"], params)
    request["payload"] = render(request.get("payload"), params) or ""
    request["params_config"] = None
    ctx = build_context(draft, newson)
    async with gate:
        with logger.contextualize(scope=request["url"]):
            return request["url"], await ArticleListFetcher(ctx).get_raw_articles()


def usable(url: str) -> bool:
    return bool(re.match(r"https?://[^/\s\"\\]+\.?[^\s\"\\]*$", url))


def is_crawl_time(value: datetime | None) -> bool:
    if value is None:
        return False
    return abs(datetime.utcnow() - value.replace(tzinfo=None)) < timedelta(minutes=10)


def listing_report(params: dict, url: str, articles: list, logs: list, calls: list) -> dict:
    urls = [a.url for a in articles]
    call = next((c for c in reversed(calls) if c["url"] == url), {})
    return {
        "params": params,
        "url": url,
        "strategy": call.get("strategy"),
        "status": call.get("status"),
        "proxy": call.get("proxy"),
        "count": len(urls),
        "unique": len(set(urls)),
        "repeated": [u for u, n in Counter(urls).items() if n > 1],
        "escaped": [u for u in urls if '\\"' in u],
        "invalid": [u for u in urls if not usable(u)],
        "articles": [
            {
                "url": a.url,
                "listing_date": None if is_crawl_time(a.pub_date) else a.pub_date,
            }
            for a in articles
        ],
        "errors": [line["message"] for line in logs if line["scope"] == url],
    }


def pick(articles: list, amount: int) -> list:
    """A primeira, a do meio e a última; com mais, espalha por igual."""
    unique = list({a.url: a for a in articles}.values())
    if amount <= 0 or not unique:
        return []
    if amount >= len(unique):
        return unique
    if amount == 1:
        return unique[:1]
    step = (len(unique) - 1) / (amount - 1)
    return [unique[round(i * step)] for i in range(amount)]


def article_report(ctx, row: dict, listing_date: datetime | None) -> dict:
    from news_crawler.transformers.newson.article_transformer import (
        NewsonArticleTransformer,
    )
    from news_crawler.transformers.utils.article import parse_html_str

    transformer = NewsonArticleTransformer(ctx.newson_config)
    data = transformer.transform_one(row)
    # A mesma conta sem a data da listagem diz se a página tem data própria.
    page_date = transformer._get_datetime(
        {**row, "pub_date": None},
        parse_html_str(row["html"]),
        ctx.newson_config.article_fetching.extraction,
    )
    date = data["datetime"]
    if date.startswith(str(CONTROL_YEAR)):
        source = "nenhuma (1998 = o crawler não leu a data)"
    elif not page_date.startswith(str(CONTROL_YEAR)):
        source = "página"
    elif is_crawl_time(listing_date):
        source = "hora da coleta"
    else:
        source = "listagem"
    text = data.get("text") or ""
    return {
        "url": row["url"],
        "title": data.get("title"),
        "date": date,
        "date_source": source,
        "author": data.get("authors"),
        "subtitle": data.get("subtitle"),
        "image": data.get("image"),
        "words": len(text.split()),
        "text": text,
    }


async def fetch_and_extract(ctx, articles: list, logs: list, calls: list) -> list[dict]:
    from palver_toolbox.logger import logger
    from palver_toolbox.utils.url_utils import force_https, resolve_url

    from news_crawler.models.article_info import ArticleInfo
    from news_crawler.newson.article_fetcher import ArticleFetcher

    async def one(article) -> dict:
        # O job faz isto antes de buscar. Alguns sites quebram sem a barra final.
        url = article.url
        if ctx.newson_config.article_listing.request.force_https:
            url = force_https(url, keep_ww=False)
        url = resolve_url(url, rstrip=True)
        with logger.contextualize(scope=url):
            rows = await ArticleFetcher(ctx).fetch_articles(
                [ArticleInfo(url=url, pub_date=article.pub_date)]
            )
            if rows:
                report = await asyncio.to_thread(
                    article_report, ctx, rows[0], article.pub_date
                )
            else:
                report = {"url": url, "failed": True}
        call = next((c for c in reversed(calls) if c["url"] == url), {})
        report["strategy"] = call.get("strategy")
        report["status"] = call.get("status")
        report["errors"] = [
            line["message"]
            for line in logs
            if line["scope"] == url and line["level"] == "ERROR"
        ]
        return report

    return list(await asyncio.gather(*[one(a) for a in articles]))


def find_problems(draft: dict, listings: list[dict], articles: list[dict]) -> list[str]:
    """Só o que a máquina consegue ver. Comparar com a página real é do Claude."""
    problems = []
    listing_request = draft["newson"]["article_listing"]["request"]
    fetch_request = draft["newson"]["article_fetching"]["request"]

    for item in listings:
        where = item["url"]
        if not item["count"]:
            problems.append(f"listagem vazia: {where}")
        if item["escaped"]:
            problems.append(f"urls com \\\" (falta o translate): {where}")
        elif item["invalid"]:
            problems.append(f"urls inválidas ou relativas: {where}")
        if item["strategy"] in BROWSERS and not listing_request.get("use_browser"):
            problems.append(f"a listagem só respondeu com browser: {where}")
    seen: dict = {}
    for item in listings:
        key = frozenset(a["url"] for a in item["articles"])
        if key and key in seen:
            problems.append(f"mesmas notícias em {seen[key]} e {item['url']}")
        seen.setdefault(key, item["url"])

    for item in articles:
        where = item["url"]
        if item.get("failed"):
            problems.append(f"a notícia não foi baixada: {where}")
            continue
        if not item["title"]:
            problems.append(f"sem título: {where}")
        if not item["words"]:
            problems.append(f"sem texto: {where}")
        if item["date_source"] not in ("página", "listagem"):
            problems.append(f"data de origem ruim ({item['date_source']}): {where}")
        if item["strategy"] in BROWSERS and not fetch_request.get("use_browser"):
            problems.append(f"a notícia só respondeu com browser: {where}")
    return problems


async def one_run(draft: dict, amount: int, logs: list, calls: list) -> dict:
    ctx = build_context(draft, draft["newson"])
    gate = asyncio.Semaphore(PARALLEL_LISTINGS)
    params_list = await combinations(ctx.newson_config)
    found = await asyncio.gather(*[list_one(draft, p, gate) for p in params_list])
    listings = [
        listing_report(params, url, items, logs, calls)
        for params, (url, items) in zip(params_list, found)
    ]
    every = [a for _, items in found for a in items]
    articles = await fetch_and_extract(ctx, pick(every, amount), logs, calls)
    if amount and not articles:
        articles = []
    problems = find_problems(draft, listings, articles)
    return {"ok": not problems, "problems": problems, "listings": listings, "articles": articles}


def read_html(path: str) -> str:
    try:
        raw = Path(path).read_bytes()
    except OSError as error:
        raise common.SkillError(f"Não consegui ler o HTML: {error}")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def local_file_run(draft: dict, html_path: str, article_url: str) -> dict:
    ctx = build_context(draft, draft["newson"])
    row = {
        "url": article_url, "html": read_html(html_path), "feed": ctx.feed,
        "feed_config": None, "pub_date": None, "portal": ctx.portal,
        "metadata_list": None, "tree": None, "readable": None, "old_readable": None,
    }
    article = {**article_report(ctx, row, None), "strategy": "arquivo local", "errors": []}
    problems = find_problems(draft, [], [article])
    return {"ok": not problems, "problems": problems, "listings": [], "articles": [article]}


def shorten(result: dict) -> dict:
    """O terminal mostra o começo e o fim do texto. O arquivo guarda tudo."""
    listings = [
        {**i, "articles": i["articles"][:15], "repeated": len(i["repeated"])}
        for i in result["listings"]
    ]
    articles = []
    for item in result["articles"]:
        text = item.get("text") or ""
        if len(text) > 1000:
            text = f"{text[:700]}\n[... {len(text) - 1000} caracteres ...]\n{text[-300:]}"
        articles.append({**item, "text": text} if "text" in item else item)
    return {**result, "listings": listings, "articles": articles}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("draft")
    p.add_argument("--articles", type=int, default=3)
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--html")
    p.add_argument("--article-url")
    return p


async def main() -> int:
    args = parser().parse_args()
    if bool(args.html) != bool(args.article_url):
        raise common.SkillError("--html e --article-url andam juntos.")
    common.setup()
    logs = common.capture_logs()
    draft = common.read_draft(args.draft)

    if args.html:
        runs = [local_file_run(draft, args.html, args.article_url)]
    else:
        from palver_toolbox.utils.requesters.universal_requester import (
            PatchrightStrategy,
            UniversalRequester,
        )

        calls = record_requests()
        runs = []
        try:
            for _ in range(max(1, args.runs)):
                logs.clear()
                calls.clear()
                runs.append(await one_run(draft, args.articles, logs, calls))
        finally:
            await UniversalRequester([PatchrightStrategy()]).close()

    warning = common.node_warning()
    report = {
        "ok": all(r["ok"] for r in runs),
        "note": "ok cobre só o que a máquina vê. Compare com a página real.",
        "warnings": [warning] if warning else [],
        "runs": runs,
    }
    path = common.write_json(
        Path(args.draft).resolve().parent / f"report-{common.stamp()}.json", report
    )
    common.show({"report": str(path), **report, "runs": [shorten(r) for r in runs]})
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    common.run(main)
