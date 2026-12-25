# Listagem

## Achar uma API

`inspect_page.py` guarda cada resposta JSON da página em `api-N.json`. Use `--scroll`
quando a página carrega mais notícias ao rolar. Procure também, sem browser:

- WordPress: `/wp-json/wp/v2/posts?per_page=20&_fields=link,date`
- o JSON embutido no HTML, como `__NEXT_DATA__` (indica qual API o site usa)

Uma API é **estável** quando responde sem cookie de sessão, sem token que expira e sem
código de build na url (como `/_next/data/a1B2c3/`). Teste isso com o `dry_run.py`, que faz o
pedido sem nada do browser. Se falhar, não use a API.

Confira se ela traz as notícias **mais novas** e na mesma ordem da página.

Cell para API (os caminhos usam JMESPath):

```json
{
  "type": "json",
  "label": "API",
  "article_path": "itens[*]",
  "article_url_path": "link",
  "article_url_relative": false,
  "article_date_path": "data"
}
```

Para uma lista na raiz, use `"article_path": "."`. Para montar a url a partir de um id:
`"article_url_path": "join('', ['https://exemplo.com.br/noticia/', to_string(id)])"`.
API com `POST` exige `payload`. O payload também aceita `{PAGE}`.

## Cell HTML

```json
{
  "type": "html",
  "label": "Notícias",
  "article_selector": "div.card-noticia",
  "article_url_selector": "a.titulo",
  "article_url_relative": true
}
```

- Os seletores aceitam CSS ou XPath. O da url parte de cada item encontrado.
- `article_url_relative: true` completa urls como `/noticia/x` com `root.domain`.
- **Só a homepage:** `"article_selector": "a[href*=\"/noticia/\"]"` com
  `"article_url_selector": "."` pega todos os links de notícia.
- Prefira classes com significado. Evite as geradas, como `css-1x2y3z`, e posições, como
  `div[3]`.

O crawler descarta sozinho urls repetidas. Repetição dentro de uma página, como imagem e
título com o mesmo link, não reprova. Se for fácil, use um seletor mais preciso.

## Data na listagem

É opcional. Sem ela, o crawler usa a hora da coleta, e a data da página da notícia vale
mais. Só configure quando a página da notícia não tiver data:

- texto: `article_date_selector` com `"article_date_source": "text"`
- atributo: `"article_date_source": "attribute"` e `"date_attribute_name": "datetime"`
- `article_date_regex` recorta a data do texto

## Páginas, categorias e datas

```json
"params_config": {
  "CATEGORY": {"type": "category_range", "level": 1, "categories": ["politica", "economia"]},
  "PAGE": {"type": "iter_range", "level": 2, "start": 1, "stop": 6, "step": 1}
}
```

- `stop` está incluído: 1 a 6 são seis páginas.
- Níveis diferentes geram todas as combinações. O mesmo nível casa os valores um a um, e
  as listas precisam ter o mesmo tamanho (`load.py --same-level`).
- `date_range` conta dias a partir de hoje: `start: -2, stop: 0` são três dias. O formato
  fica em `date_format`, como `"%Y/%m/%d"`.
- O nome do parâmetro só tem letras, números e `_`.
- Página vazia no fim do intervalo: diminua o `stop`.

## Browser

O crawler tenta clientes HTTP simples e, se todos falharem, cai sozinho para o browser. O
relatório diz quem respondeu em `strategy`. Se deu `patchright` sem `use_browser`, a
listagem precisa de browser: procure uma API ou ligue `use_browser`.

`use_browser` só faz `GET`.

## Unflare

Na listagem, a resposta do unflare chega como JSON, com as aspas do HTML escapadas. O
seletor da url precisa limpá-las:

```json
"article_url_selector": "translate(.//@href, '\\\"', '')"
```

Se o próprio item já for o link, use `translate(@href, '\\\"', '')`. Pelo mesmo motivo,
seletores de classe podem não casar. Prefira `contains(@class, "...")`.

O `dry_run.py` acusa urls com `\"`. Não mude o crawler por isso.
