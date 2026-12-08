#!/usr/bin/env python3
"""
Gera automaticamente novos artigos SEO/AEO/GEO no blog_posts.json sempre que
surgirem produtos novos ou quedas reais >= 15% no catálogo.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CATALOG_PATH = DATA_DIR / "catalog.json"
BLOG_PATH = DATA_DIR / "blog_posts.json"


def brl(v: float) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def main():
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    posts = json.loads(BLOG_PATH.read_text(encoding="utf-8")) if BLOG_PATH.exists() else []
    existing_slugs = {p["slug"] for p in posts}
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    added = 0
    for prod in catalog.get("products", []):
        if not prod.get("is_lowest_30d") or (prod.get("drop_vs_avg_pct") or 0) < 15:
            continue
        slug = f"queda-de-preco-{prod['id']}"
        if slug in existing_slugs:
            continue
        posts.insert(0, {
            "slug": slug,
            "title": f"Alerta de Queda Real: {prod['title']} Atinge Menor Preço em 30 Dias",
            "category": prod["category"],
            "category_label": prod["category_label"],
            "pillar": "Ofertas e Quedas Reais",
            "published_at": today,
            "image": prod.get("image", "assets/img/logo-eletromiranda.png"),
            "aeo_answer": f"O modelo {prod['title']} ({prod.get('voltage') or 'voltagem conforme anúncio'}) caiu {prod['drop_vs_avg_pct']}% frente à média dos últimos 30 dias no Mercado Livre, saindo por {brl(prod['price'])} no anúncio conferido em {today}.",
            "featured_product_ids": [prod["id"]],
        })
        existing_slugs.add(slug)
        added += 1

    BLOG_PATH.write_text(json.dumps(posts, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Blog diario verificado: {added} novos posts adicionados (total: {len(posts)}).")


if __name__ == "__main__":
    main()
