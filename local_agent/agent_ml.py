#!/usr/bin/env python3
"""
Agente local Eletro Miranda (roda no PC Windows do Guilherme).

Fluxo diario:
  1. Le o catalogo mestre interno (data/catalogo_mestre.json).
  2. Para cada produto: resolve a URL do anuncio real, le preco/Pix/parcelamento/
     disponibilidade direto da pagina do Mercado Livre e garante um link meli.la
     oficial validado (o redirect precisa cair no mesmo anuncio).
  3. Descobre produtos novos por categoria (entram so se passarem pelo passo 2).
  4. Publica em data/catalog.json SOMENTE produtos com preco confirmado nas
     ultimas 30 horas e meli.la validado. Nada de preco inventado.
  5. Gera blog/SEO, faz git pull --rebase, commit e push.

Uso:
  python local_agent/agent_ml.py --setup             (login unico no Mercado Livre)
  python local_agent/agent_ml.py                     (ciclo diario)
  python local_agent/agent_ml.py --visible           (ciclo diario com janela visivel)
  python local_agent/agent_ml.py --probe URL         (diagnostico de uma pagina de produto)
  python local_agent/agent_ml.py --probe-link URL    (diagnostico do gerador de meli.la)
  python local_agent/agent_ml.py --no-push           (ciclo sem publicar no GitHub)

Codigos de saida: 0 ok | 2 sessao expirada/bloqueio do ML | 3 falha no git | 4 nada verificado | 1 outro erro
"""

import argparse
import json
import random
import re
import subprocess
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CATALOG_PATH = DATA_DIR / "catalog.json"            # o que o site le
MASTER_PATH = DATA_DIR / "catalogo_mestre.json"      # interno, tudo que monitoramos
HISTORY_PATH = DATA_DIR / "historico_precos.json"
CONFIG_PATH = DATA_DIR / "config.json"
STATUS_PATH = ROOT / "logs" / "ultimo_status.json"
PROBE_DIR = ROOT / "logs" / "probe"
PROFILE_DIR = Path(__file__).resolve().parent / "ml_profile"

LINKBUILDER_URLS = [
    "https://www.mercadolivre.com.br/afiliados/linkbuilder",
    "https://www.mercadolivre.com.br/afiliados/hub",
]
MATT_WORD = "mirandadeaguiarguilherme"
MATT_TOOL = "60558728"

FRESH_HOURS = 30            # preco mais velho que isso nao vai para o site
LINK_REVALIDATE_DAYS = 7    # revalida o meli.la a cada 7 dias
MAX_JUMP = 0.5              # variacao > 50% num dia vai para revisao em vez de publicar
NEW_PER_CATEGORY = 2

MELI_RE = re.compile(r"https?://meli\.la/[A-Za-z0-9]+")
MLB_RE = re.compile(r"MLB-?(\d{6,})", re.I)


class BlockedError(Exception):
    """Mercado Livre pediu login, captcha ou verificacao. Nao tentamos burlar."""


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.isoformat()


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def pause(a: float = 3.0, b: float = 6.0) -> None:
    time.sleep(random.uniform(a, b))


def ml_id_from(url: str) -> str | None:
    m = MLB_RE.search(url or "")
    return m.group(1) if m else None


def clean_url(url: str) -> str:
    return (url or "").split("?")[0].split("#")[0]


def is_listing_url(url: str) -> bool:
    u = url or ""
    return ("mercadolivre.com.br" in u) and ml_id_from(u) is not None and "lista.mercadolivre" not in u


def brl(text: str | None) -> float | None:
    """'2.174' / '2.174,45' / '2174.45' -> float."""
    if text is None:
        return None
    t = str(text).strip()
    if not t:
        return None
    if re.fullmatch(r"\d+(\.\d+)?", t):
        return round(float(t), 2)
    t = re.sub(r"[^\d,]", "", t).replace(",", ".")
    try:
        return round(float(t), 2)
    except ValueError:
        return None


def fmt_brl(v: float) -> str:
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ---------------------------------------------------------------- navegador

