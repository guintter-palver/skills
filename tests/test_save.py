import json

import pytest
from bson import ObjectId

import common
import load
import save

CELL = {
    "type": "html", "label": "Notícias", "article_selector": "a.noticia",
    "article_url_selector": ".",
}


@pytest.fixture
def draft(draft_of):
    return draft_of("https://exemplo.com.br/noticias", dict(CELL))


def confirm(run_script, path):
    _, preview = run_script(save, path)
    return run_script(save, path, "--confirm", preview["confirm"])


def test_the_preview_writes_nothing(db, draft, write_draft, run_script):
    code, preview = run_script(save, write_draft(draft))
    assert code == 0
    assert preview["wrote"] is False
    assert db.feeds.count_documents({}) == 0
    assert db.newson_config.count_documents({}) == 0


def test_create_links_feed_and_newson(db, draft, write_draft, run_script):
    db.feeds.insert_one({"name": "exemplo.com.br 1 - Newson"})
    _, result = confirm(run_script, write_draft(draft))
    feed = db.feeds.find_one({"_id": ObjectId(result["feed_id"])})
    newson = db.newson_config.find_one()
    assert result["wrote"] is True
    assert feed["name"] == newson["root"]["feed_name"] == "exemplo.com.br 2 - Newson"
    assert feed["portal_id"] == ObjectId(draft["portal_id"])
    assert feed["status"] == "READY"
    assert feed["last_sync"].year == 2026
    assert newson["root"]["feed_id"] == str(feed["_id"])
    assert newson["root"]["portal_id"] == draft["portal_id"]


def test_an_ok_covers_only_what_was_shown(db, draft, write_draft, run_script):
    _, preview = run_script(save, write_draft(draft))
    draft["newson"]["article_listing"]["request"]["use_browser"] = True
    with pytest.raises(common.SkillError, match="outro OK"):
        run_script(save, write_draft(draft), "--confirm", preview["confirm"])
    assert db.feeds.count_documents({}) == 0


def test_a_cell_without_selector_is_refused(db, draft, write_draft, run_script):
    draft["newson"]["article_listing"]["extraction"]["listing_cells"][0]["article_selector"] = ""
    with pytest.raises(common.SkillError, match="seletor"):
        run_script(save, write_draft(draft))


@pytest.fixture
def existing(db, draft, write_draft, run_script):
    """Um feed com newson, e o rascunho de debug dele."""
    db.portals.insert_one(
        {"_id": ObjectId(draft["portal_id"]), "name": "Exemplo", "url": "https://exemplo.com.br"}
    )
    _, result = confirm(run_script, write_draft(draft))
    _, debug = run_script(load, "--feed-id", result["feed_id"])
    assert debug["mode"] == "debug"
    debug["newson"]["article_listing"]["request"]["use_browser"] = True
    return debug


def test_debug_backs_up_and_keeps_the_id(db, existing, write_draft, run_script):
    before = db.newson_config.find_one()
    feed_before = db.feeds.find_one()
    _, result = confirm(run_script, write_draft(existing))
    after = db.newson_config.find_one()
    backup = json.loads(open(result["backup"], encoding="utf-8").read())
    assert db.newson_config.count_documents({}) == 1
    assert after["_id"] == before["_id"]
    assert after["article_listing"]["request"]["use_browser"] is True
    assert backup["article_listing"]["request"]["use_browser"] is False
    assert db.feeds.find_one() == feed_before


def test_debug_stops_when_someone_changed_the_newson(db, existing, write_draft, run_script):
    path = write_draft(existing)
    _, preview = run_script(save, path)
    db.newson_config.update_one({}, {"$set": {"root.feed_description": "outra pessoa"}})
    with pytest.raises(common.SkillError, match="mudou"):
        run_script(save, path, "--confirm", preview["confirm"])
    assert db.newson_config.find_one()["article_listing"]["request"]["use_browser"] is False


def test_a_failed_newson_reports_the_new_feed(db, draft, write_draft, run_script, monkeypatch):
    import palver_toolbox.toolbox.datasources.newson_config_utils as utils

    async def broken(*args, **kwargs):
        raise RuntimeError("caiu")

    path = write_draft(draft)
    _, preview = run_script(save, path)
    monkeypatch.setattr(utils, "save_newson_for_feed", broken)
    with pytest.raises(common.SkillError, match="load.py --feed-id"):
        run_script(save, path, "--confirm", preview["confirm"])
    assert db.feeds.count_documents({}) == 1


def test_debug_accepts_a_feed_without_domain(draft, write_draft, run_script, monkeypatch):
    async def unchanged(draft):
        return []

    monkeypatch.setattr(save, "check_current", unchanged)
    draft.update(mode="debug", feed_id="b" * 24)
    draft["feed"]["domain"] = None
    code, preview = run_script(save, write_draft(draft))
    assert code == 0
    assert preview["wrote"] is False
    assert preview["feed"] == "não muda"
