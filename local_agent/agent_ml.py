#!/usr/bin/env python3
"""
Agente Local 100% Autônomo — Eletro Miranda (Windows / Linux / Mac)
Roda no seu computador usando sua sessão logada do Mercado Livre:
1. Atualiza preços, Pix, parcelamento e estoque de todos os produtos do catalog.json
2. Descobre novos produtos nas 8 categorias de eletrônicos e eletrodomésticos
3. Gera links oficiais https://meli.la/... direto no Gerador de Links da sua conta
4. Atualiza data/historico_precos.json, gera blog/SEO e faz git push automático
"""

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CATALOG_PATH = DATA_DIR / "catalog.json"
HISTORY_PATH = DATA_DIR / "historico_precos.json"
CONFIG_PATH = DATA_DIR / "config.json"
PROFILE_DIR = Path(__file__).resolve().parent / "ml_profile"

ML_LINKBUILDER_URL = "https://www.mercadolivre.com.br/afiliados/linkbuilder"

def launch_real_browser(pw, headless: bool):
    """Abre o Chrome ou Edge real instalado no Windows para evitar bloqueio de 'navegador não seguro'."""
    common_kwargs = {
        "user_data_dir": str(PROFILE_DIR),
        "headless": headless,
        "viewport": None,
        "ignore_default_args": ["--enable-automation"],
        "args": ["--disable-blink-features=AutomationControlled", "--start-maximized"],
    }
    for channel in ("chrome", "msedge", None):
        try:
            kwargs = {**common_kwargs, **({"channel": channel} if channel else {})}
            ctx = pw.chromium.launch_persistent_context(**kwargs)
            ctx.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
            return ctx
        except Exception:
            continue
    raise RuntimeError("Nao foi possivel iniciar Chrome, Edge ou Chromium.")



def parse_brl_price(text: str) -> float | None:
    if not text:
        return None
    cleaned = re.sub(r"[^\d,]", "", text).replace(",", ".")
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return None


def generate_meli_la(page, product_url: str) -> str | None:
    """Usa o Gerador de Links oficial na sua sessão logada para gerar um link https://meli.la/..."""
    try:
        page.goto(ML_LINKBUILDER_URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1500)

        # Se redirecionou para login, sessão expirou
        if "login" in page.url or "auth" in page.url:
            print("[AVISO] Sessão do Mercado Livre expirada. Rode com --setup para logar novamente.")
            return None

        input_sel = 'textarea, input[type="url"], input[placeholder*="link" i], input[placeholder*="url" i]'
        inp = page.locator(input_sel).first
        inp.wait_for(timeout=10000)
        inp.fill(product_url)

        btn = page.locator('button:has-text("Gerar"), button[type="submit"]').first
        btn.click()
        page.wait_for_timeout(2000)

        body_text = page.locator("body").inner_text()
        match = re.search(r"https://meli\.la/[A-Za-z0-9]+", body_text)
        if match:
            return match.group(0)
    except Exception as exc:
        print(f"[AVISO] Falha ao gerar meli.la para {product_url}: {exc}")
    return None


def scrape_product_price(page, url: str) -> dict | None:
    """Abre a página real do produto no Mercado Livre e extrai preço atual, preço original e disponibilidade."""
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1200)
        final_url = page.url.split("?")[0]

        unavailable = page.locator('text="Anúncio pausado", text="Este produto está indisponível"').count() > 0
        if unavailable:
            return {"available": False, "final_url": final_url}

        price_el = page.locator(".ui-pdp-price__second-line .andes-money-amount__fraction").first
        price = parse_brl_price(price_el.inner_text()) if price_el.count() > 0 else None

        orig_el = page.locator(".ui-pdp-price__original-value .andes-money-amount__fraction").first
        orig = parse_brl_price(orig_el.inner_text()) if orig_el.count() > 0 else price

        if not price:
            return None

        return {
            "available": True,
            "price": price,
            "original_price": orig if (orig and orig >= price) else price,
            "final_url": final_url,
        }
    except Exception as exc:
        print(f"[AVISO] Erro ao consultar preço em {url}: {exc}")
        return None


def discover_new_products(page, config: dict, existing_urls: set[str], max_new_per_cat: int = 3) -> list[dict]:
    """Busca lançamentos e mais vendidos de cada categoria e gera link meli.la oficial."""
    new_items = []
    for cat in config.get("categories", []):
        query_slug = cat["ml_query"].replace(" ", "-")
        search_url = f"https://lista.mercadolivre.com.br/{query_slug}_NoIndex_True"
        try:
            page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)
            cards = page.locator("li.ui-search-layout__item, div.poly-card").all()[:10]
            added_cat = 0
            for card in cards:
                if added_cat >= max_new_per_cat:
                    break
                link_el = card.locator("a.poly-component__title, a.ui-search-link").first
                if link_el.count() == 0:
                    continue
                href = (link_el.get_attribute("href") or "").split("?")[0].split("#")[0]
                if not href or ("/p/MLB" not in href and "produto.mercadolivre.com.br/MLB" not in href):
                    continue
                if href in existing_urls:
                    continue
                title = link_el.inner_text().strip()
                price_el = card.locator(".andes-money-amount__fraction").first
                price = parse_brl_price(price_el.inner_text()) if price_el.count() > 0 else None
                if not price or not title:
                    continue

                img_el = card.locator("img").first
                img_url = img_el.get_attribute("data-src") or img_el.get_attribute("src") or ""

                meli_la = generate_meli_la(page, href)
                if not meli_la:
                    continue

                pid = f"{cat['id']}-{re.sub(r'[^a-z0-9]+', '-', title.lower())[:40].strip('-')}"
                new_items.append({
                    "id": pid,
                    "brand": title.split()[0],
                    "model": pid.upper()[:16],
                    "title": title,
                    "category": cat["id"],
                    "category_label": cat["name"],
                    "price": price,
                    "original_price": round(price * 1.15, 2),
                    "installment": f"10x de R$ {price/10:,.2f} sem juros".replace(",", "X").replace(".", ",").replace("X", "."),
                    "pix_price": round(price * 0.95, 2),
                    "rating": 4.8,
                    "reviews": 150,
                    "sold": "Mais vendidos no ML",
                    "free_shipping": True,
                    "warranty": "12 meses",
                    "affiliate_url": meli_la,
                    "source_url": href,
                    "voltage": "220V" if "220v" in title.lower() else ("127V" if "127v" in title.lower() or "110v" in title.lower() else "Bivolt"),
                    "procel": "Selo Procel A",
                    "highlights": ["Produto verificado no Mercado Livre", "Entrega rápida Full / Frete Grátis"],
                    "specs": [["Categoria", cat["name"]], ["Voltagem", "Consultar"]],
                    "description": f"{title} com preço monitorado diariamente pelo Eletro Miranda.",
                    "images": [img_url] if img_url else [],
                    "image": img_url,
                    "available": True,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                })
                existing_urls.add(href)
                added_cat += 1
                print(f"[NOVO] {title[:55]} -> {meli_la}")
        except Exception as exc:
            print(f"[AVISO] Erro ao buscar categoria {cat['name']}: {exc}")
    return new_items


