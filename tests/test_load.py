import subprocess
import sys

import pytest
from bson import ObjectId

import common
import load
from conftest import SKILL


@pytest.mark.parametrize(
    "names, expected",
    [
        ([], 1),
        (["exemplo.com.br - Newson"], 1),
        (["exemplo.com.br 1 - Newson", "exemplo.com.br 3 - Newson"], 4),
        (["outro.com.br 7 - Newson", "exemplo.com.br 2 - Newson"], 3),
    ],
)
def test_the_name_takes_the_next_number(names, expected):
    assert common.next_feed_name("exemplo.com.br", names) == f"exemplo.com.br {expected} - Newson"


def test_params():
    assert load.parse_params(["PAGE=1-6", "CAT=a, b"]) == {
        "PAGE": {"type": "iter_range", "level": 1, "start": 1, "stop": 6, "step": 1},
        "CAT": {"type": "category_range", "level": 2, "categories": ["a", "b"]},
    }


@pytest.mark.parametrize("url", ["https://x.br/{pag/category}", "https://x.br/{PAGE}", "https://x.br/"])
def test_url_and_params_must_agree(url):
    params = {} if "PAGE" in url else {"OUTRO": {}}
    with pytest.raises(common.SkillError):
        load.check_placeholders(url, params)


@pytest.fixture
def portal(db):
    return db.portals.insert_one(
        {"name": "Exemplo", "url": "https://www.exemplo.com.br", "source": "news"}
    ).inserted_id


def test_a_new_feed(db, portal, run_script):
    db.feeds.insert_one({"name": "exemplo.com.br 1 - Newson", "url": "x", "kind": "universal"})
    code, draft = run_script(
        load, "--portal-id", portal, "--url", "https://www.exemplo.com.br/noticias/{PAGE}",
        "--param", "PAGE=1-3",
    )
    assert code == 0
    assert draft["mode"] == "create"
    assert draft["feed"]["name"] == "exemplo.com.br 2 - Newson"
    assert draft["feed"]["domain"] == "exemplo.com.br"
    assert draft["feed"]["last_sync"] == "2026-04-18 13:08:17.045643"
    root = draft["newson"]["root"]
    assert root["domain"] == "https://www.exemplo.com.br"
    assert root["feed_kind"] == "universal"
    assert draft["newson"]["article_listing"]["request"]["params_config"]["PAGE"]["stop"] == 3


def test_an_api_url_takes_the_domain_of_the_portal(portal, run_script):
    _, draft = run_script(
        load, "--portal-id", portal, "--url", "https://api.servico.net/v1/news", "--api"
    )
    assert draft["feed"]["domain"] == "exemplo.com.br"
    assert draft["newson"]["root"]["domain"] == "https://www.exemplo.com.br"


def test_the_same_url_is_a_warning(db, portal, run_script):
    db.feeds.insert_one({"name": "antigo", "url": "https://exemplo.com.br/n/", "kind": "universal"})
    _, draft = run_script(load, "--portal-id", portal, "--url", "https://exemplo.com.br/n")
    assert [f["name"] for f in draft["same_url_feeds"]] == ["antigo"]


def test_a_feed_without_newson_and_without_domain(db, portal, run_script):
    feed = db.feeds.insert_one(
        {"name": "f", "url": "https://exemplo.com.br/n", "kind": "universal", "portal_id": portal}
    ).inserted_id
    _, draft = run_script(load, "--feed-id", feed)
    assert draft["mode"] == "add_newson"
    assert draft["newson"]["root"]["feed_id"] == str(feed)


def test_another_kind_is_refused(db, portal, run_script):
    feed = db.feeds.insert_one(
        {"name": "f", "url": "https://exemplo.com.br/n", "kind": "rss", "portal_id": portal}
    ).inserted_id
    with pytest.raises(common.SkillError, match="universal"):
        run_script(load, "--feed-id", feed)


def test_a_missing_feed(db, run_script):
    with pytest.raises(common.SkillError, match="não existe"):
        run_script(load, "--feed-id", ObjectId())


def test_the_read_scripts_cannot_write():
    """Em outro processo, com a trava real. A conexão é local e nunca abre."""
    code = """
import sys, asyncio; sys.path.insert(0, sys.argv[1])
import common; common.setup()
from pymongo import MongoClient
from motor.motor_asyncio import AsyncIOMotorClient
for call in ("insert_one", "replace_one", "update_one", "delete_one"):
    c = MongoClient("mongodb://127.0.0.1:1", connect=False).x.y
    try: getattr(c, call)({}, {}) if "one" in call and call[0] in "ru" else getattr(c, call)({})
    except common.SkillError: print("sync ok")
    async def go():
        m = AsyncIOMotorClient("mongodb://127.0.0.1:1", connect=False).x.y
        try: await (getattr(m, call)({}, {}) if call[0] in "ru" else getattr(m, call)({}))
        except common.SkillError: print("async ok")
    asyncio.run(go())
"""
    out = subprocess.run(
        [sys.executable, "-c", code, str(SKILL / "scripts")],
        capture_output=True, text=True, timeout=60,
    )
    assert out.stdout.split("\n").count("sync ok") == 4, out.stderr
    assert out.stdout.split("\n").count("async ok") == 4, out.stderr
