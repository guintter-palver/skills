"""Partes comuns aos scripts da skill newson.

Os scripts rodam da raiz do news-crawler, com o Python do .venv dele. Nenhuma
credencial mora aqui: quem lê o .env é o próprio news-crawler.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

WORK_DIR = Path(tempfile.gettempdir()) / "newson-skill"
BACKUP_DIR = Path.home() / "newson-skill" / "backups"

CRAWLER_FILE = Path("news_crawler", "entities", "newson_config.py")

WRITE_METHODS = (
    "insert_one",
    "insert_many",
    "update_one",
    "update_many",
    "replace_one",
    "delete_one",
    "delete_many",
    "bulk_write",
    "find_one_and_update",
    "find_one_and_replace",
    "find_one_and_delete",
    "drop",
)


class SkillError(Exception):
    """Erro esperado: a mensagem basta, sem traceback."""


def _refuse_write(*_args, **_kwargs):
    raise SkillError("Este script só lê. A gravação passa por save.py --confirm.")


def load_env(root: Path) -> Path | None:
    """Carrega o .env do news-crawler e devolve o caminho dele.

    O palver_toolbox procura o .env a partir da pasta onde está instalado. Com o
    ambiente do Poetry fora do projeto, ele nunca chega ao arquivo. Uma worktree
    não tem .env: nesse caso vale o do projeto onde a skill está instalada.
    """
    from dotenv import load_dotenv

    for folder in (root, *Path(__file__).resolve().parents):
        path = folder / ".env"
        if (folder / CRAWLER_FILE).is_file() and path.is_file():
            load_dotenv(path, override=True)
            return path
    return None


def setup(*, read_only: bool = True) -> None:
    """Prepara o processo para importar o news-crawler.

    Chame antes de qualquer import de news_crawler ou palver_toolbox: as travas
    só valem para o que o motor ainda não importou.
    """
    root = Path.cwd()
    if not (root / CRAWLER_FILE).is_file():
        raise SkillError("Rode este script a partir da raiz do news-crawler.")
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

    load_env(root)

    from pymongo.collection import Collection

    # Alguns módulos do crawler criam índices ao serem importados.
    Collection.create_index = lambda self, keys, **kw: "ignorado-pela-skill"
    if read_only:
        for name in WRITE_METHODS:
            setattr(Collection, name, _refuse_write)


def capture_logs(level: str = "WARNING") -> list[dict]:
    """Troca o log do crawler por uma lista. Ele engole erros e só os loga."""
    from palver_toolbox.logger import logger

    # Os mesmos erros já chegam pelo log do crawler.
    logging.getLogger("backoff").setLevel(logging.CRITICAL)
    lines: list[dict] = []

    def sink(message):
        record = message.record
        if "params_config is empty" in record["message"]:
            return
        lines.append(
            {
                "level": record["level"].name,
                "message": record["message"][:500],
                "scope": record["extra"].get("scope"),
            }
        )

    logger.remove()
    logger.add(sink, level=level, format="{message}")
    return lines


def bare_domain(url: str) -> str:
    """https://www.exemplo.com.br/x -> exemplo.com.br"""
    host = urlparse(url if "://" in url else f"https://{url}").hostname or ""
    if not host:
        raise SkillError(f"Não achei o domínio em {url!r}.")
    return host.removeprefix("www.")


def site_root(url: str) -> str:
    """https://www.exemplo.com.br/x -> https://www.exemplo.com.br"""
    parsed = urlparse(url if "://" in url else f"https://{url}")
    return f"{parsed.scheme}://{parsed.netloc}"


def next_feed_name(domain: str, names: list[str]) -> str:
    """O maior número já usado no domínio, mais um. Nome sem número não conta."""
    pattern = re.compile(rf"^{re.escape(domain)} (\d+) - Newson$")
    used = [int(m.group(1)) for name in names if (m := pattern.match(name or ""))]
    return f"{domain} {max(used, default=0) + 1} - Newson"


async def feed_names(domain: str) -> list[str]:
    from palver_toolbox.database import feeds_collection

    cursor = feeds_collection.objects.find(
        {"name": {"$regex": rf"^{re.escape(domain)} \d+ - Newson$"}}, {"name": 1}
    )
    return [doc["name"] async for doc in cursor]


async def stored_newsons(feed_id: str) -> list[dict]:
    """Os documentos crus. O modelo esconderia um newson inválido."""
    from bson import ObjectId
    from palver_toolbox.database import newson_configs_collection

    ids: list[Any] = [str(feed_id)]
    if ObjectId.is_valid(str(feed_id)):
        ids.append(ObjectId(str(feed_id)))
    cursor = newson_configs_collection.objects.find({"root.feed_id": {"$in": ids}})
    return [json_safe(doc) async for doc in cursor]


def json_safe(value: Any) -> Any:
    from palver_toolbox.toolbox.datasources.newson_config_utils import json_safe_doc

    return json_safe_doc(value)


def read_draft(path: str | Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SkillError(f"Rascunho não encontrado: {path}")
    except OSError as error:
        raise SkillError(f"Não consegui ler o rascunho: {error}")
    except json.JSONDecodeError as error:
        raise SkillError(f"O rascunho não é um JSON válido: {error}")


def write_json(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return path


def stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def show(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def node_warning() -> str | None:
    if shutil.which(os.getenv("NODE_RUNTIME") or "node"):
        return None
    return (
        "Node não está no PATH. O texto das notícias pode sair diferente de "
        "produção, que usa Node."
    )


def run(main) -> None:
    """Roda um main assíncrono e mostra os erros esperados em uma linha."""
    import asyncio

    from pymongo.errors import PyMongoError, ServerSelectionTimeoutError

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    try:
        code = asyncio.run(main())
    except SkillError as error:
        print(f"ERRO: {error}", file=sys.stderr)
        sys.exit(2)
    except ServerSelectionTimeoutError:
        print("ERRO: o Mongo não respondeu. Conecte o Tailscale e tente de novo.", file=sys.stderr)
        sys.exit(3)
    except PyMongoError as error:
        print(f"ERRO: Mongo recusou a operação: {type(error).__name__}", file=sys.stderr)
        sys.exit(3)
    except RuntimeError as error:
        if "MONGO_URL is not configured" not in str(error):
            raise
        print("ERRO: falta MONGO_URL. Confira o .env na raiz do news-crawler.", file=sys.stderr)
        sys.exit(2)
    sys.exit(code or 0)
