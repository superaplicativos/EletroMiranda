#!/usr/bin/env python3
"""
Gerador completo de SEO / AEO / GEO do Eletro Miranda:
- Páginas dinâmicas por cidade (5.571 municípios) sincronizadas ao vivo com data/catalog.json
- Páginas "Melhor [Categoria] em 2026" (/melhores/<cat>-2026/)
- Páginas comparativas "X vs Y" (/comparar/<a-vs-b>/ + /comparar.html)
- Páginas de Produto (/produto/<id>/) com Gráfico SVG de 30 dias, Voltagem, Procel e Alerta
- Blog SEO/AEO/GEO com 32+ posts e Schema FAQPage + Article (/blog.html + /blog/<slug>/)
- Sitemap particionado (/sitemap.xml)
"""

import html
import json
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"


def fmt_brl(val: float) -> str:
    return f"R$ {float(val):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def resolve_img(img: str, prefix: str) -> str:
    if not img:
        return f"{prefix}assets/img/logo-eletromiranda.png"
    if img.startswith("http") or img.startswith("//"):
        return img
    return f"{prefix}{img}"


def page_shell(title: str, desc: str, canonical: str, prefix: str, body: str, schemas: list[dict] | None = None) -> str:
    ld_tags = "\n  ".join(
        f'<script type="application/ld+json">{json.dumps(s, ensure_ascii=False)}</script>'
        for s in (schemas or [])
    )
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(title)}</title>
  <meta name="description" content="{html.escape(desc)}">
  <link rel="canonical" href="{html.escape(canonical)}">
  <link rel="stylesheet" href="{prefix}css/styles.css">
  {ld_tags}
</head>
<body>
  <header class="site-header">
    <div class="container header-inner">
      <a href="{prefix}index.html" class="header-logo">
        <img src="{prefix}assets/img/logo-eletromiranda.png" alt="EletroMiranda" style="height:48px;">
      </a>
      <nav class="header-nav">
        <a href="{prefix}index.html">Início</a>
        <a href="{prefix}catalogo.html">Catálogo</a>
        <a href="{prefix}cupons.html">Cupons</a>
        <a href="{prefix}comparar.html">Comparar</a>
        <a href="{prefix}blog.html">Blog</a>
        <a href="{prefix}cidades.html">Cidades</a>
        <a href="{prefix}sobre.html">Sobre</a>
      </nav>
    </div>
  </header>
  <main class="container" style="padding:36px 20px;">{body}</main>
  <footer class="site-footer" style="padding:28px 20px;text-align:center;border-top:4px solid #0052cc;background:#ffffff;color:#374151;">
    <p>EletroMiranda — Parceiro Afiliado Mercado Livre. Ofertas, preços e histórico de 30 dias atualizados diariamente.</p>
  </footer>
  <script src="{prefix}js/app.js"></script>
