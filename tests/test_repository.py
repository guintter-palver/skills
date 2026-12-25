"""O repositório é público. Estes testes não precisam do news-crawler."""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SKILL = REPO / "skills" / "newson"


def skill_files():
    return sorted(
        p.relative_to(SKILL).as_posix()
        for p in SKILL.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    )


@pytest.mark.parametrize("language", ["bash", "powershell"])
def test_the_install_command_lists_every_file(language):
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    block = re.search(rf"```{language}\n(.*?)```", readme, re.S).group(1)
    assert sorted(set(re.findall(r"(?:SKILL|reference/\w[\w-]*|scripts/\w+)\.(?:md|py)", block))) == skill_files()


def test_nothing_private():
    ignored = {".git", "__pycache__", ".pytest_cache"}
    for path in REPO.rglob("*"):
        if not path.is_file() or ignored & set(path.parts):
            continue
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\b[0-9a-f]{24}\b", text), f"id real em {path}"
        for url in re.findall(r"(?:mongodb(?:\+srv)?|amqps?)://\S+", text):
            assert "127.0.0.1" in url, f"endereço em {path}"


def test_frontmatter():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: newson\ndescription: ")