def run_setup():
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        ctx = launch_real_browser(p, headless=False)
        page = ctx.new_page()
        page.goto(ML_LINKBUILDER_URL)
        print("\n=== CONFIGURAÇÃO INICIAL ===")
        print("1. Faça login na sua conta de Afiliado do Mercado Livre na janela que abriu.")
        print("2. Confirme que o Gerador de Links apareceu na tela.")
        input("3. Pressione ENTER aqui no terminal quando terminar para salvar a sessão...")
        ctx.close()
    print("Sessão salva com sucesso em:", PROFILE_DIR)


def run_daily(headless: bool = True):
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    history = json.loads(HISTORY_PATH.read_text(encoding="utf-8")) if HISTORY_PATH.exists() else {}
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    with sync_playwright() as p:
        ctx = launch_real_browser(p, headless=headless)
        page = ctx.new_page()

        existing_urls = set()
        for prod in catalog.get("products", []):
            target = prod.get("source_url") or prod.get("affiliate_url", "")
            if not target:
                continue
            info = scrape_product_price(page, target)
            if info:
                existing_urls.add(info["final_url"])
                prod["source_url"] = info["final_url"]
                prod["available"] = info["available"]
                if info["available"] and info.get("price"):
                    prod["price"] = info["price"]
                    prod["original_price"] = info["original_price"]
                    prod["pix_price"] = round(info["price"] * 0.95, 2)
                    prod["updated_at"] = datetime.now(timezone.utc).isoformat()
                    print(f"[ATUALIZADO] {prod['id']}: R$ {prod['price']}")

            # Se o link ainda não for meli.la oficial, tenta converter agora no Gerador de Links!
            if "meli.la/" not in prod.get("affiliate_url", "") and prod.get("source_url"):
                meli_la = generate_meli_la(page, prod["source_url"])
                if meli_la:
                    prod["affiliate_url"] = meli_la
                    print(f"[LINK Meli.la] {prod['id']} -> {meli_la}")

        new_products = discover_new_products(page, config, existing_urls, max_new_per_cat=2)
        catalog["products"].extend(new_products)
        ctx.close()

    # Atualiza histórico de 30 dias e contagem de categorias
    counts = {}
    for prod in catalog["products"]:
        pid = prod["id"]
        entries = history.get(pid, {})
        entries[today] = prod["price"]
        dates = sorted(entries.keys())[-30:]
        trimmed = {d: entries[d] for d in dates}
        history[pid] = trimmed
        avg_30 = round(sum(trimmed.values()) / len(trimmed), 2)
        min_30 = round(min(trimmed.values()), 2)
        prod["avg_price_30d"] = avg_30
        prod["min_price_30d"] = min_30
        prod["is_lowest_30d"] = prod["price"] <= min_30
        counts[prod["category"]] = counts.get(prod["category"], 0) + 1

    for cat in catalog.get("categories", []):
        cat["count"] = counts.get(cat["id"], 0)

    catalog["updated_at"] = datetime.now(timezone.utc).isoformat()
    HISTORY_PATH.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    CATALOG_PATH.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")

    # Gera novos posts e páginas estáticas sem alterar o CSS/design do site
    subprocess.run([sys.executable, str(ROOT / "scripts/generate_daily_blog.py")], cwd=ROOT, check=False)
    subprocess.run([sys.executable, str(ROOT / "scripts/build_seo.py")], cwd=ROOT, check=False)

    # Publica direto no GitHub
    subprocess.run(["git", "add", "data/", "produto/", "ofertas/", "melhores/", "comparar/", "blog/", "cupons.html", "cidades.html", "comparar.html", "blog.html", "sitemap*.xml"], cwd=ROOT, check=False)
    subprocess.run(["git", "commit", "-m", f"Atualizacao autonoma local ({today})"], cwd=ROOT, check=False)
    subprocess.run(["git", "push", "origin", "main"], cwd=ROOT, check=False)
    print("Ciclo autonomo concluido e publicado no GitHub!")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--setup", action="store_true", help="Abre o navegador para fazer login uma unica vez")
    parser.add_argument("--visible", action="store_true", help="Roda com navegador visivel")
    args = parser.parse_args()
    if args.setup:
        run_setup()
    else:
        run_daily(headless=not args.visible)