</body>
</html>"""


def svg_price_chart(history: list[dict]) -> str:
    if len(history) < 2:
        return ""
    prices = [float(h["price"]) for h in history]
    min_p, max_p = min(prices), max(prices)
    span = max(max_p - min_p, 1.0)
    w, h, pad = 420, 120, 16
    pts = []
    for i, val in enumerate(prices):
        x = pad + (i / (len(prices) - 1)) * (w - 2 * pad)
        y = h - pad - ((val - min_p) / span) * (h - 2 * pad)
        pts.append(f"{x:.1f},{y:.1f}")
    polyline = " ".join(pts)
    return f"""
    <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:14px;margin:16px 0;">
      <div style="display:flex;justify-content:space-between;font-size:0.85rem;margin-bottom:8px;">
        <strong>Histórico de Preço (Últimos {len(prices)} registros)</strong>
        <span style="color:#00a859;">Mín: {fmt_brl(min_p)} | Máx: {fmt_brl(max_p)}</span>
      </div>
      <svg viewBox="0 0 {w} {h}" style="width:100%;height:110px;display:block;">
        <polyline fill="none" stroke="#0052cc" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" points="{polyline}" />
      </svg>
    </div>"""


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
          <code style="display:block;padding:10px;border:1px dashed #0052cc;border-radius:8px;text-align:center;font-weight:700;margin-bottom:12px;">{html.escape(c['code'])}</code>
          <a class="btn btn-primary" href="{html.escape(c['target_url'])}" target="_blank" rel="nofollow sponsored noopener">Usar Cupom no Mercado Livre</a>
        </article>""")
    body = f"""
    <h1>Cupons de Desconto Mercado Livre</h1>
    <p style="margin:8px 0 24px;opacity:.85;">Códigos promocionais verificados para economizar em eletrônicos e eletrodomésticos.</p>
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
        img_src = resolve_img(p.get("image", ""), "../../")
        disc = round(((p["original_price"] - p["price"]) / p["original_price"]) * 100) if p.get("original_price", 0) > p["price"] else 0
        chart_html = svg_price_chart(p.get("price_history", []))
        lowest_badge = '<span style="background:#00a859;color:#fff;padding:4px 10px;border-radius:999px;font-size:0.8rem;font-weight:700;margin-right:8px;">Menor Preço 30 Dias</span>' if p.get("is_lowest_30d") else ""
        body = f"""
        <p style="opacity:.75;font-size:.9rem;">{html.escape(p.get('category_label', 'Oferta'))} / {html.escape(p.get('brand', ''))}</p>
        <h1 style="margin:8px 0 20px;">{html.escape(p['title'])}</h1>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:24px;">
          <img src="{html.escape(img_src)}" alt="{html.escape(p['title'])}" style="width:100%;max-height:360px;object-fit:contain;background:#fff;border-radius:12px;padding:12px;">
          <div>
            <div style="margin-bottom:10px;">{lowest_badge}{f'<span class="product-card-badge" style="position:static;display:inline-block;">-{disc}%</span>' if disc else ''}</div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;">
              <span style="background:#eff6ff;padding:4px 10px;border-radius:6px;font-size:0.85rem;">⚡ Voltagem: {html.escape(p.get('voltage', 'Bivolt'))}</span>
              <span style="background:#ecfdf5;color:#047857;padding:4px 10px;border-radius:6px;font-size:0.85rem;">🌿 {html.escape(p.get('procel', 'Selo Procel A'))}</span>
            </div>
            <p style="text-decoration:line-through;opacity:.6;">{fmt_brl(p.get('original_price', p['price']))}</p>
            <p style="font-size:2rem;font-weight:800;color:#0052cc;">{fmt_brl(p['price'])}</p>
            <p style="opacity:.85;margin-bottom:12px;">{html.escape(p.get('installment', ''))}</p>
            {chart_html}
            <p style="margin-bottom:20px;">{html.escape(p.get('description', ''))}</p>
            <div style="display:flex;gap:12px;flex-wrap:wrap;">
              <a class="btn btn-primary btn-lg" href="{html.escape(p['affiliate_url'])}" target="_blank" rel="nofollow sponsored noopener">Comprar no Mercado Livre</a>
              <a class="btn btn-outline btn-lg" href="../../melhores/{html.escape(p['category'])}-2026/">Ver Top {html.escape(p.get('category_label', ''))} 2026</a>
            </div>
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
            page_shell(f"{p['title']} | EletroMiranda", f"Compre {p['title']} ({p.get('voltage', 'Bivolt')}) por {fmt_brl(p['price'])} no Mercado Livre.", canonical, "../../", body, [schema]),
            encoding="utf-8",
        )
    return urls


