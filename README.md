# skills

Skills para o [Claude Code](https://claude.com/claude-code).

## newson

Cria, testa, corrige e salva o newson de um feed do news-crawler. O newson é o JSON que
diz como listar e baixar as notícias de um site.

Você passa um `feed_id`, ou um `portal_id` e uma url. A skill acha a forma mais barata de
listar, testa com o código real do crawler e mostra o resultado. Ela só grava depois do seu OK.

### Requisitos

- o repositório news-crawler, com `poetry install` feito e `.env` funcionando
- o Poetry no PATH
- acesso ao Mongo (Tailscale conectado)
- Google Chrome
- Node no PATH (recomendado: sem ele, o texto pode sair diferente de produção)

### Instalar ou atualizar

Rode na raiz do news-crawler. **O comando sobrescreve a versão instalada.** Se você mudou
algo nela, faça uma cópia antes.

Bash (Linux, macOS, Git Bash):

```bash
REPO="https://raw.githubusercontent.com/guintter-palver/skills/main/skills/newson"
for f in SKILL.md \
  reference/content.md reference/listing.md reference/newson-format.md \
  scripts/common.py scripts/dry_run.py scripts/inspect_page.py scripts/load.py scripts/save.py
do
  mkdir -p ".claude/skills/newson/$(dirname "$f")"
  curl -fsSL -o ".claude/skills/newson/$f" "$REPO/$f" && echo "ok $f" || echo "FALHOU $f"
done
```

PowerShell:

```powershell
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$repo = "https://raw.githubusercontent.com/guintter-palver/skills/main/skills/newson"
$files = "SKILL.md",
  "reference/content.md", "reference/listing.md", "reference/newson-format.md",
  "scripts/common.py", "scripts/dry_run.py", "scripts/inspect_page.py", "scripts/load.py", "scripts/save.py"
foreach ($f in $files) {
  $target = ".claude/skills/newson/$f"
  New-Item -ItemType Directory -Force (Split-Path $target) | Out-Null
  Invoke-WebRequest -UseBasicParsing "$repo/$f" -OutFile $target
  "ok $f"
}
```

Devem aparecer nove linhas `ok`. Para o git do news-crawler ignorar a skill:

```bash
echo ".claude/skills/newson/" >> .git/info/exclude
```

Abra uma sessão nova do Claude Code nessa pasta e digite `/newson`.

### Usar

```
/newson feed_id <id>, a listagem parou
/newson portal_id <id>, https://exemplo.com.br/{CATEGORY}/{PAGE}, categorias politica e economia, páginas 1-6
/newson portal_id <id>, https://exemplo.com.br, só a homepage, seletor a[href*="/noticia/"]
```

### Problemas comuns

| Sintoma | Causa |
|---|---|
| `404` ao instalar | use a url `raw.githubusercontent.com`, não a da página do GitHub |
| `curl` dá erro estranho no PowerShell | lá `curl` é outro comando; use o bloco de PowerShell |
| `/newson` não aparece | a sessão foi aberta antes de instalar, ou em outra pasta |
| "o Mongo não respondeu" | Tailscale desconectado |
| "falta MONGO_URL" | não há `.env` na raiz do news-crawler, ou ele não define `MONGO_URL` |
| "Rode este script a partir da raiz" | a sessão não está na raiz do news-crawler |

### Remover

```bash
rm -r .claude/skills/newson
```

## Como esta skill foi feita

Uma skill é uma pasta com um `SKILL.md`. O resto é opcional.

- **Cabeçalho do `SKILL.md`** (`name` e `description`): é a única parte que o Claude vê o
  tempo todo. É pela `description` que ele decide usar a skill. Por isso ela diz o que a
  skill faz **e quando usar**, com as palavras que as pessoas digitam.
- **Corpo do `SKILL.md`**: só é lido quando a skill é acionada. Tem o fluxo, a ordem das
  escolhas e as regras que não podem falhar. Ficar curto ajuda: o que está ali ocupa
  espaço na conversa inteira.
- **`reference/`**: detalhes que só importam em um passo. O corpo diz quando ler cada
  arquivo, e o Claude lê só o necessário.
- **`scripts/`**: o que precisa sair igual toda vez, como testar, numerar e gravar. O
  Claude decide; o script executa. As regras de segurança também moram aqui: os scripts
  de leitura não conseguem gravar, e `save.py` só grava com o código da prévia aprovada.
- **`tests/`**: provam que os scripts funcionam. Não são instalados.

Para criar a sua: escreva o que você explicaria a um colega novo, use a skill em um caso
real, veja onde o Claude errou e corrija o texto. Transforme em script o que ele refaz toda vez.

## Desenvolver

```bash
NEWS_CRAWLER_PATH=../news-crawler "$(poetry -C ../news-crawler env info --executable)" -m pytest
```

Os testes usam um servidor local e um Mongo em `127.0.0.1:27017`, com um banco temporário.
Sem esse Mongo, os testes de gravação são pulados. Nenhum toca em produção.

Este repositório é público: não inclua senhas, endereços internos nem ids reais.
