#!/usr/bin/env python3
import html
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"


def fmt_brl(val: float) -> str:
    return f"R$ {val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def page_shell(title: str, desc: str, canonical: str, prefix: str, body: str, schema: dict | None = None) -> str:
    ld = f'<script type="application/ld+json">{json.dumps(schema, ensure_ascii=False)}</script>' if schema else ""
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(title)}</title>
  <meta name="description" content="{html.escape(desc)}">
  <link rel="canonical" href="{html.escape(canonical)}">
  <link rel="stylesheet" href="{prefix}css/styles.css">
  {ld}
</head>
<body>
  <header class="header">
    <div class="container header-inner">
      <a href="{prefix}index.html" class="logo">
        <img src="{prefix}assets/img/logo-eletromiranda.png" alt="EletroMiranda" style="height:36px;">
      </a>
      <nav class="nav-links">
        <a href="{prefix}index.html">Início</a>
        <a href="{prefix}catalogo.html">Catálogo</a>
        <a href="{prefix}cupons.html">Cupons</a>
        <a href="{prefix}cidades.html">Cidades</a>
        <a href="{prefix}sobre.html">Sobre</a>
      </nav>
    </div>
  </header>
  <main class="container" style="padding:40px 20px;">{body}</main>
  <footer class="footer" style="padding:28px 20px;text-align:center;border-top:1px solid #262b36;">
    <p>EletroMiranda — Parceiro Afiliado Mercado Livre. Ofertas verificadas diariamente.</p>
  </footer>
