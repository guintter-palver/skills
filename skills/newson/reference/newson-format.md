# Formato

## Rascunho (`draft.json`)

| Campo | Conteúdo |
|---|---|
| `mode` | `create` (feed e newson novos), `add_newson` (feed sem newson), `debug` (os dois existem) |
| `feed` | o feed. Só é gravado em `create` |
| `newson` | **o que você edita** |
| `previous_newson` | o newson do banco quando o rascunho nasceu. Não edite |

O rascunho fica na pasta temporária do sistema, em `newson-skill/`. Os relatórios do
`dry_run.py` ficam ao lado dele.

## Newson

- `root`: ids do portal e do feed (texto), `domain` com `https://`, `feed_kind`, `feed_name`
- `article_listing.request`: `url`, `params_config`, `method`, `headers`, `cookies`,
  `payload`, `timeout` (até 120), `retries` (1 a 5), `need_proxy`, `use_browser`, `unflare`,
  `force_https`
- `article_listing.extraction`: `listing_cells`, `article_base_url`
- `article_fetching.request`: os mesmos campos, menos `url` e `params_config`, mais `content_getter`
- `article_fetching.extraction`: os seletores de [content.md](content.md)

`article_base_url` só é preciso quando as urls relativas não partem de `root.domain`.

O modelo completo está em `news_crawler/entities/newson_config.py`. Na dúvida, ele vale mais
que este arquivo.

## Feed novo

`load.py` preenche tudo. As datas do modelo são fixas de propósito: não mude.

- **Nome:** `exemplo.com.br 1 - Newson`. O número é o maior já usado no domínio, mais um.
  Nomes antigos sem número não contam. `save.py` refaz a conta na hora de gravar.
- **`url`:** a que a pessoa passou. Se a listagem acabar usando uma API, a url da API fica
  só no newson.
- **`domain`:** sem `https://` e sem `www.`. Para uma url de API, vem do portal.

## Desfazer um debug

`save.py` guarda o newson anterior em `newson-skill/backups/`, na pasta do usuário. Para
voltar atrás: `load.py --feed-id <id>`, copie o conteúdo do backup (sem `_id`) para
`newson` no rascunho novo, e siga o caminho normal de prévia, OK e gravação.
