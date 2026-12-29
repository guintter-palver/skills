# Conteúdo

## Qual opção usar

| Sintoma | O que fazer |
|---|---|
| texto com lixo, título com o nome do site, data errada | seletores (abaixo) |
| HTML baixado sem o texto, que só aparece no browser | API da notícia ou `use_browser` |
| 403, captcha, "verificando se você é humano" | `use_browser`; se não bastar, `unflare` |
| 404 só no crawler | veja "Barra final" |
| o texto vem de uma API ou de um JSON na página | content getter |

`use_browser` e `unflare` ficam em `article_fetching.request`. São independentes dos da listagem.

## Seletores de extração

Ficam em `article_fetching.extraction` e aceitam CSS ou XPath:

- `title_path`, `subtitle_path`, `authors_path`, `datetime_path`, `text_path`, `images_path`
- `use_og_title`, `use_og_subtitle`: usam as metatags
- `drop_tags`: tags a remover, separadas por vírgula, como `"aside, figure"`
- `drop_xpaths`: um XPath por linha, para remover blocos como "leia também"
  **Sem vírgula:** o crawler também divide este campo por vírgula. Um XPath como
  `//aside[contains(@class,"anuncio")]` quebra a extração. Use CSS, como `aside.anuncio`,
  ou `//aside[@class="anuncio"]`

Sem `text_path`, o crawler acha o texto sozinho. Só configure o que sair errado.

O teste local avisa quando não há Node. Sem ele, o texto automático pode sair diferente
de produção. Instale o Node ou use `text_path`, que não depende dele.

## Datas

Ordem do crawler: `datetime_path`, depois metatags e JSON-LD da página, depois a data da
listagem. O `dry_run.py` diz a origem em `date_source`:

| `date_source` | Significa |
|---|---|
| `página` | veio da notícia; confira se é a data de **publicação** |
| `listagem` | a página não tem data; vale a da listagem |
| `hora da coleta` | ninguém tinha data; o crawler usou o momento atual |
| `nenhuma (1998...)` | achou algo que não soube ler |

- Data errada ou 1998: ache a data visível na página, configure `datetime_path` e teste de novo.
- As datas saem em UTC (`Z`). Uma diferença de 3 horas do horário de Brasília pode ser só isso.
- Algumas páginas têm só a data de modificação nas metatags. Prefira a de publicação.
- Sem data em lugar nenhum: avise e deixe a pessoa decidir.

## Barra final

O crawler troca `https` por `http` e tira a `/` do fim da url antes de baixar a notícia. O
`dry_run.py` faz igual. Se o site só responde com a barra, veja o getter `trailing_slash`.

## Content getter que já existe

Leia `CONTENT_GETTER_MAP` em `news_crawler/content_getter/__init__.py` e o código dos
candidatos. Servem os genéricos, para sites com a mesma tecnologia, e os do mesmo site.
Configure com `"content_getter": "<chave do mapa>"`.

Um getter que não está no mapa derruba todas as notícias com
`Content getter 'x' not found`. Procure em outras branches: pode faltar só o merge
(`git log --all --oneline -- "news_crawler/content_getter/*"`).

## Content getter novo

Só depois de esgotar as opções acima e **perguntar**.

1. `git fetch`, depois crie `feat/<site>-content-getter` a partir de `origin/nucleus`.
   Se houver mudanças abertas na pasta, use uma worktree. Não faça stash delas.
2. Escreva `news_crawler/content_getter/<site>.py` com uma classe que herda de
   `BaseContentGetter` e implementa `async get_content(url) -> str`. Siga um getter
   recente do repositório.
3. Quando o conteúdo vem de API, devolva `self._mock_html(...)`. Passe sempre a data real em
   `published_time`: **sem ela, o método usa a hora atual**.
4. Use `AbortException` para erros que não adianta repetir, como notícia removida.
5. Registre a chave em `CONTENT_GETTER_MAP`.
6. Rode o `dry_run.py` de dentro da pasta dessa branch. Uma worktree não tem `.venv` nem a
   skill: chame o Python e o script pelo caminho completo da pasta original. O `.env`
   da pasta original é encontrado sozinho; não o copie.
7. Commit, push e PR só quando a pessoa pedir, sem coautoria.