def launch_browser(pw, headless: bool, offscreen: bool = False):
    """Chrome (ou Edge) real instalado, com o perfil onde voce fez login."""
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    args = ["--start-maximized"]
    if offscreen and not headless:
        args = ["--window-position=-2400,-2400", "--window-size=1366,900"]
    last = None
    for channel in ("chrome", "msedge", None):
        try:
            kw = dict(user_data_dir=str(PROFILE_DIR), headless=headless, viewport=None, args=args,
                      locale="pt-BR")
            if channel:
                kw["channel"] = channel
            return pw.chromium.launch_persistent_context(**kw)
        except Exception as exc:  # noqa: BLE001
            last = exc
    raise RuntimeError(f"Nao foi possivel abrir Chrome/Edge: {last}")


def check_blocked(page) -> None:
    url = page.url.lower()
    if any(k in url for k in ("/login", "/jms/", "account-verification", "/security/", "captcha")):
        raise BlockedError(f"Mercado Livre pediu login/verificacao em {page.url}")
    try:
        txt = page.locator("body").inner_text(timeout=3000)[:3000].lower()
    except Exception:  # noqa: BLE001
        return
    if any(k in txt for k in ("não sou um robô", "nao sou um robo", "verificação de segurança",
                               "confirme que você é humano", "digite o código")):
        raise BlockedError(f"Mercado Livre pediu verificacao humana em {page.url}")


def goto(page, url: str, wait_ms: int = 1500) -> None:
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except PWTimeout:
        pass
    page.wait_for_timeout(wait_ms)
    check_blocked(page)


# ------------------------------------------------------------- pagina do anuncio

EXTRACT_JS = r"""
() => {
  const q = s => document.querySelector(s);
  const txt = el => el ? (el.innerText || el.textContent || '').trim() : '';
  const money = el => {
    if (!el) return null;
    const f = el.querySelector('.andes-money-amount__fraction');
    const c = el.querySelector('.andes-money-amount__cents');
    if (!f) return null;
    return f.textContent.replace(/\D/g,'') + (c ? '.' + c.textContent.replace(/\D/g,'').padEnd(2,'0') : '');
  };
  const priceRoot = q('.ui-pdp-price') || q('#price') || q('[class*="price__container"]');
  const cur = q('.ui-pdp-price__second-line .andes-money-amount') ||
              (priceRoot ? priceRoot.querySelector('.andes-money-amount:not(.andes-money-amount--previous)') : null);
  const prev = q('.ui-pdp-price__original-value') || (priceRoot ? priceRoot.querySelector('.andes-money-amount--previous') : null);
  const subt = q('.ui-pdp-price__subtitles') || q('#pricing_price_subtitle');
  const ld = [...document.querySelectorAll('script[type="application/ld+json"]')].map(s => s.textContent);
  const meta = q('meta[itemprop="price"]');
  const ogimg = q('meta[property="og:image"]');
  const imgs = [...document.querySelectorAll('.ui-pdp-gallery img, figure.ui-pdp-gallery__figure img')]
      .map(i => i.getAttribute('data-zoom') || i.getAttribute('data-src') || i.src)
      .filter(u => u && u.startsWith('http'));
  const main = q('main') || document.body;
  return {
    url: location.href,
    title: txt(q('h1.ui-pdp-title') || q('h1')),
    current: money(cur),
    previous: money(prev),
    meta_price: meta ? meta.getAttribute('content') : null,
    price_text: txt(priceRoot).slice(0, 600),
    subtitle_text: txt(subt).slice(0, 300),
    subtitle_money: subt ? money(subt.querySelector('.andes-money-amount')) : null,
    header_sub: txt(q('.ui-pdp-header__subtitle') || q('.ui-pdp-subtitle')).slice(0, 120),
    rating: txt(q('.ui-pdp-review__rating')),
    reviews: txt(q('.ui-pdp-review__amount')),
    ld: ld,
    og_image: ogimg ? ogimg.getAttribute('content') : null,
    images: [...new Set(imgs)].slice(0, 6),
    page_text: txt(main).slice(0, 6000),
  };
}
"""