</body>
</html>"""


def build_coupons(coupons: list[dict], site_url: str) -> str:
    canonical = f"{site_url}/cupons.html"
    cards = []
    for c in coupons:
        if not c.get("active", True):
            continue
        cards.append(f"""
        <article class="product-card" style="padding:20px;">
          <span class="product-card-badge" style="position:static;display:inline-block;margin-bottom:8px;">{html.escape(c['discount_label'])}</span>
          <h2 style="font-size:1.1rem;margin-bottom:6px;">{html.escape(c['title'])}</h2>
          <p style="opacity:.8;font-size:.9rem;">Categoria: {html.escape(c['category'])} | Mínimo: {html.escape(c['min_spend'])}</p>
          <p style="opacity:.7;font-size:.85rem;margin-bottom:12px;">Válido até {html.escape(c['expires_at'])}</p>
          <code style="display:block;padding:10px;border:1px dashed #ff6b00;border-radius:8px;text-align:center;font-weight:700;margin-bottom:12px;">{html.escape(c['code'])}</code>
          <a class="btn btn-primary" href="{html.escape(c['target_url'])}" target="_blank" rel="nofollow sponsored">Usar Cupom no Mercado Livre</a>
        </article>""")
    body = f"""
    <h1>Cupons de Desconto Mercado Livre</h1>
    <p style="margin:8px 0 24px;opacity:.85;">Códigos promocionais atualizados para economizar em eletrônicos e eletrodomésticos.</p>
    <div class="products-grid">{''.join(cards)}</div>"""
    (ROOT / "cupons.html").write_text(
        page_shell("Cupons de Desconto | EletroMiranda", "Cupons atualizados para comprar eletrodomésticos e eletrônicos no Mercado Livre.", canonical, "", body),
        encoding="utf-8",
    )
    return canonical


def build_products(products: list[dict], site_url: str) -> list[str]:
    urls = []
    for p in products:
        slug = p["id"]
        out_dir = ROOT / "produto" / slug
        out_dir.mkdir(parents=True, exist_ok=True)
        canonical = f"{site_url}/produto/{slug}/"
        urls.append(canonical)
        img_src = p.get("image", "")
        if img_src and not img_src.startswith("http"):
            img_src = "../../" + img_src
        disc = 0
        if p.get("original_price", 0) > p["price"]:
            disc = round(((p["original_price"] - p["price"]) / p["original_price"]) * 100)
        body = f"""
        <p style="opacity:.75;font-size:.9rem;">{html.escape(p.get('category_label', 'Oferta'))} / {html.escape(p.get('brand', ''))}</p>
        <h1 style="margin:8px 0 20px;">{html.escape(p['title'])}</h1>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:24px;">
          <img src="{html.escape(img_src)}" alt="{html.escape(p['title'])}" style="width:100%;max-height:360px;object-fit:contain;background:#fff;border-radius:12px;padding:12px;">
          <div>
            {f'<span class="product-card-badge" style="position:static;display:inline-block;">-{disc}%</span>' if disc else ''}
            <p style="text-decoration:line-through;opacity:.6;margin-top:10px;">{fmt_brl(p.get('original_price', p['price']))}</p>
            <p style="font-size:2rem;font-weight:800;color:#ff6b00;">{fmt_brl(p['price'])}</p>
            <p style="opacity:.85;margin-bottom:16px;">{html.escape(p.get('installment', ''))}</p>
            <p style="margin-bottom:20px;">{html.escape(p.get('description', ''))}</p>
            <a class="btn btn-primary btn-lg" href="{html.escape(p['affiliate_url'])}" target="_blank" rel="nofollow sponsored">Comprar no Mercado Livre</a>
          </div>
        </div>"""
        schema = {
            "@context": "https://schema.org/",
            "@type": "Product",
            "name": p["title"],
            "brand": {"@type": "Brand", "name": p.get("brand", "Original")},
            "offers": {
                "@type": "Offer",
                "url": canonical,
                "priceCurrency": "BRL",
                "price": p["price"],
                "availability": "https://schema.org/InStock" if p.get("available", True) else "https://schema.org/OutOfStock",
            },
        }
        (out_dir / "index.html").write_text(
            page_shell(f"{p['title']} | EletroMiranda", f"Compre {p['title']} por {fmt_brl(p['price'])} no Mercado Livre.", canonical, "../../", body, schema),
            encoding="utf-8",
        )
    return urls


def build_cities(cities: list[dict], products: list[dict], site_url: str) -> list[str]:
    urls = []
    by_uf = {}
    cards_sample = []
    for p in products[:8]:
        img_src = p.get("image", "")
        if img_src and not img_src.startswith("http"):
            img_src = "../../" + img_src
        cards_sample.append(f"""
        <article class="product-card" style="padding:14px;">
          <img src="{html.escape(img_src)}" alt="{html.escape(p['title'])}" style="width:100%;height:170px;object-fit:contain;background:#fff;border-radius:8px;padding:6px;">
          <h3 style="font-size:.95rem;margin:10px 0 6px;">{html.escape(p['title'][:68])}</h3>
          <p style="font-weight:800;color:#ff6b00;font-size:1.2rem;">{fmt_brl(p['price'])}</p>
          <a class="btn btn-primary" style="margin-top:10px;width:100%;" href="../../produto/{html.escape(p['id'])}/">Ver Oferta</a>
        </article>""")
    grid_html = "".join(cards_sample)

    for c in cities:
        by_uf.setdefault(c["uf"], []).append(c)
        out_dir = ROOT / "ofertas" / c["slug"]
        out_dir.mkdir(parents=True, exist_ok=True)
        canonical = f"{site_url}/ofertas/{c['slug']}/"
        urls.append(canonical)
        body = f"""
        <h1>Eletrônicos e Eletrodomésticos em {html.escape(c['city'])} - {html.escape(c['uf'])}</h1>
        <p style="margin:8px 0 24px;opacity:.85;">
          Guia de compras para <strong>{html.escape(c['city'])} ({html.escape(c['uf'])})</strong>:
          voltagem padrão <strong>{html.escape(c['voltage'])}</strong>, clima <strong>{html.escape(c['climate'])}</strong>
          e prazo médio Full de <strong>{html.escape(c['full_delivery_days'])}</strong>.
        </p>
        <div class="products-grid">{grid_html}</div>"""
        (out_dir / "index.html").write_text(
            page_shell(
                f"Ofertas em {c['city']} ({c['uf']}) | EletroMiranda",
                f"Eletrônicos e eletrodomésticos com entrega em {c['city']} - {c['uf']} ({c['voltage']}).",
                canonical,
                "../../",
                body,
            ),
            encoding="utf-8",
        )

    # Diretório de cidades por UF (cidades.html)
    uf_blocks = []
    for uf in sorted(by_uf.keys()):
        links = " · ".join(
            f'<a href="ofertas/{html.escape(c["slug"])}/" style="color:#ff6b00;">{html.escape(c["city"])}</a>'
            for c in sorted(by_uf[uf], key=lambda x: x["city"])
        )
        uf_blocks.append(f'<section style="margin-bottom:24px;"><h2>{uf} ({len(by_uf[uf])} cidades)</h2><p style="line-height:1.9;font-size:.9rem;">{links}</p></section>')
    cidades_canonical = f"{site_url}/cidades.html"
    (ROOT / "cidades.html").write_text(
        page_shell("Cidades Atendidas | EletroMiranda", "Ofertas de eletrônicos e eletrodomésticos em todos os 5.570 municípios do Brasil.", cidades_canonical, "", f"<h1>Ofertas por Cidade ({len(cities)} municípios)</h1>{''.join(uf_blocks)}"),
        encoding="utf-8",
    )
    urls.append(cidades_canonical)
    return urls


def build_sitemaps(urls: list[str], site_url: str) -> None:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    chunk_size = 2500
    sitemap_files = []
    for idx in range(0, len(urls), chunk_size):
        chunk = urls[idx : idx + chunk_size]
        fname = f"sitemap-{(idx // chunk_size) + 1}.xml"
        items = "\n".join(f"  <url><loc>{html.escape(u)}</loc><lastmod>{today}</lastmod></url>" for u in chunk)
        (ROOT / fname).write_text(
            f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{items}\n</urlset>\n',
            encoding="utf-8",
        )
        sitemap_files.append(f"{site_url}/{fname}")

    idx_items = "\n".join(f"  <sitemap><loc>{html.escape(s)}</loc><lastmod>{today}</lastmod></sitemap>" for s in sitemap_files)
    (ROOT / "sitemap.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{idx_items}\n</sitemapindex>\n',
        encoding="utf-8",
    )


def main():
    config = json.loads((DATA_DIR / "config.json").read_text(encoding="utf-8"))
    catalog = json.loads((DATA_DIR / "catalog.json").read_text(encoding="utf-8"))
    coupons = json.loads((DATA_DIR / "cupons.json").read_text(encoding="utf-8"))
    cities = json.loads((DATA_DIR / "cities.json").read_text(encoding="utf-8"))

    site_url = config["site_url"].rstrip("/")
    urls = [f"{site_url}/", f"{site_url}/catalogo.html", f"{site_url}/sobre.html"]
    urls.append(build_coupons(coupons, site_url))
    urls.extend(build_products(catalog.get("products", []), site_url))
    urls.extend(build_cities(cities, catalog.get("products", []), site_url))
    build_sitemaps(urls, site_url)
    print(f"SEO estatico gerado com sucesso: {len(urls)} URLs no sitemap.")


if __name__ == "__main__":
    main()