def build_best_of_2026(catalog: dict, site_url: str) -> list[str]:
    urls = []
    by_cat = {}
    for p in catalog.get("products", []):
        by_cat.setdefault(p["category"], []).append(p)

    for cat in catalog.get("categories", []):
        cid = cat["id"]
        items = sorted(by_cat.get(cid, []), key=lambda x: (not x.get("is_lowest_30d", False), x["price"]))[:5]
        if not items:
            continue
        out_dir = ROOT / "melhores" / f"{cid}-2026"
        out_dir.mkdir(parents=True, exist_ok=True)
        canonical = f"{site_url}/melhores/{cid}-2026/"
        urls.append(canonical)

        rows = []
        for idx, p in enumerate(items, 1):
            rows.append(f"""
            <tr>
              <td style="padding:12px;border-bottom:1px solid #e2e8f0;"><strong>#{idx} {html.escape(p['title'])}</strong></td>
              <td style="padding:12px;border-bottom:1px solid #e2e8f0;">{html.escape(p.get('voltage', 'Bivolt'))}</td>
              <td style="padding:12px;border-bottom:1px solid #e2e8f0;">{html.escape(p.get('procel', 'Procel A'))}</td>
              <td style="padding:12px;border-bottom:1px solid #e2e8f0;color:#0052cc;font-weight:800;">{fmt_brl(p['price'])}</td>
              <td style="padding:12px;border-bottom:1px solid #e2e8f0;"><a class="btn btn-primary btn-sm" href="{html.escape(p['affiliate_url'])}" target="_blank" rel="nofollow sponsored noopener">Comprar</a></td>
            </tr>""")

        body = f"""
        <span style="color:#0052cc;font-weight:700;font-size:0.85rem;">GUIA DE COMPRA 2026</span>
        <h1 style="margin:6px 0 16px;">Melhores {html.escape(cat['name'])} Custo-Benefício em 2026</h1>
        <div style="background:#ffffff;border-left:4px solid #0052cc;padding:16px;border-radius:8px;margin-bottom:24px;">
          <strong>Resumo Direto:</strong> Entre os modelos analisados em 2026, o destaque em menor preço é <strong>{html.escape(items[0]['title'])}</strong> por <strong>{fmt_brl(items[0]['price'])}</strong> ({html.escape(items[0].get('voltage', 'Bivolt'))}), com envio pelo Mercado Livre e histórico verificado de 30 dias.
        </div>
        <div style="overflow-x:auto;">
          <table style="width:100%;border-collapse:collapse;background:#f8fafc;border-radius:10px;">
            <thead>
              <tr style="text-align:left;border-bottom:2px solid #e2e8f0;">
                <th style="padding:12px;">Modelo</th><th style="padding:12px;">Voltagem</th><th style="padding:12px;">Eficiência</th><th style="padding:12px;">Preço</th><th style="padding:12px;">Oferta</th>
              </tr>
            </thead>
            <tbody>{''.join(rows)}</tbody>
          </table>
        </div>"""
        (out_dir / "index.html").write_text(
            page_shell(f"Melhores {cat['name']} em 2026 | EletroMiranda", f"Ranking atualizado das melhores {cat['name']} de 2026 com preços, voltagem e selo Procel.", canonical, "../../", body),
            encoding="utf-8",
        )
    return urls


