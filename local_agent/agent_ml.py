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
SELF_PATH = Path(__file__).resolve()
SELF_SRC = SELF_PATH.read_bytes()  # versao que esta rodando; o PC e a fonte da verdade do agente
DATA_DIR = ROOT / "data"
CATALOG_PATH = DATA_DIR / "catalog.json"            # o que o site le
MASTER_PATH = DATA_DIR / "catalogo_mestre.json"      # interno, tudo que monitoramos
HISTORY_PATH = DATA_DIR / "historico_precos.json"
CONFIG_PATH = DATA_DIR / "config.json"
STATUS_PATH = ROOT / "logs" / "ultimo_status.json"
PROBE_DIR = ROOT / "logs" / "probe"
PROFILE_DIR = Path(__file__).resolve().parent / "ml_profile"

HUB_URL = "https://www.mercadolivre.com.br/afiliados/hub"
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
MLB_RE = re.compile(r"MLBU?-?(\d{6,})", re.I)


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
    subtitle_moneys: subt ? [...subt.querySelectorAll('.andes-money-amount')].map(money).filter(Boolean) : [],
    has_buy: !!([...document.querySelectorAll('button, a, input[type=submit]')].find(b => /comprar agora|adicionar ao carrinho/i.test(b.innerText || b.value || ''))),
    main_msg: txt(q('.ui-pdp-container__row--message') || q('.ui-pdp-message') || q('.ui-pdp-stock-information')).slice(0, 300),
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

    msg = (raw.get("main_msg") or "").lower() + " " + low[:1500]
    strong = any(k in msg for k in (
        "anúncio pausado", "este produto está indisponível", "publicação pausada",
        "publicação finalizada", "estoque esgotado",
    )) or str(ld.get("availability", "")).lower().endswith("outofstock")
    unavailable = strong and not raw.get("has_buy")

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
    vals = [v for v in (brl(x) for x in raw.get("subtitle_moneys") or []) if v]
    inst_val = min(vals) if vals else None  # valor da parcela e o menor valor da linha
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


FEATURED_JS = r"""
() => {
  const as = [...document.querySelectorAll('a')];
  const go = as.find(a => /ir para produto/i.test(a.innerText || ''));
  if (go) return go.href;
  const p = as.find(a => /\/p\/MLB|\/MLB-?\d|\/up\/MLBU/.test(a.href) && !/c_category_id/.test(a.href));
  return p ? p.href : null;
}
"""


def social_featured(page) -> str | None:
    """Na pagina do perfil social do afiliado (destino oficial do meli.la), devolve o produto em destaque."""
    for _ in range(8):
        href = page.evaluate(FEATURED_JS)
        if href:
            return clean_url(href)
        page.wait_for_timeout(700)
    return None


def is_affiliate_social(url: str) -> bool:
    return f"/social/{MATT_WORD}" in url and "ref=" in url


