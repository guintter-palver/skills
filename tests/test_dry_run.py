"""A listagem e a extração reais, contra um site local."""

import json
import sys

import pytest

import common
import dry_run
import load

HTML_CELL = {
    "type": "html",
    "label": "Notícias",
    "article_selector": 'a[href*="/noticia/"]',
    "article_url_selector": ".",
    "article_url_relative": True,
}
PARAGRAPH = "A prefeitura anunciou hoje a reforma da praça central da cidade. " * 6


def listing(*slugs):
    links = "".join(f'<li><a href="/noticia/{s}">{s}</a></li>' for s in slugs)
    return f'<html><body><a href="/contato">Contato</a><ul>{links}</ul></body></html>'


def article(title, head="", date='<meta property="article:published_time" content="2026-10-02T10:00:00Z">'):
    return (
        f"<html><head><title>{title}</title>"
        f'<meta property="og:title" content="{title}">{date}{head}</head>'
        f"<body><article><h1>{title}</h1><p>{PARAGRAPH}</p><p>{PARAGRAPH}</p></article></body></html>"
    )


def add_articles(site, *slugs, **kwargs):
    for slug in slugs:
        site.html(f"/noticia/{slug}", article(f"Título {slug}", **kwargs))


def test_each_page_and_category_is_listed_alone(site, draft_of, write_draft, run_script):
    slugs = []
    for category in ("politica", "economia"):
        for page in (1, 2):
            slug = f"{category}-{page}"
            slugs.append(slug)
            site.html(f"/{category}/{page}", listing(slug))
    add_articles(site, *slugs)
    params = load.parse_params(["CATEGORY=politica,economia", "PAGE=1-2"])
    draft = draft_of(site.url + "/{CATEGORY}/{PAGE}", HTML_CELL, params=params)

    code, report = run_script(dry_run, write_draft(draft))

    assert code == 0, report["runs"][0]["problems"]
    listings = report["runs"][0]["listings"]
    assert [i["url"].removeprefix(site.url) for i in listings] == [
        "/politica/1", "/politica/2", "/economia/1", "/economia/2",
    ]
    assert [i["count"] for i in listings] == [1, 1, 1, 1]
    assert {i["strategy"] for i in listings} == {"curl_cffi"}
    articles = report["runs"][0]["articles"]
    assert len(articles) == 3
    assert articles[0]["title"] == "Título politica-1"
    assert articles[0]["date"] == "2026-10-02T10:00:00Z"
    assert articles[0]["date_source"] == "página"
    assert "reforma da praça central" in articles[0]["text"]


def test_a_page_that_repeats_another_is_a_problem(site, draft_of, write_draft, run_script):
    site.html("/1", listing("a", "b"))
    site.html("/2", listing("a", "b"))
    draft = draft_of(site.url + "/{PAGE}", HTML_CELL, params=load.parse_params(["PAGE=1-2"]))
    code, report = run_script(dry_run, write_draft(draft), "--articles", 0)
    assert code == 1
    assert any("mesmas notícias" in p for p in report["runs"][0]["problems"])


def test_json_listing(site, draft_of, write_draft, run_script):
    site.json("/api", {"itens": [{"link": "/noticia/a", "data": "2026-10-01T08:00:00Z"}]})
    cell = {
        "type": "json", "label": "API", "article_path": "itens[*]",
        "article_url_path": "link", "article_url_relative": True,
        "article_date_path": "data",
    }
    draft = draft_of(site.url + "/api", cell)
    draft["newson"]["root"]["domain"] = site.url
    code, report = run_script(dry_run, write_draft(draft), "--articles", 0)
    assert code == 0
    found = report["runs"][0]["listings"][0]["articles"]
    assert found[0]["url"] == f"{site.url}/noticia/a"
    assert found[0]["listing_date"].startswith("2026-10-01 08:00")


