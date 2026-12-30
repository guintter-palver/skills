"""Os testes usam o código real do crawler, um servidor HTTP local e um Mongo local.

  cd skills
  NEWS_CRAWLER_PATH=../news-crawler "$(poetry -C ../news-crawler env info --executable)" -m pytest

Nenhum teste toca em produção: o endereço do Mongo é trocado por um local
antes de qualquer conexão, e os dados ficam em um banco temporário.
"""

import asyncio
import json
import os
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pytest

REPO = Path(__file__).resolve().parents[1]
SKILL = REPO / "skills" / "newson"
LOCAL_MONGO = "mongodb://127.0.0.1:27017"
CRAWLER = os.getenv("NEWS_CRAWLER_PATH")

collect_ignore = []
if CRAWLER:
    CRAWLER = Path(CRAWLER).resolve()
    os.chdir(CRAWLER)
    sys.path[:0] = [str(SKILL / "scripts"), str(CRAWLER)]

    import common

    # Carrega o .env, que aponta para produção. Precisa vir antes da troca abaixo.
    common.setup(read_only=False)

    import palver_toolbox.config as toolbox_config
    import palver_toolbox.database as toolbox_database
    from news_crawler.config import config as crawler_config

    # Os dois configs leram o .env ao importar. A partir daqui vale o local.
    os.environ["MONGO_URL"] = LOCAL_MONGO
    for name in ("APP_PROXY_URL", "REQUESTER_SECONDARY_PROXY_URL"):
        os.environ.pop(name, None)
    toolbox_database._get_mongo_url = lambda: LOCAL_MONGO
    for value in (toolbox_config.config.mongo_url, crawler_config.mongo_url):
        if urlparse(value).hostname != "127.0.0.1":
            pytest.exit("O Mongo dos testes não é local.", returncode=3)
else:
    collect_ignore = ["test_dry_run.py", "test_env.py", "test_load.py", "test_save.py"]


class Site:
    """Um site inventado. Cada caminho devolve o que o teste mandar."""

    def __init__(self):
        self.pages = {}
        self.hits = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self):
                size = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(size).decode()
                site.hits.append((self.command, self.path, body))
                page = site.pages.get(self.path)
                status, kind, content = page or (404, "text/html", "nada aqui")
                content = content.encode()
                self.send_response(status)
                self.send_header("Content-Type", f"{kind}; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            do_GET = do_POST = answer

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def html(self, path, content):
        self.pages[path] = (200, "text/html", content)

    def json(self, path, content):
        self.pages[path] = (200, "application/json", json.dumps(content))


@pytest.fixture
def site():
    site = Site()
    yield site
    site.server.shutdown()


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    if CRAWLER:
        monkeypatch.setattr(common, "WORK_DIR", tmp_path / "work")
        monkeypatch.setattr(common, "BACKUP_DIR", tmp_path / "backups")
        # main() ligaria a trava de leitura no processo inteiro dos testes.
        monkeypatch.setattr(common, "setup", lambda **kw: None)


@pytest.fixture
def run_script(monkeypatch, capsys):
    """Roda o main de um script e devolve (código, JSON impresso)."""

    def run(module, *argv):
        monkeypatch.setattr(sys, "argv", [module.__name__, *map(str, argv)])
        capsys.readouterr()
        code = asyncio.run(module.main())
        out = capsys.readouterr().out
        return code, json.loads(out[out.index("{"):])

    return run


class Database:
    """Coleções reais em um banco temporário do Mongo local."""

    def __init__(self, client, name):
        self.sync = client[name]
        self.name = name

    def point(self):
        from motor.motor_asyncio import AsyncIOMotorClient
        from news_crawler.collections.newson_config import (
            newson_configs_collection as crawler_newsons,
        )
        from palver_toolbox.database import (
            feeds_collection,
            newson_configs_collection,
            portals_collection,
        )

        motor = AsyncIOMotorClient(LOCAL_MONGO)[self.name]
        for collection, name in (
            (feeds_collection, "feeds"),
            (portals_collection, "portals"),
            (newson_configs_collection, "newson_config"),
            (crawler_newsons, "newson_config"),
        ):
            collection._collection = motor[name]
            collection._pymongo_collection = self.sync[name]


@pytest.fixture
def db(monkeypatch):
    from pymongo import MongoClient
    from pymongo.errors import PyMongoError

    client = MongoClient(LOCAL_MONGO, serverSelectionTimeoutMS=2000)
    try:
        client.admin.command("ping")
    except PyMongoError:
        pytest.skip("sem Mongo local em 127.0.0.1:27017")
    name = f"newson_skill_test_{uuid.uuid4().hex[:8]}"
    assert name != "palver_news"
    database = Database(client, name)

    # Cada asyncio.run tem um loop novo, e o motor se prende ao primeiro.
    original = asyncio.run

    def fresh(coroutine, **kwargs):
        database.point()
        return original(coroutine, **kwargs)

    monkeypatch.setattr(asyncio, "run", fresh)
    database.point()
    yield database.sync
    client.drop_database(name)


@pytest.fixture
def draft_of():
    """Um rascunho pronto para um site inventado."""

    def make(url, cell, *, params=None, **fetching):
        import load

        portal = {"_id": "a" * 24, "name": "Exemplo", "url": url}
        feed = load.new_feed(portal, url, api=False, names=[])
        newson = load.new_newson(feed, None, url, params or {})
        newson["article_listing"]["extraction"]["listing_cells"] = [cell]
        newson["article_fetching"]["extraction"].update(fetching)
        return {
            "mode": "create", "feed_id": None, "portal_id": portal["_id"],
            "portal": portal, "feed": feed, "newson": newson, "previous_newson": None,
        }

    return make


@pytest.fixture
def write_draft(tmp_path):
    def write(draft):
        return common.write_json(tmp_path / "draft.json", draft)

    return write