def parse_ld(ld_list: list[str]) -> dict:
    out = {}
    for raw in ld_list or []:
        try:
            data = json.loads(raw)
        except Exception:  # noqa: BLE001
            continue
        items = data if isinstance(data, list) else [data]
        for it in items:
            if not isinstance(it, dict):
                continue
            if it.get("@type") == "Product" or "offers" in it:
                offers = it.get("offers") or {}
                if isinstance(offers, list):
                    offers = offers[0] if offers else {}
                out.setdefault("price", offers.get("price"))
                out.setdefault("availability", offers.get("availability"))
                agg = it.get("aggregateRating") or {}
                out.setdefault("rating", agg.get("ratingValue"))
                out.setdefault("reviews", agg.get("reviewCount") or agg.get("ratingCount"))
                out.setdefault("brand", (it.get("brand") or {}).get("name") if isinstance(it.get("brand"), dict) else it.get("brand"))
                out.setdefault("image", it.get("image"))
    return out


def read_offer(page, url: str) -> dict:
    """Abre o anuncio e devolve somente o que a pagina mostra."""
    goto(page, url)
    raw = page.evaluate(EXTRACT_JS)
    ld = parse_ld(raw.get("ld", []))
    text = raw.get("page_text", "")
    low = text.lower()
    final = clean_url(raw.get("url") or page.url)

    unavailable = any(k in low for k in (
        "anúncio pausado", "este produto está indisponível", "publicação pausada",
        "sem estoque", "estoque esgotado", "produto indisponível",
    )) or (str(ld.get("availability", "")).lower().endswith("outofstock"))

    price = brl(raw.get("current")) or brl(raw.get("meta_price")) or brl(str(ld.get("price") or ""))
    previous = brl(raw.get("previous"))

    pix = None
    m = re.search(r"R\$\s*([\d\.]+(?:,\d{1,2})?)\s*(?:no|com|via)\s*pix", raw.get("price_text", "") + " " + raw.get("subtitle_text", ""), re.I)
    if m:
        pix = brl(m.group(1))
    elif re.search(r"\bno\s*pix\b|\bcom\s*pix\b", raw.get("price_text", ""), re.I):
        pix = price  # o preco principal ja e o preco no Pix

    installment = ""
    sub = re.sub(r"\s+", " ", raw.get("subtitle_text", "") or "")
    mi = re.search(r"(\d{1,2})\s*x", sub)
    inst_val = brl(raw.get("subtitle_money"))
    if mi and inst_val:
        installment = f"{mi.group(1)}x de {fmt_brl(inst_val)}" + (" sem juros" if "sem juros" in sub.lower() else "")

    def num(s):
        s = re.sub(r"[^\d,\.]", "", str(s or ""))
        if not s:
            return None
        if "," in s:                      # 4,8  /  1.234,5
            s = s.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"\d{1,3}(\.\d{3})+", s):  # 1.234 (milhar)
            s = s.replace(".", "")
        try:
            return float(s)
        except ValueError:
            return None

    rating = num(raw.get("rating")) or num(ld.get("rating"))
    reviews = num(raw.get("reviews")) or num(ld.get("reviews"))
    if rating and rating > 5:
        rating = None

    sold = ""
    ms = re.search(r"\+?\s*[\d\.]+\s*(mil)?\s*vendid[oa]s", raw.get("header_sub", ""), re.I)
    if ms:
        sold = ms.group(0).strip()

    images = raw.get("images") or []
    if not images and raw.get("og_image"):
        images = [raw["og_image"]]

    return {
        "final_url": final,
        "ml_id": ml_id_from(final) or ml_id_from(url),
        "title": raw.get("title", ""),
        "available": bool(price) and not unavailable,
        "price": price,
        "original_price": previous if (previous and price and previous > price) else price,
        "pix_price": pix or price,
        "installment": installment,
        "rating": round(rating, 1) if rating else None,
        "reviews": int(reviews) if reviews else None,
        "sold": sold,
        "free_shipping": ("frete grátis" in low) or ("chegará grátis" in low) or ("envio grátis" in low),
        "images": images,
        "_raw": raw,
    }


# ------------------------------------------------------------- meli.la

