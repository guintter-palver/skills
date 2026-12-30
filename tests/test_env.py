import os

import pytest

import common


def project(folder, env=None):
    file = folder / common.CRAWLER_FILE
    file.parent.mkdir(parents=True)
    file.write_text("")
    if env:
        (folder / ".env").write_text(env, encoding="utf-8")
    return folder


@pytest.fixture
def install(monkeypatch):
    """Finge que a skill está instalada em um projeto."""
    monkeypatch.setenv("NEWSON_SKILL_TEST", "de fora")

    def at(folder):
        script = folder / ".claude" / "skills" / "newson" / "scripts" / "common.py"
        monkeypatch.setattr(common, "__file__", str(script))

    return at


def test_the_env_of_the_project_is_loaded(tmp_path, install):
    root = project(tmp_path / "crawler", "NEWSON_SKILL_TEST=do projeto")
    install(root)
    assert common.load_env(root) == root / ".env"
    assert os.environ["NEWSON_SKILL_TEST"] == "do projeto"


def test_a_worktree_uses_the_env_where_the_skill_is_installed(tmp_path, install):
    root = project(tmp_path / "crawler", "NEWSON_SKILL_TEST=do projeto")
    install(root)
    assert common.load_env(project(tmp_path / "worktree")) == root / ".env"
    assert os.environ["NEWSON_SKILL_TEST"] == "do projeto"


def test_an_env_outside_the_crawler_is_ignored(tmp_path, install):
    (tmp_path / ".env").write_text("NEWSON_SKILL_TEST=errado", encoding="utf-8")
    root = project(tmp_path / "crawler")
    install(root)
    assert common.load_env(root) is None
    assert os.environ["NEWSON_SKILL_TEST"] == "de fora"


def test_a_missing_mongo_url_is_a_plain_error(capsys):
    async def main():
        raise RuntimeError("MONGO_URL is not configured. Set MONGO_URL before...")

    with pytest.raises(SystemExit) as stop:
        common.run(main)
    assert stop.value.code == 2
    assert "falta MONGO_URL" in capsys.readouterr().err
