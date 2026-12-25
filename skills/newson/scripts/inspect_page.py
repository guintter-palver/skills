"""Abre uma página no browser e guarda o que ela mostra e o que ela pede.

  inspect_page.py https://exemplo.com.br/noticias
  inspect_page.py https://exemplo.com.br/noticias --scroll

Serve de referência para o Claude: a página real e as APIs que ela chama.
"""

from __future__ import annotations

import argparse
import json

import common

MAX_SAMPLE = 1500


def sample(body: str) -> str:
    return body[:MAX_SAMPLE] + ("..." if len(body) > MAX_SAMPLE else "")


async def inspect(url: str, *, wait: int, scroll: bool, headless: bool) -> dict:
    from patchright.async_api import async_playwright

    folder = common.WORK_DIR / f"{common.bare_domain(url)}-page-{common.stamp()}"
    folder.mkdir(parents=True, exist_ok=True)
    responses = []

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=headless)
        try:
            page = await browser.new_page(viewport={"width": 1366, "height": 900})
            page.on("response", lambda response: responses.append(response))
            answer = await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            await page.wait_for_timeout(wait * 1000)
            if scroll:
                await page.mouse.wheel(0, 20_000)
                await page.wait_for_timeout(3000)

            apis = []
            for response in responses:
                if "json" not in (response.headers.get("content-type") or "").lower():
                    continue
                try:
                    body = await response.text()
                    json.loads(body)
                except Exception:
                    continue
                request = response.request
                number = len(apis) + 1
                (folder / f"api-{number}.json").write_text(body, encoding="utf-8")
                apis.append(
                    {
                        "file": f"api-{number}.json",
                        "url": response.url,
                        "method": request.method,
                        "status": response.status,
                        "payload": request.post_data,
                        "bytes": len(body),
                        "sample": sample(body),
                    }
                )

            (folder / "page.html").write_text(await page.content(), encoding="utf-8")
            await page.screenshot(path=str(folder / "page.png"))
            result = {
                "folder": str(folder),
                "status": answer.status if answer else None,
                "final_url": page.url,
                "title": await page.title(),
                "apis": apis,
            }
        finally:
            await browser.close()

    common.write_json(folder / "requests.json", result)
    return result


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("url")
    p.add_argument("--wait", type=int, default=5, help="segundos após abrir")
    p.add_argument("--scroll", action="store_true", help="rola até o fim")
    p.add_argument("--headless", action="store_true", help="sem janela")
    return p


async def main() -> int:
    args = parser().parse_args()
    common.setup()
    common.show(
        await inspect(args.url, wait=args.wait, scroll=args.scroll, headless=args.headless)
    )
    return 0


if __name__ == "__main__":
    common.run(main)