def _scan_meli(page, captured: list[str]) -> str | None:
    for link in captured:
        return link
    try:
        vals = page.evaluate("""() => [...document.querySelectorAll('input,textarea')].map(e => e.value || '')
                                    .concat([document.body.innerText])""")
    except Exception:  # noqa: BLE001
        vals = []
    for v in vals:
        m = MELI_RE.search(v or "")
        if m:
            return m.group(0)
    return None


def _attach_capture(page) -> list[str]:
    captured: list[str] = []

    def on_resp(resp):
        try:
            ct = resp.headers.get("content-type", "")
            if "json" in ct or "text" in ct:
                body = resp.text()
                for m in MELI_RE.finditer(body):
                    captured.append(m.group(0))
        except Exception:  # noqa: BLE001
            pass

    page.on("response", on_resp)
    return captured


def generate_meli_la(ctx, product_url: str, probe: bool = False) -> str | None:
    """Gera meli.la na sua sessao logada. Tenta o Gerador de Links e depois o botao da propria pagina."""
    page = ctx.new_page()
    captured = _attach_capture(page)
    try:
        # 1) Gerador de links do painel de afiliados
        for lb in LINKBUILDER_URLS:
            try:
                goto(page, lb, 2500)
            except BlockedError:
                raise
            except Exception as exc:  # noqa: BLE001
                log(f"   gerador {lb} nao abriu: {exc}")
                continue
            field = page.locator('textarea, input[type="url"], input[type="text"]:not([name="as_word"]):not(.nav-search-input)')
            if field.count() == 0:
                continue
            f = field.first
            f.click()
            f.fill(product_url)
            page.wait_for_timeout(600)
            btn = page.get_by_role("button", name=re.compile(r"gerar|criar|encurtar", re.I))
            if btn.count() == 0:
                btn = page.locator("button[type=submit]")
            if btn.count() > 0:
                btn.first.click()
                for _ in range(12):
                    page.wait_for_timeout(700)
                    link = _scan_meli(page, captured)
                    if link:
                        return link
            if probe:
                dump(page, "linkbuilder")

        # 2) Barra de afiliado na pagina do produto (botao Compartilhar / Gerar link)
        goto(page, product_url, 2500)
        for name in (r"gerar link", r"compartilhar", r"copiar link"):
            b = page.get_by_role("button", name=re.compile(name, re.I))
            if b.count() == 0:
                b = page.get_by_text(re.compile(name, re.I))
            if b.count() > 0:
                try:
                    b.first.click(timeout=4000)
                except Exception:  # noqa: BLE001
                    continue
                for _ in range(10):
                    page.wait_for_timeout(700)
                    link = _scan_meli(page, captured)
                    if link:
                        return link
        if probe:
            dump(page, "produto_afiliado")
        return None
    finally:
        page.close()