@pytest.mark.parametrize(
    "selector, clean", [(".//@href", False), ("translate(.//@href, '\\\"', '')", True)]
)
def test_unflare_listing_needs_translate(
    site, draft_of, write_draft, run_script, monkeypatch, selector, clean
):
    # O serviço devolve um JSON com o HTML dentro; a listagem lê o JSON cru.
    page = '<div class="n"><a href="https://exemplo.com.br/noticia/a">a</a></div>'
    site.json("/unflare", {"status": 200, "html": page})
    monkeypatch.setenv("UNFLARER_URL", site.url + "/unflare")
    monkeypatch.setenv("UNFLARER_USERNAME", "u")
    monkeypatch.setenv("UNFLARER_PASSWORD", "p")
    monkeypatch.setenv("APP_PROXY_URL", "http://u:p@127.0.0.1:9")
    cell = {
        **HTML_CELL, "article_selector": "//a", "article_url_selector": selector,
        "article_url_relative": False,
    }
    draft = draft_of("https://exemplo.com.br/", cell)
    draft["newson"]["article_listing"]["request"]["unflare"] = True

    code, report = run_script(dry_run, write_draft(draft), "--articles", 0)

    item = report["runs"][0]["listings"][0]
    assert item["strategy"] == "unflare"
    if clean:
        assert code == 0
        assert item["articles"][0]["url"] == "https://exemplo.com.br/noticia/a"
    else:
        assert code == 1
        assert "translate" in report["runs"][0]["problems"][0]


def test_an_empty_listing_says_why(site, draft_of, write_draft, run_script):
    draft = draft_of(site.url + "/sumiu", HTML_CELL)
    code, report = run_script(dry_run, write_draft(draft))
    item = report["runs"][0]["listings"][0]
    assert code == 1
    assert item["count"] == 0
    assert item["status"] == 404
    assert "404" in " ".join(item["errors"])


def test_an_unreadable_date_is_a_problem_and_datetime_path_fixes_it(
    site, draft_of, write_draft, run_script
):
    site.html("/", listing("a"))
    # Sem data na listagem o crawler usaria a hora da coleta.
    cell = {**HTML_CELL, "missing_date_policy": "drop"}
    visible = '<meta name="quando" content="2026-10-05 09:30">'
    add_articles(site, "a", date=visible)

    code, report = run_script(dry_run, write_draft(draft_of(site.url + "/", cell)))
    found = report["runs"][0]["articles"][0]
    assert code == 1
    assert found["date"].startswith("1998")

    fixed = draft_of(site.url + "/", cell, datetime_path='//meta[@name="quando"]/@content')
    code, report = run_script(dry_run, write_draft(fixed))
    found = report["runs"][0]["articles"][0]
    assert code == 0, report["runs"][0]["problems"]
    assert found["date"].startswith("2026-10-05")


def test_crawl_time_is_not_a_good_date(site, draft_of, write_draft, run_script):
    site.html("/", listing("a"))
    add_articles(site, "a", date="")
    code, report = run_script(dry_run, write_draft(draft_of(site.url + "/", HTML_CELL)))
    assert code == 1
    assert report["runs"][0]["articles"][0]["date_source"] == "hora da coleta"


def test_a_local_file_needs_no_request(site, draft_of, write_draft, run_script, tmp_path):
    page = tmp_path / "baixada.html"
    page.write_text(article("Título baixado"), encoding="utf-8")
    code, report = run_script(
        dry_run, write_draft(draft_of(site.url + "/", HTML_CELL)),
        "--html", page, "--article-url", "https://exemplo.com.br/noticia/x",
    )
    assert code == 0, report["runs"][0]["problems"]
    assert report["runs"][0]["articles"][0]["title"] == "Título baixado"
    assert site.hits == []


def test_two_runs_and_the_full_report_on_disk(site, draft_of, write_draft, run_script):
    site.html("/", listing("a"))
    add_articles(site, "a")
    code, report = run_script(
        dry_run, write_draft(draft_of(site.url + "/", HTML_CELL)), "--runs", 2
    )
    assert code == 0
    assert len(report["runs"]) == 2
    saved = json.loads(open(report["report"], encoding="utf-8").read())
    assert len(saved["runs"][0]["articles"][0]["text"]) > 700


def test_an_invalid_newson_is_a_plain_error(site, draft_of, write_draft, run_script):
    draft = draft_of(site.url + "/", HTML_CELL)
    draft["newson"]["article_listing"]["request"]["timeout"] = 999
    with pytest.raises(common.SkillError, match="timeout"):
        run_script(dry_run, write_draft(draft))


def test_no_job_is_imported():
    assert not [m for m in sys.modules if m.startswith("news_crawler.jobs")]