def build_comparisons(catalog: dict, site_url: str) -> list[str]:
    urls = []
    by_cat = {}
    for p in catalog.get("products", []):
        by_cat.setdefault(p["category"], []).append(p)

    hub_links = []
    for cid, items in by_cat.items():
        for a, b in list(combinations(items[:4], 2))[:3]:
            slug = f"{a['id']}-vs-{b['id']}"
            out_dir = ROOT / "comparar" / slug
            out_dir.mkdir(parents=True, exist_ok=True)
            canonical = f"{site_url}/comparar/{slug}/"
            urls.append(canonical)
            hub_links.append(f'<li><a href="comparar/{html.escape(slug)}/" style="color:#0052cc;">{html.escape(a["brand"])} {html.escape(a["model"])} vs {html.escape(b["brand"])} {html.escape(b["model"])} ({html.escape(a["category_label"])})</a></li>')

            cheaper = a if a["price"] <= b["price"] else b
            body = f"""
            <span style="color:#0052cc;font-weight:700;font-size:0.85rem;">COMPARATIVO DIRETO 2026</span>
            <h1 style="margin:6px 0 16px;">{html.escape(a['brand'])} {html.escape(a['model'])} vs {html.escape(b['brand'])} {html.escape(b['model'])}: Qual Comprar?</h1>
            <div style="background:#ffffff;border-left:4px solid #00a859;padding:16px;border-radius:8px;margin-bottom:24px;">
              <strong>Veredito Rápido:</strong> O <strong>{html.escape(cheaper['title'])}</strong> vence em economia imediata custando <strong>{fmt_brl(cheaper['price'])}</strong>, enquanto ambos contam com entrega pelo Mercado Livre e garantia oficial.
            </div>
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:20px;">
              <article class="product-card" style="padding:20px;">
                <img src="{html.escape(resolve_img(a.get('image',''),'../../'))}" alt="{html.escape(a['title'])}" style="width:100%;height:200px;object-fit:contain;background:#fff;border-radius:8px;padding:8px;">
                <h2 style="font-size:1.05rem;margin:12px 0;">{html.escape(a['title'])}</h2>
                <p>⚡ Voltagem: {html.escape(a.get('voltage','Bivolt'))} | 🌿 {html.escape(a.get('procel','Procel A'))}</p>
                <p style="font-size:1.5rem;font-weight:800;color:#0052cc;margin:8px 0;">{fmt_brl(a['price'])}</p>
                <a class="btn btn-primary" href="{html.escape(a['affiliate_url'])}" target="_blank" rel="nofollow sponsored noopener">Comprar {html.escape(a['brand'])}</a>
              </article>
              <article class="product-card" style="padding:20px;">
                <img src="{html.escape(resolve_img(b.get('image',''),'../../'))}" alt="{html.escape(b['title'])}" style="width:100%;height:200px;object-fit:contain;background:#fff;border-radius:8px;padding:8px;">
                <h2 style="font-size:1.05rem;margin:12px 0;">{html.escape(b['title'])}</h2>
                <p>⚡ Voltagem: {html.escape(b.get('voltage','Bivolt'))} | 🌿 {html.escape(b.get('procel','Procel A'))}</p>
                <p style="font-size:1.5rem;font-weight:800;color:#0052cc;margin:8px 0;">{fmt_brl(b['price'])}</p>
                <a class="btn btn-primary" href="{html.escape(b['affiliate_url'])}" target="_blank" rel="nofollow sponsored noopener">Comprar {html.escape(b['brand'])}</a>
              </article>
            </div>"""
            (out_dir / "index.html").write_text(
                page_shell(f"{a['brand']} {a['model']} vs {b['brand']} {b['model']} | EletroMiranda", f"Comparativo técnico e de preço entre {a['title']} e {b['title']}.", canonical, "../../", body),
                encoding="utf-8",
            )

    hub_canonical = f"{site_url}/comparar.html"
    urls.append(hub_canonical)
    best_links = "".join(f'<li><a href="melhores/{html.escape(c["id"])}-2026/" style="color:#00a859;">Melhores {html.escape(c["name"])} em 2026</a></li>' for c in catalog.get("categories", []))
    hub_body = f"""
    <h1>Comparativos e Guias de Compra 2026</h1>
    <p style="margin:8px 0 24px;opacity:.85;">Compare lado a lado especificações, voltagem, selo Procel e menor preço em 30 dias antes de comprar.</p>
    <h2>🏆 Rankings "Melhor em 2026" por Categoria</h2>
    <ul style="line-height:2;margin:12px 0 28px 20px;">{best_links}</ul>
    <h2>⚔️ Comparativos Diretos (X vs Y)</h2>
    <ul style="line-height:2;margin:12px 0 0 20px;">{''.join(hub_links)}</ul>"""
    (ROOT / "comparar.html").write_text(
        page_shell("Comparativos e Rankings 2026 | EletroMiranda", "Compare os principais eletrodomésticos e eletrônicos de 2026 lado a lado.", hub_canonical, "", hub_body),
        encoding="utf-8",
    )
    return urls