def validate_meli_la(ctx, link: str, expected_ml_id: str | None) -> tuple[bool, str]:
    """Abre o meli.la e confere se o destino e o mesmo anuncio (e nao /social/.../lists)."""
    page = ctx.new_page()
    try:
        page.goto(link, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(2500)
        check_blocked(page)
        final = page.url
        if "/social/" in final:
            return False, final
        if expected_ml_id and expected_ml_id not in final:
            return False, final
        if not ml_id_from(final):
            return False, final
        return True, final
    finally:
        page.close()


# ------------------------------------------------------------- resolucao de anuncio

def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def pick_listing_from_search(page, search_url: str, brand: str, model: str) -> str | None:
    goto(page, search_url, 2000)
    cards = page.locator("li.ui-search-layout__item, div.poly-card").all()[:24]
    model_tokens = [norm(t) for t in re.split(r"\s+", model or "") if len(norm(t)) >= 2]
    b = norm(brand)
    for card in cards:
        a = card.locator("a.poly-component__title, a.ui-search-link, h2 a, h3 a").first
        if a.count() == 0:
            continue
        href = a.get_attribute("href") or ""
        if "click1." in href or not ml_id_from(href):
            continue  # anuncio patrocinado ou sem id
        title = norm(a.inner_text())
        hay = title + norm(href)
        if b and b not in hay:
            continue
        if model_tokens and not all(t in hay for t in model_tokens):
            continue
        return clean_url(href)
    return None


def resolve_listing(page, prod: dict) -> str | None:
    src = prod.get("source_url") or ""
    if is_listing_url(src):
        return clean_url(src)
    aff = prod.get("affiliate_url") or ""
    if MELI_RE.match(aff):
        goto(page, aff, 2500)
        if is_listing_url(page.url):
            return clean_url(page.url)
        log(f"   meli.la de {prod['id']} nao leva a um anuncio: {page.url}")
        return None
    if is_listing_url(aff):
        return clean_url(aff)
    if "lista.mercadolivre" in aff:
        return pick_listing_from_search(page, clean_url(aff), prod.get("brand", ""), prod.get("model", ""))
    return None


# ------------------------------------------------------------- diagnostico

def dump(page, name: str) -> None:
    PROBE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%H%M%S")
    try:
        (PROBE_DIR / f"{name}_{stamp}.html").write_text(page.content(), encoding="utf-8")
        page.screenshot(path=str(PROBE_DIR / f"{name}_{stamp}.png"), full_page=False)
        log(f"   diagnostico salvo em logs/probe/{name}_{stamp}.*")
    except Exception as exc:  # noqa: BLE001
        log(f"   falha ao salvar diagnostico: {exc}")


def run_probe(url: str, link_mode: bool) -> None:
    with sync_playwright() as pw:
        ctx = launch_browser(pw, headless=False)
        page = ctx.new_page()
        if link_mode:
            link = generate_meli_la(ctx, url, probe=True)
            log(f"meli.la gerado: {link}")
            if link:
                ok, final = validate_meli_la(ctx, link, ml_id_from(url))
                log(f"validacao: {ok} -> {final}")
        else:
            info = read_offer(page, url)
            dump(page, "produto")
            raw = info.pop("_raw")
            raw.pop("page_text", None)
            print(json.dumps(info, ensure_ascii=False, indent=2))
            print(json.dumps({k: v for k, v in raw.items() if k != "ld"}, ensure_ascii=False, indent=2))
        ctx.close()


# ------------------------------------------------------------- dados

def load_json(path: Path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def init_master() -> dict:
    """Primeira execucao: cria o mestre a partir do catalog.json e zera o historico inventado."""
    if MASTER_PATH.exists():
        return load_json(MASTER_PATH, {})
    cat = load_json(CATALOG_PATH, {"products": [], "categories": []})
    for p in cat.get("products", []):
        for k in ("price_history", "avg_price_30d", "min_price_30d", "drop_vs_avg_pct", "is_lowest_30d"):
            p.pop(k, None)
        p["price_checked_at"] = None
        p["link_validated_at"] = None
        p["status"] = "pendente"
    master = {"categories": cat.get("categories", []), "products": cat.get("products", []),
              "created_at": iso(now_utc())}
    save_json(MASTER_PATH, master)
    save_json(HISTORY_PATH, {})  # o historico anterior nao era real
    blog_path = DATA_DIR / "blog_posts.json"
    posts = load_json(blog_path, [])
    kept = [b for b in posts if not str(b.get("slug", "")).startswith("queda-de-preco-")]
    if len(kept) != len(posts):
        save_json(blog_path, kept)
        log(f"Removidos {len(posts) - len(kept)} posts de 'queda de preco' baseados em historico nao verificado.")
    log("Catalogo mestre criado e historico de precos zerado (dados anteriores nao eram verificados).")
    return master


def is_fresh(p: dict) -> bool:
    t = parse_iso(p.get("price_checked_at"))
    return bool(t and now_utc() - t <= timedelta(hours=FRESH_HOURS))


def link_ok(p: dict) -> bool:
    return bool(MELI_RE.match(p.get("affiliate_url") or "")) and bool(p.get("link_validated_at"))


def apply_history(master: dict, history: dict) -> None:
    today = datetime.now().strftime("%Y-%m-%d")
    for p in master["products"]:
        pid = p["id"]
        entries = history.get(pid, {})
        if is_fresh(p) and p.get("price"):
            entries[today] = p["price"]
        dates = sorted(entries)[-30:]
        entries = {d: entries[d] for d in dates}
        if entries:
            history[pid] = entries
        p["price_history"] = [{"date": d, "price": entries[d]} for d in dates]
        if len(entries) >= 7 and p.get("price"):
            vals = list(entries.values())
            avg = round(sum(vals) / len(vals), 2)
            mn = round(min(vals), 2)
            p["avg_price_30d"] = avg
            p["min_price_30d"] = mn
            p["drop_vs_avg_pct"] = max(0, round((avg - p["price"]) / avg * 100)) if avg else 0
            p["is_lowest_30d"] = p["price"] <= mn and p["drop_vs_avg_pct"] > 0
        else:  # menos de 7 dias de dados reais: sem selo de menor preco
            p["avg_price_30d"] = p.get("price")
            p["min_price_30d"] = p.get("price")
            p["drop_vs_avg_pct"] = 0
            p["is_lowest_30d"] = False


def publish_catalog(master: dict) -> int:
    published = [p for p in master["products"] if p.get("available") and is_fresh(p) and link_ok(p)]
    counts: dict[str, int] = {}
    for p in published:
        counts[p["category"]] = counts.get(p["category"], 0) + 1
    cats = []
    for c in master.get("categories", []):
        c = dict(c)
        c["count"] = counts.get(c["id"], 0)
        cats.append(c)
    save_json(CATALOG_PATH, {"products": published, "categories": cats, "updated_at": iso(now_utc())})
    return len(published)


# ------------------------------------------------------------- ciclo

def update_product(ctx, page, prod: dict, stats: dict) -> None:
    pid = prod["id"]
    # 1. anuncio real
    listing = resolve_listing(page, prod)
    if not listing:
        prod["status"] = "revisar: anuncio nao encontrado"
        stats["revisar"].append(pid)
        log(f"[REVISAR] {pid}: nao achei o anuncio correspondente")
        return
    prod["source_url"] = listing
    prod["ml_id"] = ml_id_from(listing)
    pause()

    # 2. preco real
    info = read_offer(page, listing)
    info.pop("_raw", None)
    prev_price = prod.get("price") if prod.get("price_checked_at") else None
    if not info["available"]:
        prod["available"] = False
        prod["price_checked_at"] = iso(now_utc())
        prod["status"] = "indisponivel"
        log(f"[INDISPONIVEL] {pid}")
        return
    if prev_price and abs(info["price"] - prev_price) / prev_price > MAX_JUMP:
        prod["status"] = f"revisar: preco saltou de {prev_price} para {info['price']}"
        prod["price_checked_at"] = None
        stats["revisar"].append(pid)
        log(f"[REVISAR] {pid}: variacao suspeita {prev_price} -> {info['price']}")
        return
    old = prod.get("price")
    for k in ("price", "original_price", "pix_price", "installment", "free_shipping"):
        prod[k] = info[k]
    for k in ("rating", "reviews"):
        if info[k] is not None:
            prod[k] = info[k]
    if info["sold"]:
        prod["sold"] = info["sold"]
    prod["available"] = True
    prod["price_checked_at"] = iso(now_utc())
    prod["updated_at"] = prod["price_checked_at"]
    stats["precos"] += 1
    log(f"[PRECO] {pid}: {old} -> {info['price']} (Pix {info['pix_price']}, {info['installment'] or 'sem parcelamento lido'})")

    # 3. meli.la validado
    lv = parse_iso(prod.get("link_validated_at"))
    need_check = not lv or now_utc() - lv > timedelta(days=LINK_REVALIDATE_DAYS)
    aff = prod.get("affiliate_url") or ""
    if MELI_RE.match(aff) and need_check:
        ok, final = validate_meli_la(ctx, aff, prod["ml_id"])
        if ok:
            prod["link_validated_at"] = iso(now_utc())
        else:
            log(f"   meli.la atual de {pid} leva para {final}; gerando outro")
            prod["link_validated_at"] = None
            aff = ""
    if not MELI_RE.match(aff):
        pause()
        link = generate_meli_la(ctx, listing)
        if link:
            ok, final = validate_meli_la(ctx, link, prod["ml_id"])
            if ok:
                prod["affiliate_url"] = link
                prod["link_validated_at"] = iso(now_utc())
                stats["links"] += 1
                log(f"[MELI.LA] {pid} -> {link}")
            else:
                log(f"[REVISAR] {pid}: meli.la {link} caiu em {final}")
                stats["revisar"].append(pid)
        else:
            stats["sem_link"].append(pid)
            log(f"[SEM LINK] {pid}: nao consegui gerar meli.la")
    prod["status"] = "ok" if link_ok(prod) else "sem meli.la validado"


def discover(ctx, page, master: dict, config: dict, stats: dict) -> None:
    known = {p.get("ml_id") for p in master["products"] if p.get("ml_id")}
    for cat in config.get("categories", []):
        slug = cat["ml_query"].replace(" ", "-")
        try:
            goto(page, f"https://lista.mercadolivre.com.br/{slug}", 2000)
        except BlockedError:
            raise
        except Exception as exc:  # noqa: BLE001
            log(f"[AVISO] busca {cat['name']}: {exc}")
            continue
        hrefs = []
        for a in page.locator("a.poly-component__title, a.ui-search-link").all()[:20]:
            h = a.get_attribute("href") or ""
            if "click1." in h or not ml_id_from(h):
                continue
            hrefs.append(clean_url(h))
        added = 0
        for href in hrefs:
            if added >= NEW_PER_CATEGORY:
                break
            mid = ml_id_from(href)
            if mid in known:
                continue
            pause()
            try:
                info = read_offer(page, href)
            except BlockedError:
                raise
            except Exception as exc:  # noqa: BLE001
                log(f"   erro lendo {href}: {exc}")
                continue
            info.pop("_raw", None)
            if not info["available"] or not info["title"]:
                continue
            link = generate_meli_la(ctx, info["final_url"])
            if not link:
                continue
            ok, _ = validate_meli_la(ctx, link, info["ml_id"])
            if not ok:
                continue
            title = info["title"]
            low = title.lower()
            stamp = iso(now_utc())
            pid = f"{cat['id']}-{re.sub(r'[^a-z0-9]+', '-', low)[:48].strip('-')}"
            master["products"].append({
                "id": pid,
                "brand": title.split()[0],
                "model": title,
                "title": title,
                "category": cat["id"],
                "category_label": cat["name"],
                "price": info["price"],
                "original_price": info["original_price"],
                "installment": info["installment"],
                "pix_price": info["pix_price"],
                "rating": info["rating"] or 0,
                "reviews": info["reviews"] or 0,
                "sold": info["sold"],
                "free_shipping": info["free_shipping"],
                "warranty": "Conforme anúncio",
                "affiliate_url": link,
                "source_url": info["final_url"],
                "ml_id": info["ml_id"],
                "voltage": "220V" if "220v" in low else ("127V" if ("127v" in low or "110v" in low) else ("Bivolt" if "bivolt" in low else "")),
                "procel": "",
                "consumo": "",
                "highlights": [],
                "specs": [["Categoria", cat["name"]]],
                "description": f"{title}. Preço e disponibilidade conferidos diretamente no anúncio do Mercado Livre.",
                "images": info["images"],
                "image": info["images"][0] if info["images"] else "",
                "available": True,
                "price_checked_at": stamp,
                "link_validated_at": stamp,
                "updated_at": stamp,
                "status": "ok",
            })
            known.add(mid)
            added += 1
            stats["novos"] += 1
            log(f"[NOVO] {title[:60]} {fmt_brl(info['price'])} -> {link}")


def git(*args: str) -> subprocess.CompletedProcess:
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    log(f"git {' '.join(args[:3])}: rc={r.returncode} {(r.stdout + r.stderr).strip()[:300]}")
    return r


def publish_git(today: str) -> bool:
    if git("pull", "--rebase", "--autostash", "origin", "main").returncode != 0:
        git("rebase", "--abort")
        return False
    git("add", "-A", "data", "produto", "ofertas", "melhores", "comparar", "blog",
        "blog.html", "cupons.html", "cidades.html", "comparar.html", "sitemap.xml",
        "sitemap-1.xml", "sitemap-2.xml", "sitemap-3.xml")
    if git("diff", "--cached", "--quiet").returncode == 0:
        log("Nada novo para publicar.")
        return True
    if git("commit", "-m", f"Atualizacao diaria verificada ({today})").returncode != 0:
        return False
    return git("push", "origin", "main").returncode == 0


def write_status(status: dict) -> None:
    save_json(STATUS_PATH, status)


def run_daily(headless: bool, push: bool, visible: bool = False) -> int:
    started = now_utc()
    today = datetime.now().strftime("%Y-%m-%d")
    stats = {"inicio": iso(started), "precos": 0, "links": 0, "novos": 0, "revisar": [], "sem_link": [],
             "publicados": 0, "push": None, "erro": None, "codigo": 0}
    config = load_json(CONFIG_PATH, {})
    master = init_master()
    history = load_json(HISTORY_PATH, {})
    code = 0
    try:
        with sync_playwright() as pw:
            ctx = launch_browser(pw, headless=headless, offscreen=not (headless or visible))
            page = ctx.new_page()
            for prod in master["products"]:
                try:
                    update_product(ctx, page, prod, stats)
                except BlockedError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    log(f"[ERRO] {prod['id']}: {exc}")
                    stats["revisar"].append(prod["id"])
                save_json(MASTER_PATH, master)  # salva a cada produto
                pause(2, 4)
            if stats["links"] > 0 or any(link_ok(p) for p in master["products"]):
                discover(ctx, page, master, config, stats)
            ctx.close()
    except BlockedError as exc:
        stats["erro"] = str(exc)
        code = 2
        log(f"[BLOQUEIO] {exc}")
    except Exception as exc:  # noqa: BLE001
        stats["erro"] = f"{exc}\n{traceback.format_exc()[-1500:]}"
        code = 1
        log(f"[ERRO GERAL] {exc}")

    apply_history(master, history)
    save_json(HISTORY_PATH, history)
    save_json(MASTER_PATH, master)
    n = publish_catalog(master)
    stats["publicados"] = n
    log(f"Produtos publicados no site (preco < {FRESH_HOURS}h e meli.la validado): {n} de {len(master['products'])}")

    if n == 0:
        stats["erro"] = (stats["erro"] or "") + " | nenhum produto verificado; site NAO foi publicado"
        code = code or 4
    else:
        subprocess.run([sys.executable, str(ROOT / "scripts" / "generate_daily_blog.py")], cwd=ROOT, check=False)
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_seo.py")], cwd=ROOT)
        if r.returncode != 0:
            stats["erro"] = (stats["erro"] or "") + " | build_seo falhou"
            code = code or 1
        elif push:
            ok = publish_git(today)
            stats["push"] = ok
            if not ok:
                code = code or 3

    stats["fim"] = iso(now_utc())
    stats["codigo"] = code
    write_status(stats)
    log(f"Fim. codigo={code} precos={stats['precos']} links={stats['links']} novos={stats['novos']} "
        f"revisar={len(stats['revisar'])} sem_link={len(stats['sem_link'])}")
    return code


def run_setup() -> None:
    with sync_playwright() as pw:
        ctx = launch_browser(pw, headless=False)
        page = ctx.new_page()
        page.goto(LINKBUILDER_URLS[0])
        print("\n=== LOGIN UNICO ===")
        print("1. Entre na sua conta de afiliado do Mercado Livre na janela que abriu.")
        print("2. Confira que o Gerador de Links aparece.")
        input("3. Pressione ENTER aqui para salvar a sessao...")
        ctx.close()
    print("Sessao salva em", PROFILE_DIR)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--setup", action="store_true")
    ap.add_argument("--visible", action="store_true")
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--probe")
    ap.add_argument("--probe-link")
    a = ap.parse_args()
    if a.setup:
        run_setup()
        sys.exit(0)
    if a.probe:
        run_probe(a.probe, False)
        sys.exit(0)
    if a.probe_link:
        run_probe(a.probe_link, True)
        sys.exit(0)
    sys.exit(run_daily(headless=a.headless and not a.visible, push=not a.no_push, visible=a.visible))