def validate_meli_la(ctx, link: str, expected_ml_id: str | None) -> tuple[bool, str]:
    """Abre o meli.la. Destino valido: perfil social do afiliado (com ref) destacando o mesmo
    produto, ou a pagina do proprio anuncio. Cair em /lists ou em outro produto e invalido."""
    page = ctx.new_page()
    try:
        page.goto(link, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(2500)
        check_blocked(page)
        final = page.url
        if is_affiliate_social(final):
            feat = social_featured(page) or ""
            ok = bool(feat) and (not expected_ml_id or expected_ml_id in feat)
            return ok, feat or final
        if "/social/" in final:
            return False, final
        if expected_ml_id and expected_ml_id not in final:
            return False, final
        return bool(ml_id_from(final)), final
    finally:
        page.close()



# ------------------------------------------------------------- Hub de Afiliados

HUB_CATEGORIES = [
    ("MLB5726", "Eletrodomésticos"),
    ("MLB1000", "Eletrônicos, Áudio e Vídeo"),
    ("MLB1051", "Celulares e Telefones"),
    ("MLB1648", "Informática"),
]
HUB_MAX_PER_CATEGORY = 1000   # trava de seguranca; para antes se o Hub acabar
EXTRA_SITE_CATEGORIES = {
    "eletroportateis": ("Eletroportáteis", "Airfryers, cafeteiras, micro-ondas, aspiradores e mais"),
    "eletronicos": ("Eletrônicos", "Eletrônicos, áudio e vídeo"),
    "acessorios": ("Acessórios", "Acessórios para celular e eletrônicos"),
    "informatica": ("Informática", "Monitores, periféricos, impressoras e componentes"),
}
SITE_LABELS = {
    "geladeiras": "Geladeiras", "fogoes": "Fogões", "tvs": "Smart TVs", "celulares": "Celulares",
    "notebooks": "Notebooks", "lavadouras": "Lavadoras", "ar-condicionado": "Ar Condicionado",
    "som-audio": "Som e Áudio", **{k: v[0] for k, v in EXTRA_SITE_CATEGORIES.items()},
}


BRANDS = ["electrolux", "brastemp", "consul", "samsung", "lg", "philco", "midea", "mondial", "britânia", "britania",
          "arno", "wap", "oster", "philips walita", "philips", "walita", "panasonic", "sony", "tcl", "jbl", "xiaomi",
          "motorola", "apple", "dell", "lenovo", "acer", "asus", "hp", "positivo", "multilaser", "cadence",
          "black+decker", "gree", "springer", "elgin", "agratto", "tramontina", "fischer", "esmaltec", "continental",
          "atlas", "suggar", "ventisol", "taiff", "aoc", "epson", "canon", "logitech", "redragon", "kingston",
          "sandisk", "intelbras", "realme", "infinix", "honor", "huawei", "nintendo", "microsoft", "hisense",
          "toshiba", "semp", "electrolux", "imbera", "venax", "colormaq", "eos", "cuisinart", "kitchenaid", "nespresso",
          "dolce gusto", "three", "tp-link", "lenoxx", "philco", "aiwa", "pioneer", "edifier", "anker", "baseus"]


def guess_brand(title: str) -> str:
    low = " " + re.sub(r"[^a-z0-9à-ú+ ]", " ", title.lower()) + " "
    for b in BRANDS:
        if f" {b} " in low:
            return b.title() if b not in ("lg", "hp", "jbl", "tcl", "aoc", "wap", "eos", "tp-link") else b.upper()
    return title.split()[0].title()


def classify(hub_cat: str, title: str) -> str:
    t = title.lower()
    has = lambda *ws: any(w in t for w in ws)  # noqa: E731
    if hub_cat == "MLB5726":
        if has("geladeira", "refrigerador", "freezer"):
            return "geladeiras"
        if has("fogão", "fogao", "cooktop"):
            return "fogoes"
        if has("lavadora", "máquina de lavar", "maquina de lavar", "lava e seca", "lava-seca", "tanquinho", "secadora de roupa"):
            return "lavadouras"
        if has("ar condicionado", "ar-condicionado", "split"):
            return "ar-condicionado"
        return "eletroportateis"
    if hub_cat == "MLB1000":
        if has("smart tv", "televis", " tv "," tv,") or t.startswith("tv ") or t.startswith("smart tv"):
            return "tvs"
        if has("soundbar", "caixa de som", "fone", "headphone", "headset", "home theater", "earbuds", "som "):
            return "som-audio"
        return "eletronicos"
    if hub_cat == "MLB1051":
        if has("smartphone", "celular", "iphone", "galaxy", "redmi", "poco ", "motorola moto"):
            if not has("capa", "capinha", "película", "pelicula", "carregador", "cabo", "suporte"):
                return "celulares"
        return "acessorios"
    if hub_cat == "MLB1648":
        if has("notebook", "macbook", "laptop", "chromebook"):
            return "notebooks"
        return "informatica"
    return "eletronicos"


def hub_session(page) -> dict:
    """Abre o Hub e pega os cabecalhos (inclui x-csrf-token) que a propria pagina usa."""
    hdrs: dict = {}

    def on_req(r):
        if "affiliate-program/api/hub/search" in r.url and not hdrs:
            hdrs.update({k: v for k, v in r.headers.items() if k.lower().startswith("x-")})

    page.on("request", on_req)
    goto(page, HUB_URL, 4000)
    for _ in range(8):
        if hdrs:
            break
        page.mouse.wheel(0, 3000)
        page.wait_for_timeout(1200)
    page.remove_listener("request", on_req)
    if "x-csrf-token" not in {k.lower() for k in hdrs}:
        raise BlockedError("Nao consegui a sessao do Hub de Afiliados (talvez precise logar de novo).")
    return hdrs


def hub_post(page, hdrs: dict, path: str, body: dict) -> dict:
    res = page.evaluate("""async ([path, body, hdrs]) => {
        const r = await fetch(path, {method: 'POST', credentials: 'include',
            headers: Object.assign({'content-type': 'application/json'}, hdrs), body: JSON.stringify(body)});
        const txt = await r.text();
        try { return {status: r.status, json: JSON.parse(txt)}; } catch (e) { return {status: r.status, text: txt.slice(0, 500)}; }
    }""", [path, body, hdrs])
    if res.get("status") in (401, 403):
        raise BlockedError(f"Hub respondeu {res.get('status')} (sessao expirada?)")
    return res


def _render(tpl: dict) -> str:
    text = tpl.get("text", "")
    for v in tpl.get("values", []):
        if v.get("type") == "price":
            rep = fmt_brl(float(v["price"]["value"]))
        elif v.get("type") == "label":
            rep = v.get("label", {}).get("text", "")
        else:
            rep = ""
        text = text.replace("{" + v.get("key", "") + "}", rep)
    return re.sub(r"\s+", " ", text).strip()


def parse_card(card: dict, hub_cat: str) -> dict | None:
    md = card.get("metadata", {})
    comps = {c.get("type"): c for c in card.get("components", [])}
    title = (comps.get("title", {}).get("title", {}) or {}).get("text", "").strip()
    price_c = (comps.get("price", {}) or {}).get("price", {}) or {}
    cur = (price_c.get("current_price") or {}).get("value")
    if not title or not cur or not md.get("id") or not md.get("url"):
        return None
    prev = (price_c.get("previous_price") or {}).get("value")
    inst = ""
    if price_c.get("installments"):
        inst = re.sub(r"^ou\s+", "", _render(price_c["installments"]))
    rating, sold = None, ""
    rv = comps.get("review_compacted", {}).get("review_compacted", {})
    for v in rv.get("values", []):
        txt = (v.get("label") or {}).get("text", "")
        if re.fullmatch(r"\d(\.\d)?", txt):
            rating = float(txt)
        elif "vendid" in txt:
            sold = txt.replace("|", "").strip()
    commission = ""
    chip = comps.get("chip", {}).get("chip", {})
    if chip:
        raw_c = (chip.get("label") or {}).get("text") or (chip.get("pill") or {}).get("text", "")
        mc = re.search(r"\d+(?:[.,]\d+)?%", raw_c or "")
        commission = mc.group(0) if mc else ""
    pics = (card.get("pictures") or {}).get("pictures") or []
    image = f"https://http2.mlstatic.com/D_NQ_NP_{pics[0]['id']}-O.webp" if pics else ""
    shipping = json.dumps(card.get("components", []), ensure_ascii=False).lower()
    url = "https://" + md["url"]
    low = title.lower()
    return {
        "item_id": md["id"],
        "product_id": md.get("product_id") or md.get("user_product_id") or md["id"],
        "extra_commission": md.get("extra_commission", "false"),
        "url": url,
        "url_raw": md["url"],
        "title": title,
        "category": classify(hub_cat, title),
        "price": round(float(cur), 2),
        "original_price": round(float(prev), 2) if prev and float(prev) > float(cur) else round(float(cur), 2),
        "pix_price": round(float(cur), 2),
        "installment": inst,
        "rating": rating,
        "sold": sold,
        "commission": commission,
        "free_shipping": "frete grátis" in shipping or "chegará grátis" in shipping,
        "image": image,
        "voltage": "220V" if "220v" in low else ("127V" if ("127v" in low or "110v" in low) else ("Bivolt" if "bivolt" in low else "")),
    }


def hub_create_link(page, hdrs: dict, c: dict) -> str | None:
    body = {"itemId": c["item_id"], "type": "item", "extraCommission": str(c["extra_commission"]).lower(),
            "itemAddToList": c["item_id"], "tag": MATT_WORD, "urls": [c["url_raw"]]}
    res = hub_post(page, hdrs, "/affiliate-program/api/v2/affiliates/createLink", body)
    for u in ((res.get("json") or {}).get("urls") or []):
        short = u.get("short_url") or ""
        if MELI_RE.match(short):
            return short
    log(f"   createLink sem meli.la para {c['item_id']}: {str(res)[:200]}")
    return None


def hub_sync(page, master: dict, stats: dict) -> dict:
    """Le as categorias do Hub e atualiza/cria produtos com preco e meli.la do proprio Hub."""
    hdrs = hub_session(page)
    by_item = {p.get("ml_item_id"): p for p in master["products"] if p.get("ml_item_id")}
    manual_ids = {p.get("ml_id") for p in master["products"] if p.get("origin") != "hub" and p.get("ml_id")}
    now = iso(now_utc())
    for hub_cat, hub_name in HUB_CATEGORIES:
        offset, seen = 0, 0
        while seen < HUB_MAX_PER_CATEGORY:
            res = hub_post(page, hdrs, "/affiliate-program/api/hub/search?is_affiliate=true&device=desktop",
                           {"search": "", "sort": "relevance", "filters": [{"id": "category", "value": hub_cat}], "offset": offset})
            j = res.get("json") or {}
            cards = (j.get("polycard_client_model") or {}).get("polycards") or []
            if not cards:
                break
            for raw in cards:
                c = parse_card(raw, hub_cat)
                seen += 1
                if not c:
                    continue
                if ml_id_from(c["product_id"]) in manual_ids or ml_id_from(c["item_id"]) in manual_ids:
                    continue  # ja existe como produto do catalogo original
                prod = by_item.get(c["item_id"])
                if prod is None:
                    slug = re.sub(r"[^a-z0-9]+", "-", c["title"].lower()).strip("-")[:48].strip("-")
                    prod = {
                        "id": f"{c['category']}-{slug}-{c['item_id'][-5:]}".lower(),
                        "origin": "hub", "ml_item_id": c["item_id"], "ml_id": ml_id_from(c["product_id"]),
                        "brand": guess_brand(c["title"]), "model": c["title"], "title": c["title"],
                        "warranty": "Conforme anúncio", "procel": "", "consumo": "", "highlights": [],
                        "specs": [["Categoria", SITE_LABELS.get(c["category"], c["category"])]],
                        "description": f"{c['title']}. Preço e condições conferidos no Mercado Livre.",
                        "reviews": 0, "affiliate_url": "", "link_validated_at": None,
                    }
                    master["products"].append(prod)
                    by_item[c["item_id"]] = prod
                    stats["novos"] += 1
                prod.update({
                    "category": c["category"], "category_label": SITE_LABELS.get(c["category"], c["category"]),
                    "price": c["price"], "original_price": c["original_price"], "pix_price": c["pix_price"],
                    "installment": c["installment"], "rating": c["rating"] or prod.get("rating") or 0,
                    "sold": c["sold"], "free_shipping": c["free_shipping"], "commission": c["commission"],
                    "source_url": clean_url(c["url"]), "voltage": c["voltage"] or prod.get("voltage", ""),
                    "image": prod.get("image") or c["image"], "images": prod.get("images") or ([c["image"]] if c["image"] else []),
                    "available": True, "price_checked_at": now, "updated_at": now, "hub_category": hub_cat,
                })
                if not link_ok(prod):
                    link = hub_create_link(page, hdrs, c)
                    if link:
                        prod["affiliate_url"] = link
                        prod["link_validated_at"] = iso(now_utc())  # criado pelo proprio ML para este item
                        stats["links"] += 1
                    else:
                        stats["sem_link"].append(prod["id"])
                    time.sleep(random.uniform(1.0, 2.0))
                prod["status"] = "ok" if link_ok(prod) else "sem meli.la"
                stats["precos"] += 1
                stats.setdefault("_vistos", set()).add(prod["id"])
            nxt = j.get("next_offset")
            if not nxt or nxt <= offset:
                break
            offset = nxt
            save_json(MASTER_PATH, master)
            time.sleep(random.uniform(1.0, 2.0))
        log(f"[HUB] {hub_name}: {seen} cards lidos")
    # produtos que sairam da vitrine sao conferidos depois em hub_verify (busca do Hub)
    return hdrs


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
        if is_affiliate_social(page.url):
            feat = social_featured(page)
            if feat and is_listing_url(feat):
                return feat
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


def run_probe_hub() -> None:
    """Abre o Hub de Afiliados, rola a pagina e salva links, botoes e HTML para analise."""
    with sync_playwright() as pw:
        ctx = launch_browser(pw, headless=False)
        page = ctx.new_page()
        captured = []
        page.on("response", lambda r: captured.append({"url": r.url[:300], "status": r.status,
                                                        "type": r.headers.get("content-type", "")[:60]})
                if ("json" in r.headers.get("content-type", "")) else None)
        goto(page, HUB_URL, 4000)
        for _ in range(12):
            page.mouse.wheel(0, 1600)
            page.wait_for_timeout(900)
        info = page.evaluate("""() => ({
            url: location.href, title: document.title,
            headings: [...document.querySelectorAll('h1,h2,h3,[role=tab]')].map(e => e.innerText.trim()).filter(Boolean).slice(0, 80),
            links: [...document.querySelectorAll('a')].map(a => [a.innerText.trim().slice(0, 90), a.href]).slice(0, 400),
            buttons: [...document.querySelectorAll('button')].map(b => b.innerText.trim().slice(0, 60)).filter(Boolean).slice(0, 200),
            text: document.body.innerText.slice(0, 8000)
        })""")
        info["json_requests"] = captured[:200]
        PROBE_DIR.mkdir(parents=True, exist_ok=True)
        save_json(PROBE_DIR / "hub.json", info)
        dump(page, "hub")
        log("Hub salvo em logs/probe/hub.json")
        ctx.close()


def run_probe_hub_cat(cat_name: str) -> None:
    """Testa o filtro de categoria do Hub e o botao Compartilhar, salvando o que acontece."""
    with sync_playwright() as pw:
        ctx = launch_browser(pw, headless=False)
        page = ctx.new_page()
        reqs = []

        def on_req(r):
            if "affiliate-program/api" in r.url:
                reqs.append({"url": r.url, "method": r.method, "post": (r.post_data or "")[:2000]})

        def on_resp(r):
            if "affiliate-program/api" in r.url:
                try:
                    body = r.text()
                except Exception:  # noqa: BLE001
                    body = ""
                reqs.append({"resp": r.url, "status": r.status, "body": body[:6000]})

        page.on("request", on_req)
        page.on("response", on_resp)
        goto(page, HUB_URL, 4000)
        out = {"steps": []}
        try:
            page.get_by_role("button", name=re.compile(r"^Categorias", re.I)).last.click(timeout=8000)
            page.wait_for_timeout(1500)
            dump(page, "hub_menu")
            out["menu_options"] = page.evaluate("""() => [...document.querySelectorAll('[role=option],[role=menuitem],[role=checkbox],label,li')]
                .filter(e => e.offsetParent && e.getBoundingClientRect().top > 300).map(e => (e.innerText||'').trim()).filter(Boolean).slice(0,60)""")
            opt = page.get_by_role("option", name=re.compile("^" + re.escape(cat_name), re.I))
            if opt.count() == 0:
                opt = page.locator("label, li, [role=checkbox]").filter(has_text=re.compile("^" + re.escape(cat_name), re.I))
            opt.first.click(timeout=8000)
            page.wait_for_timeout(1500)
            for nm in (r"^Aplicar", r"^Filtrar", r"^Ver resultados"):
                b = page.get_by_role("button", name=re.compile(nm, re.I))
                if b.count():
                    b.first.click()
                    break
            page.wait_for_timeout(3000)
            out["steps"].append("categoria clicada")
        except Exception as exc:  # noqa: BLE001
            out["steps"].append(f"erro filtro: {exc}")
        out["url_after"] = page.url
        last = 0
        for i in range(25):
            page.mouse.wheel(0, 2500)
            page.wait_for_timeout(1200)
            n = page.locator("a[href*='/p/MLB'], a[href*='/up/MLBU'], a[href*='MLB-']").count()
            if n == last and i > 3:
                break
            last = n
        out["cards_links"] = last
        out["cards_sample"] = page.evaluate("""() => [...document.querySelectorAll('.poly-card, [class*=polycard], [class*=poly-card]')].slice(0,4).map(c => c.innerText.slice(0,400))""")
        try:
            cap = _attach_capture(page)
            page.get_by_text(re.compile(r"^Compartilhar$", re.I)).first.click(timeout=8000)
            page.wait_for_timeout(4000)
            out["share_meli"] = _scan_meli(page, cap)
            dump(page, "hub_share")
        except Exception as exc:  # noqa: BLE001
            out["steps"].append(f"erro compartilhar: {exc}")
        out["requests"] = reqs[:60]
        save_json(PROBE_DIR / "hub_cat.json", out)
        log(f"Hub categoria: {last} links; meli.la={out.get('share_meli')}")
        ctx.close()


def run_probe_hub_api() -> None:
    """Descobre o formato do filtro de categoria da busca do Hub e salva um card completo."""
    with sync_playwright() as pw:
        ctx = launch_browser(pw, headless=False)
        page = ctx.new_page()
        hdrs = {}

        def on_req(r):
            if "hub/search" in r.url and not hdrs:
                hdrs.update({k: v for k, v in r.headers.items() if k.lower() not in ("cookie", "content-length")})

        page.on("request", on_req)
        goto(page, HUB_URL, 4000)
        for _ in range(4):
            page.mouse.wheel(0, 3000)
            page.wait_for_timeout(1200)
        cands = {
            "nenhum": [],
            "A_values_str": [{"id": "category", "values": ["MLB5726"]}],
            "B_value": [{"id": "category", "value": "MLB5726"}],
            "C_values_obj": [{"id": "category", "values": [{"id": "MLB5726"}]}],
            "D_category_id": [{"id": "category_id", "values": ["MLB5726"]}],
            "E_key_value": [{"key": "category", "value": "MLB5726"}],
        }
        out = {"headers": hdrs, "results": {}}
        for name, flt in cands.items():
            res = page.evaluate("""async ([flt, hdrs]) => {
                const r = await fetch('/affiliate-program/api/hub/search?is_affiliate=true&device=desktop', {
                    method: 'POST', credentials: 'include',
                    headers: Object.assign({'content-type': 'application/json'}, hdrs),
                    body: JSON.stringify({search: '', sort: 'relevance', filters: flt, offset: 0})});
                const txt = await r.text();
                let j = null; try { j = JSON.parse(txt); } catch (e) {}
                const cards = j && j.polycard_client_model ? j.polycard_client_model.polycards : [];
                const titles = (cards || []).map(c => ((c.components || []).find(x => x.type === 'title') || {}).title?.text || '');
                return {status: r.status, n: (cards || []).length, titles: titles.slice(0, 6),
                        keys: j ? Object.keys(j) : [], sample: cards && cards[0] ? cards[0] : txt.slice(0, 800),
                        paging: j ? (j.paging || j.polycard_client_model?.paging || null) : null};
            }""", [flt, {k: v for k, v in hdrs.items() if k.lower().startswith("x-")}])
            out["results"][name] = res
            page.wait_for_timeout(1500)
        save_json(PROBE_DIR / "hub_api.json", out)
        log("hub_api.json salvo")
        ctx.close()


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



# ------------------------------------------------------------- sincronia com o site (sem perder nada)

VOLATILE = {"price", "original_price", "pix_price", "installment", "price_checked_at", "link_validated_at",
            "price_history", "avg_price_30d", "min_price_30d", "drop_vs_avg_pct", "is_lowest_30d",
            "available", "updated_at", "status", "sold", "rating", "reviews", "commission", "free_shipping"}
CONFLICT_RE = re.compile(r"^(<<<<<<<|=======|>>>>>>>)", re.M)


def catalog_text_ok(raw: str) -> dict | None:
    if not raw or CONFLICT_RE.search(raw):
        return None
    try:
        data = json.loads(raw)
    except Exception:  # noqa: BLE001
        return None
    if isinstance(data, dict) and isinstance(data.get("products"), list) and isinstance(data.get("categories"), list):
        return data
    return None


def git_sync_hard() -> bool:
    """Deixa a pasta do PC exatamente igual ao GitHub antes de gerar qualquer coisa.
    Assim o que a outra IA (ou voce) mudou no site entra primeiro e nunca vira conflito."""
    if git("fetch", "origin", "main").returncode != 0:
        return False
    git("rebase", "--abort")
    git("merge", "--abort")
    git("stash", "clear")
    if git("reset", "--hard", "origin/main").returncode != 0:
        return False
    git("clean", "-fdq", "--", "data", "produto", "ofertas", "melhores", "comparar", "blog")
    if SELF_PATH.read_bytes() != SELF_SRC:
        SELF_PATH.write_bytes(SELF_SRC)  # o reset nao pode desfazer a versao do agente que esta no PC
        log("   agente local mais novo que o do GitHub; sera publicado junto")
    return True


def load_site_catalog() -> dict:
    """Le o catalog.json do site. Se estiver quebrado, usa a ultima versao valida do historico do git."""
    raw = CATALOG_PATH.read_text(encoding="utf-8") if CATALOG_PATH.exists() else ""
    data = catalog_text_ok(raw)
    if data:
        return data
    log("[AVISO] catalog.json do site esta quebrado; procurando a ultima versao valida no historico")
    revs = git("log", "--format=%H", "-40", "--", "data/catalog.json").stdout.split()
    for rev in revs:
        r = subprocess.run(["git", "show", f"{rev}:data/catalog.json"], cwd=ROOT, capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        data = catalog_text_ok(r.stdout)
        if data:
            log(f"   usando catalog.json do commit {rev[:9]} ({len(data['products'])} produtos)")
            return data
    return {"products": [], "categories": []}


def import_site_products(master: dict, site: dict, stats: dict) -> None:
    """Tudo que existe no site e o agente nao conhece vira produto 'manual' e e preservado.
    Campos descritivos editados no site (fotos, textos, specs) sempre prevalecem."""
    by_id = {p["id"]: p for p in master["products"]}
    for sp in site.get("products", []):
        mp = by_id.get(sp.get("id"))
        if mp is None:
            q = dict(sp)
            q["origin"] = "manual"
            q.setdefault("price_checked_at", sp.get("price_checked_at") or sp.get("updated_at"))
            if MELI_RE.match(q.get("affiliate_url") or ""):
                q.setdefault("link_validated_at", sp.get("link_validated_at") or iso(now_utc()))
            master["products"].append(q)
            by_id[q["id"]] = q
            stats["importados"] = stats.get("importados", 0) + 1
            continue
        for k, v in sp.items():
            if k not in VOLATILE and v not in (None, "", [], {}):
                mp[k] = v
        if mp.get("origin") != "hub":
            mp["origin"] = "manual"
    known = {c["id"] for c in master.get("categories", [])}
    for c in site.get("categories", []):
        if c.get("id") not in known:
            master.setdefault("categories", []).append(dict(c))
            known.add(c["id"])
        else:
            for mc in master["categories"]:
                if mc["id"] == c["id"]:
                    mc.update({k: v for k, v in c.items() if k != "count"})


def hub_verify(page, hdrs: dict, master: dict, stats: dict, limit: int = 450) -> None:
    """Confere pela BUSCA do Hub (sem abrir pagina de produto, sem captcha) os produtos manuais
    e os do Hub que sairam da vitrine hoje. Atualiza preco e cria meli.la se faltar."""
    vistos = stats.get("_vistos", set())
    alvo = [p for p in master["products"]
            if p["id"] not in vistos and not p.get("bloqueado")
            and (p.get("origin") != "hub" or p.get("available"))]
    alvo.sort(key=lambda p: p.get("price_checked_at") or "")
    for prod in alvo[:limit]:
        q = re.sub(r"\s+", " ", (prod.get("model") or prod.get("title") or ""))[:70]
        if len(q) < 4:
            continue
        try:
            res = hub_post(page, hdrs, "/affiliate-program/api/hub/search?is_affiliate=true&device=desktop",
                           {"search": q, "sort": "relevance", "filters": [], "offset": 0})
        except BlockedError:
            raise
        except Exception as exc:  # noqa: BLE001
            log(f"   busca no Hub falhou para {prod['id']}: {exc}")
            continue
        cards = ((res.get("json") or {}).get("polycard_client_model") or {}).get("polycards") or []
        want_ids = {x for x in (prod.get("ml_item_id"), ml_id_from(prod.get("ml_item_id") or ""), prod.get("ml_id"),
                                ml_id_from(prod.get("source_url") or "")) if x}
        brand = norm(prod.get("brand", ""))
        toks = [norm(x) for x in re.split(r"\s+", prod.get("model") or "") if len(norm(x)) >= 3][:4]
        match = None
        for raw in cards:
            c = parse_card(raw, prod.get("hub_category") or "")
            if not c:
                continue
            ids = {c["item_id"], ml_id_from(c["item_id"]), ml_id_from(c["product_id"])}
            if want_ids & ids or norm(c["title"]) == norm(prod.get("title", "")):
                match = c
                break
            nt = norm(c["title"])
            if prod.get("origin") != "hub" and brand and brand in nt and toks and all(x in nt for x in toks):
                match = match or c
        if not match:
            stats["nao_confirmados"] = stats.get("nao_confirmados", 0) + 1
            time.sleep(random.uniform(0.6, 1.2))
            continue
        now = iso(now_utc())
        prod.update({"price": match["price"], "original_price": match["original_price"], "pix_price": match["pix_price"],
                     "installment": match["installment"], "free_shipping": match["free_shipping"],
                     "available": True, "price_checked_at": now, "updated_at": now})
        if match["rating"]:
            prod["rating"] = match["rating"]
        if match["commission"]:
            prod["commission"] = match["commission"]
        prod.setdefault("ml_item_id", match["item_id"])
        if not link_ok(prod):
            link = hub_create_link(page, hdrs, match)
            if link:
                prod["affiliate_url"] = link
                prod["link_validated_at"] = iso(now_utc())
                stats["links"] += 1
        stats["confirmados_busca"] = stats.get("confirmados_busca", 0) + 1
        time.sleep(random.uniform(0.8, 1.6))


def validate_site_files(prev_count: int) -> str | None:
    """Ultima barreira antes do commit. Devolve o motivo se algo estiver errado."""
    raw = CATALOG_PATH.read_text(encoding="utf-8")
    data = catalog_text_ok(raw)
    if not data:
        return "catalog.json invalido ou com marcador de conflito"
    n = len(data["products"])
    if n == 0:
        return "catalog.json sem produtos"
    if prev_count and n < prev_count * 0.6:
        return f"queda grande de produtos ({prev_count} -> {n}); nao publico por seguranca"
    for f in DATA_DIR.glob("*.json"):
        if CONFLICT_RE.search(f.read_text(encoding="utf-8", errors="replace")):
            return f"{f.name} com marcador de conflito"
    return None


def publish_catalog(master: dict) -> int:
    internal = ("status", "ml_title", "hub_category", "origin", "link_validated_at", "ml_item_id", "url_raw")
    published = []
    for p in master["products"]:
        if p.get("bloqueado"):
            continue
        if p.get("origin") == "manual":
            if not (MELI_RE.match(p.get("affiliate_url") or "") and p.get("available", True) is not False):
                continue
        elif not (p.get("available") and is_fresh(p) and link_ok(p)):
            continue
        q = {k: v for k, v in p.items() if k not in internal}
        for k in ("procel", "consumo", "voltage", "warranty", "installment", "sold", "brand", "model", "title",
                  "description", "image", "commission", "category_label"):
            if q.get(k) is None:
                q[k] = ""  # campo vazio de produto editado no site nao pode derrubar o build
        for k in ("highlights", "specs", "images"):
            if not isinstance(q.get(k), list):
                q[k] = []
        for k in ("rating", "reviews", "price", "original_price", "pix_price"):
            if q.get(k) is None:
                q[k] = q.get("price") or 0 if k in ("original_price", "pix_price") else 0
        if len(q.get("price_history") or []) < 2:
            q.pop("price_history", None)  # 1 ponto so nao vira grafico; deixa o catalogo leve
        published.append(q)
    counts: dict[str, int] = {}
    for p in published:
        counts[p["category"]] = counts.get(p["category"], 0) + 1
    cats = []
    known = set()
    for c in master.get("categories", []):
        c = dict(c)
        c["count"] = counts.get(c["id"], 0)
        cats.append(c)
        known.add(c["id"])
    for cid, (name, desc) in EXTRA_SITE_CATEGORIES.items():
        if cid not in known and counts.get(cid):
            cats.append({"id": cid, "name": name, "slug": cid, "icon": "box", "description": desc, "count": counts[cid]})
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
    prod["ml_title"] = info["title"]
    brand = norm(prod.get("brand", ""))
    if brand and info["title"] and brand not in norm(info["title"]):
        prod["status"] = f"revisar: anuncio e de outro produto ({info['title'][:60]})"
        prod["price_checked_at"] = None
        stats["revisar"].append(pid)
        log(f"[REVISAR] {pid}: anuncio nao e da marca {prod.get('brand')}: {info['title'][:70]}")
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


GIT_PATHS = ("data", "produto", "ofertas", "melhores", "comparar", "blog", "blog.html", "cupons.html",
             "cidades.html", "comparar.html", "sitemap.xml", "sitemap-1.xml", "sitemap-2.xml", "sitemap-3.xml",
             "local_agent/agent_ml.py")


def commit_and_push(today: str) -> bool:
    """Commit so do que o agente gera. Se o GitHub mudou no meio, rebase SEM autostash
    (a arvore esta limpa) e confere de novo. Qualquer conflito: aborta e devolve False."""
    git("add", "-A", *GIT_PATHS)
    if git("diff", "--cached", "--quiet").returncode == 0:
        log("Nada novo para publicar.")
        return True
    if git("commit", "-q", "-m", f"Atualizacao diaria verificada ({today})").returncode != 0:
        return False
    for _ in range(3):
        if git("push", "origin", "main").returncode == 0:
            return True
        git("fetch", "origin", "main")
        if git("rebase", "origin/main").returncode != 0:
            git("rebase", "--abort")
            return False
        if validate_site_files(0):
            return False
    return False


def build_site(stats: dict) -> bool:
    subprocess.run([sys.executable, str(ROOT / "scripts" / "generate_daily_blog.py")], cwd=ROOT, check=False)
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_seo.py")], cwd=ROOT)
    if r.returncode != 0:
        stats["erro"] = (stats["erro"] or "") + " | build_seo falhou"
        return False
    return True


def write_status(status: dict) -> None:
    save_json(STATUS_PATH, {k: v for k, v in status.items() if not k.startswith("_")})


def run_daily(headless: bool, push: bool, visible: bool = False) -> int:
    started = now_utc()
    today = datetime.now().strftime("%Y-%m-%d")
    stats = {"inicio": iso(started), "precos": 0, "links": 0, "novos": 0, "revisar": [], "sem_link": [],
             "publicados": 0, "push": None, "erro": None, "codigo": 0}
    code = 0

    # 1. Primeiro fica igual ao GitHub (pega o que a outra IA/voce mudou). Nunca o contrario.
    if push and not git_sync_hard():
        stats.update(erro="nao consegui sincronizar com o GitHub; nada foi alterado", codigo=3, fim=iso(now_utc()))
        write_status(stats)
        log("[ERRO] git fetch/reset falhou")
        return 3

    site = load_site_catalog()
    prev_count = len(site.get("products", []))
    master = init_master()
    for p in master["products"]:
        if str(p.get("status", "")).startswith("revisar: anuncio e de outro"):
            p["bloqueado"] = True  # link antigo leva a outro produto
    import_site_products(master, site, stats)
    history = load_json(HISTORY_PATH, {})

    # 2. Precos e links SO pelo Hub de Afiliados (sem abrir pagina de produto = sem captcha)
    try:
        with sync_playwright() as pw:
            ctx = launch_browser(pw, headless=headless, offscreen=not (headless or visible))
            page = ctx.new_page()
            hdrs = hub_sync(page, master, stats)
            save_json(MASTER_PATH, master)
            hub_verify(page, hdrs, master, stats)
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

    # 3. Gera, valida e publica. Se o GitHub mudar no meio, refaz em cima da versao nova.
    for tentativa in range(2):
        save_json(MASTER_PATH, master)
        save_json(HISTORY_PATH, history)
        n = publish_catalog(master)
        stats["publicados"] = n
        log(f"Produtos no site: {n} (antes {prev_count}); importados do site: {stats.get('importados', 0)}; "
            f"conferidos pela busca do Hub: {stats.get('confirmados_busca', 0)}")
        if not build_site(stats):
            code = code or 1
            break
        motivo = validate_site_files(prev_count)
        if motivo:
            stats["erro"] = (stats["erro"] or "") + f" | NAO publicado: {motivo}"
            log(f"[SEGURANCA] {motivo}")
            if push:
                git_sync_hard()  # descarta o que foi gerado; site continua como estava
            code = code or 4
            break
        if not push:
            break
        ok = commit_and_push(today)
        stats["push"] = ok
        if ok:
            break
        log("[AVISO] GitHub mudou durante a publicacao; refazendo em cima da versao nova")
        if not git_sync_hard():
            code = code or 3
            break
        site = load_site_catalog()
        prev_count = len(site.get("products", []))
        import_site_products(master, site, stats)
    else:
        code = code or 3
    if push and stats["push"] is False:
        code = code or 3

    stats["fim"] = iso(now_utc())
    stats["codigo"] = code
    write_status(stats)
    log(f"Fim. codigo={code} precos={stats['precos']} links={stats['links']} novos={stats['novos']} "
        f"publicados={stats['publicados']}")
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
    ap.add_argument("--probe-hub", action="store_true")
    ap.add_argument("--probe-hub-cat")
    ap.add_argument("--probe-hub-api", action="store_true")
    a = ap.parse_args()
    if a.setup:
        run_setup()
        sys.exit(0)
    if a.probe_hub_api:
        run_probe_hub_api()
        sys.exit(0)
    if a.probe_hub_cat:
        run_probe_hub_cat(a.probe_hub_cat)
        sys.exit(0)
    if a.probe_hub:
        run_probe_hub()
        sys.exit(0)
    if a.probe:
        run_probe(a.probe, False)
        sys.exit(0)
    if a.probe_link:
        run_probe(a.probe_link, True)
        sys.exit(0)
    sys.exit(run_daily(headless=a.headless and not a.visible, push=not a.no_push, visible=a.visible))