def build_blog(posts: list[dict], catalog: dict, site_url: str) -> list[str]:
    urls = []
    prod_map = {p["id"]: p for p in catalog.get("products", [])}
    hub_cards = []

    for post in posts:
        slug = post["slug"]
        out_dir = ROOT / "blog" / slug
        out_dir.mkdir(parents=True, exist_ok=True)
        canonical = f"{site_url}/blog/{slug}/"
        urls.append(canonical)

        img_hub = resolve_img(post.get("image", ""), "")
        img_post = resolve_img(post.get("image", ""), "../../")
        rel_prods = [prod_map[pid] for pid in post.get("featured_product_ids", []) if pid in prod_map]

        hub_cards.append(f"""
        <article class="product-card" style="padding:16px;">
          <img src="{html.escape(img_hub)}" alt="{html.escape(post['title'])}" style="width:100%;height:170px;object-fit:contain;background:#fff;border-radius:8px;padding:8px;">
          <span style="color:#0052cc;font-size:0.75rem;font-weight:700;margin-top:10px;display:block;">{html.escape(post['pillar'])} • {html.escape(post['category_label'])}</span>
          <h2 style="font-size:1.05rem;margin:6px 0 10px;">{html.escape(post['title'])}</h2>
          <p style="font-size:0.88rem;opacity:.8;margin-bottom:12px;">{html.escape(post['aeo_answer'][:120])}...</p>
          <a class="btn btn-outline btn-sm" href="blog/{html.escape(slug)}/">Ler Guia Completo</a>
        </article>""")

        prod_cards_html = "".join(f"""
        <article class="product-card" style="padding:14px;">
          <img src="{html.escape(resolve_img(rp.get('image',''),'../../'))}" alt="{html.escape(rp['title'])}" style="width:100%;height:160px;object-fit:contain;background:#fff;border-radius:8px;padding:6px;">
          <h3 style="font-size:0.95rem;margin:10px 0 4px;">{html.escape(rp['title'])}</h3>
          <p style="font-size:0.82rem;opacity:.8;">⚡ {html.escape(rp.get('voltage','Bivolt'))} | 🌿 {html.escape(rp.get('procel','Procel A'))}</p>
          <p style="font-size:1.25rem;font-weight:800;color:#0052cc;margin:6px 0;">{fmt_brl(rp['price'])}</p>
          <a class="btn btn-primary btn-sm" href="{html.escape(rp['affiliate_url'])}" target="_blank" rel="nofollow sponsored noopener">Ver Oferta no ML</a>
        </article>""" for rp in rel_prods)

        body = f"""
        <p style="opacity:.75;font-size:0.88rem;"><a href="../../blog.html" style="color:#0052cc;">Blog</a> / {html.escape(post['pillar'])} / {html.escape(post['category_label'])}</p>
        <h1 style="margin:8px 0 16px;">{html.escape(post['title'])}</h1>
        <div style="background:#ffffff;border-left:4px solid #0052cc;padding:16px;border-radius:8px;margin-bottom:24px;">
          <strong>Resposta Direta (Resumo 2026):</strong> {html.escape(post['aeo_answer'])}
        </div>
        <img src="{html.escape(img_post)}" alt="{html.escape(post['title'])}" style="width:100%;max-height:360px;object-fit:contain;background:#fff;border-radius:12px;padding:16px;margin-bottom:24px;">
        <h2>O que avaliar antes de comprar no Mercado Livre</h2>
        <ul style="line-height:1.9;margin:12px 0 24px 20px;">
          <li><strong>Voltagem e Selo Procel:</strong> Confira sempre se sua cidade utiliza 127V ou 220V e prefira modelos com Selo Procel A ou tecnologia Inverter.</li>
          <li><strong>Histórico de 30 dias:</strong> Verifique se o produto exibe nosso selo verde de <em>Menor Preço 30d</em> antes de clicar.</li>
          <li><strong>Frete Full e Garantia:</strong> Priorize envios Full com nota fiscal e garantia oficial de fábrica.</li>
        </ul>
        <h2>Modelos Recomendados e Preços Atualizados</h2>
        <div class="products-grid" style="margin-top:16px;">{prod_cards_html}</div>
        <div style="margin-top:28px;padding:16px;background:#f8fafc;border-radius:10px;">
          <strong>Quer economizar ainda mais?</strong> Confira os <a href="../../cupons.html" style="color:#0052cc;">cupons ativos hoje</a> ou veja o <a href="../../melhores/{html.escape(post['category'])}-2026/" style="color:#00a859;">ranking completo de {html.escape(post['category_label'])} em 2026</a>.
        </div>"""

        article_schema = {
            "@context": "https://schema.org",
            "@type": "Article",
            "headline": post["title"],
            "datePublished": post["published_at"],
            "author": {"@type": "Organization", "name": "Eletro Miranda"},
        }
        faq_schema = {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [{
                "@type": "Question",
                "name": post["title"],
                "acceptedAnswer": {"@type": "Answer", "text": post["aeo_answer"]},
            }],
        }
        (out_dir / "index.html").write_text(
            page_shell(f"{post['title']} | Blog EletroMiranda", post["aeo_answer"][:155], canonical, "../../", body, [article_schema, faq_schema]),
            encoding="utf-8",
        )

    blog_canonical = f"{site_url}/blog.html"
    urls.append(blog_canonical)
    blog_body = f"""
    <h1>Blog e Guias de Compra Eletro Miranda ({len(posts)} artigos)</h1>
    <p style="margin:8px 0 24px;opacity:.85;">Análises técnicas, comparativos, dicas de economia de energia e alertas de queda real de preço.</p>
    <div class="products-grid">{''.join(hub_cards)}</div>"""
    (ROOT / "blog.html").write_text(
        page_shell("Blog e Guias de Compra 2026 | EletroMiranda", "Artigos, comparativos e guias de compra de eletrônicos e eletrodomésticos otimizados para 2026.", blog_canonical, "", blog_body),
        encoding="utf-8",
    )
    return urls


def build_cities(cities: list[dict], products: list[dict], site_url: str) -> list[str]:
    urls = []
    by_uf = {}

    # Seleciona 1 destaque por categoria (8 categorias) para SSR inicial rico
    by_cat = {}
    for p in products:
        by_cat.setdefault(p["category"], []).append(p)
    initial_mix = [items[0] for items in by_cat.values()][:8]

    for c in cities:
        by_uf.setdefault(c["uf"], []).append(c)
        out_dir = ROOT / "ofertas" / c["slug"]
        out_dir.mkdir(parents=True, exist_ok=True)
        canonical = f"{site_url}/ofertas/{c['slug']}/"
        urls.append(canonical)

        ssr_cards = "".join(f"""
        <article class="product-card" style="padding:14px;">
          <img src="{html.escape(resolve_img(p.get('image',''),'../../'))}" alt="{html.escape(p['title'])}" style="width:100%;height:170px;object-fit:contain;background:#fff;border-radius:8px;padding:6px;">
          <h3 style="font-size:.95rem;margin:10px 0 6px;">{html.escape(p['title'][:68])}</h3>
          <p style="font-size:0.8rem;opacity:.8;">⚡ {html.escape(p.get('voltage','Bivolt'))} | 🌿 {html.escape(p.get('procel','Procel A'))}</p>
          <p style="font-weight:800;color:#0052cc;font-size:1.2rem;margin:6px 0;">{fmt_brl(p['price'])}</p>
          <a class="btn btn-primary btn-sm" style="width:100%;" href="../../produto/{html.escape(p['id'])}/">Ver Oferta</a>
        </article>""" for p in initial_mix)

        # Hidratação dinâmica em tempo real lendo ../../data/catalog.json!
        dynamic_script = f"""
        <script>
        (async function() {{
          try {{
            const res = await fetch('../../data/catalog.json?v=' + Date.now());
            if (!res.ok) return;
            const data = await res.json();
            const cityVolt = {json.dumps(c['voltage'])};
            const list = (data.products || []).filter(p => {{
              const v = p.voltage || 'Bivolt';
              return v.includes('Bivolt') || v.includes(cityVolt) || (cityVolt.includes('127V') && v.includes('110V')) || v.includes('ou');
            }}).slice(0, 12);
            const grid = document.getElementById('cityDynamicGrid');
            if (grid && list.length && window.EletroMiranda) {{
              grid.innerHTML = list.map(p => {{
                const orig = p.original_price > p.price ? `<span style="text-decoration:line-through;opacity:.6;font-size:0.85rem;">${{EletroMiranda.formatPrice(p.original_price)}}</span> ` : '';
                const badge = p.is_lowest_30d ? '<span style="background:#00a859;color:#fff;font-size:11px;padding:2px 7px;border-radius:999px;">Menor Preço 30d</span>' : '';
                const imgUrl = (p.image || '').startsWith('http') ? p.image : '../../' + p.image;
                return `<article class="product-card" style="padding:14px;">
                  <img src="${{imgUrl}}" alt="${{EletroMiranda.escapeHtml(p.title)}}" style="width:100%;height:170px;object-fit:contain;background:#fff;border-radius:8px;padding:6px;">
                  <div style="margin-top:8px;">${{badge}}</div>
                  <h3 style="font-size:.95rem;margin:8px 0 6px;">${{EletroMiranda.escapeHtml(p.title)}}</h3>
                  <p style="font-size:0.8rem;opacity:.8;">⚡ ${{EletroMiranda.escapeHtml(p.voltage || 'Bivolt')}} | 🌿 ${{EletroMiranda.escapeHtml(p.procel || 'Procel A')}}</p>
                  <p style="margin:6px 0;">${{orig}}<strong style="color:#0052cc;font-size:1.2rem;">${{EletroMiranda.formatPrice(p.price)}}</strong></p>
                  <div style="display:flex;gap:8px;margin-top:10px;">
                    <a class="btn btn-outline btn-sm" href="../../produto/${{encodeURIComponent(p.id)}}/">Detalhes</a>
                    <a class="btn btn-primary btn-sm" href="${{p.affiliate_url}}" target="_blank" rel="nofollow sponsored noopener">Comprar</a>
                  </div>
                </article>`;
              }}).join('');
            }}
          }} catch (e) {{}}
        }})();
        </script>"""

        body = f"""
        <h1>Eletrônicos e Eletrodomésticos em {html.escape(c['city'])} - {html.escape(c['uf'])}</h1>
        <p style="margin:8px 0 24px;opacity:.85;">
          Guia sincronizado para <strong>{html.escape(c['city'])} ({html.escape(c['uf'])})</strong>:
          voltagem compatível <strong>{html.escape(c['voltage'])}</strong>, clima <strong>{html.escape(c['climate'])}</strong>
          e entrega estimada Full em <strong>{html.escape(c['full_delivery_days'])}</strong>.
        </p>
        <div class="products-grid" id="cityDynamicGrid">{ssr_cards}</div>
        {dynamic_script}"""
        (out_dir / "index.html").write_text(
            page_shell(
                f"Ofertas em {c['city']} ({c['uf']}) | EletroMiranda",
                f"Eletrônicos e eletrodomésticos compatíveis com {c['voltage']} para entrega em {c['city']} - {c['uf']}.",
                canonical,
                "../../",
                body,
            ),
            encoding="utf-8",
        )

    uf_blocks = []
    for uf in sorted(by_uf.keys()):
        links = " · ".join(
            f'<a href="ofertas/{html.escape(c["slug"])}/" style="color:#0052cc;">{html.escape(c["city"])}</a>'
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


def prune_stale_pages(catalog: dict, posts: list[dict]) -> None:
    """Remove paginas estaticas de produtos que sairam do catalogo publicado
    (preco nao confirmado ou link invalido) e de posts removidos, para nunca
    deixar preco antigo no ar. comparar/ e melhores/ sao regerados do zero."""
    import shutil
    ids = {p["id"] for p in catalog.get("products", [])}
    slugs = {p["slug"] for p in posts}
    for base, keep in (("produto", ids), ("blog", slugs), ("comparar", set()), ("melhores", set())):
        d = ROOT / base
        if not d.is_dir():
            continue
        for sub in d.iterdir():
            if sub.is_dir() and sub.name not in keep:
                shutil.rmtree(sub, ignore_errors=True)


def main():
    config = json.loads((DATA_DIR / "config.json").read_text(encoding="utf-8"))
    catalog = json.loads((DATA_DIR / "catalog.json").read_text(encoding="utf-8"))
    coupons = json.loads((DATA_DIR / "cupons.json").read_text(encoding="utf-8"))
    cities = json.loads((DATA_DIR / "cities.json").read_text(encoding="utf-8"))
    posts = json.loads((DATA_DIR / "blog_posts.json").read_text(encoding="utf-8"))

    prune_stale_pages(catalog, posts)
    site_url = config["site_url"].rstrip("/")
    urls = [f"{site_url}/", f"{site_url}/catalogo.html", f"{site_url}/sobre.html"]
    urls.append(build_coupons(coupons, site_url))
    urls.extend(build_products(catalog.get("products", []), site_url))
    urls.extend(build_best_of_2026(catalog, site_url))
    urls.extend(build_comparisons(catalog, site_url))
    urls.extend(build_blog(posts, catalog, site_url))
    urls.extend(build_cities(cities, catalog.get("products", []), site_url))
    build_sitemaps(urls, site_url)
    print(f"SEO/AEO/GEO completo gerado: {len(urls)} URLs no sitemap!")


if __name__ == "__main__":
    main()
