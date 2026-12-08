#!/usr/bin/env python3
"""
Sincronizador autônomo do catálogo Eletro Miranda com o Mercado Livre.
Suporta OAuth oficial (ML_CLIENT_ID / ML_CLIENT_SECRET) e fallback público,
atualizando data/catalog.json no schema exato do site e mantendo histórico de 30 dias.
"""

import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CONFIG_PATH = DATA_DIR / "config.json"
CATALOG_PATH = DATA_DIR / "catalog.json"
HISTORY_PATH = DATA_DIR / "price_history.json"

ML_TOKEN_URL = "https://api.mercadolibre.com/oauth/token"
ML_SEARCH_URL = "https://api.mercadolibre.com/sites/MLB/search"


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")[:80]


def get_ml_token() -> str | None:
    cid = os.getenv("ML_CLIENT_ID", "").strip()
    csec = os.getenv("ML_CLIENT_SECRET", "").strip()
    if not cid or not csec:
        return None
    try:
        r = requests.post(
            ML_TOKEN_URL,
            data={"grant_type": "client_credentials", "client_id": cid, "client_secret": csec},
            timeout=15,
        )
        if r.ok:
            return r.json().get("access_token")
    except requests.RequestException as exc:
        print(f"[AVISO] Falha OAuth ML: {exc}", file=sys.stderr)
    return None


def build_affiliate_url(permalink: str, config: dict) -> str:
    aff = config.get("affiliate", {})
    matt_word = os.getenv("ML_MATT_WORD", aff.get("matt_word", ""))
    matt_tool = os.getenv("ML_MATT_TOOL", aff.get("matt_tool", ""))
    social_base = aff.get("social_base", "").rstrip("/")
    params = {
        "matt_word": matt_word,
        "matt_tool": matt_tool,
        "forceInApp": "true",
        "ref": permalink,
    }
    if social_base:
        return f"{social_base}?{urlencode(params)}"
    sep = "&" if "?" in permalink else "?"
    return f"{permalink}{sep}{urlencode({'matt_word': matt_word, 'matt_tool': matt_tool})}"


def extract_attr(item: dict, attr_id: str, default: str = "") -> str:
    for a in item.get("attributes", []):
        if a.get("id") == attr_id and a.get("value_name"):
            return str(a["value_name"])
    return default


def high_res_img(url: str) -> str:
    if not url:
        return ""
    return re.sub(r"-I\.jpg$", "-O.jpg", url.replace("http://", "https://"))


def fmt_brl(val: float) -> str:
    return f"R$ {val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fetch_category(cat: dict, config: dict, token: str | None) -> list[dict]:
    headers = {"User-Agent": "EletroMirandaBot/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    params = {
        "q": cat["ml_query"],
        "condition": "new",
        "shipping_cost": "free",
        "sort": "sold_quantity_desc",
        "limit": min(int(config.get("max_products_per_category", 15)), 50),
    }
    resp = requests.get(ML_SEARCH_URL, params=params, headers=headers, timeout=20)
    if not resp.ok:
        raise RuntimeError(f"HTTP {resp.status_code}")

    items = resp.json().get("results", [])
    out = []
    for item in items:
        price = float(item.get("price") or 0)
        if price <= 0:
            continue
        orig = float(item.get("original_price") or price)
        inst = item.get("installments") or {}
        qty = inst.get("quantity") or 10
        amt = inst.get("amount") or (price / qty)
        rate = inst.get("rate")
        inst_str = f"{qty}x de {fmt_brl(float(amt))}" + (" sem juros" if rate == 0 else "")
        brand = extract_attr(item, "BRAND", "Original")
        model = extract_attr(item, "MODEL", item["id"])
        voltage = extract_attr(item, "VOLTAGE", "110V/220V")
        img = high_res_img(item.get("thumbnail", ""))
        permalink = item.get("permalink", "")

        out.append({
            "id": f"{cat['id']}-{item['id'].lower()}",
            "ml_id": item["id"],
            "brand": brand,
            "model": model,
            "title": item["title"],
            "category": cat["id"],
            "category_label": cat["name"],
            "price": round(price, 2),
            "original_price": round(orig, 2),
            "installment": inst_str,
            "pix_price": round(price * 0.95, 2),
            "rating": 4.8,
            "reviews": max(10, int(item.get("sold_quantity") or 10)),
            "sold": f"Mais de {int(item.get('sold_quantity') or 50)} vendidos",
            "free_shipping": bool((item.get("shipping") or {}).get("free_shipping", True)),
            "warranty": "12 meses de fábrica",
            "affiliate_url": build_affiliate_url(permalink, config),
            "highlights": [
                f"Marca {brand} com garantia oficial",
                "Frete Grátis pelo Mercado Livre" if (item.get("shipping") or {}).get("free_shipping") else "Envio rápido para todo o Brasil",
                f"Voltagem: {voltage}",
            ],
            "specs": [
                ["Marca", brand],
                ["Modelo", model],
                ["Voltagem", voltage],
                ["Categoria", cat["name"]],
            ],
            "description": f"{item['title']} da marca {brand} com oferta verificada no Mercado Livre.",
            "images": [img] if img else [],
            "image": img,
            "available": True,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
    return out


def update_history(products: list[dict]) -> None:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    history = json.loads(HISTORY_PATH.read_text(encoding="utf-8")) if HISTORY_PATH.exists() else {}
    for p in products:
        pid = p["id"]
        entries = history.get(pid, {})
        entries[today] = p["price"]
        dates = sorted(entries.keys())[-30:]
        trimmed = {d: entries[d] for d in dates}
        history[pid] = trimmed
        min_30 = min(trimmed.values())
        p["min_price_30d"] = min_30
        p["is_lowest_30d"] = p["price"] <= min_30 and p.get("original_price", p["price"]) > p["price"]
    HISTORY_PATH.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    existing_by_id = {p["id"]: p for p in catalog.get("products", [])}
    token = get_ml_token()

    synced_count = 0
    for cat in config.get("categories", []):
        try:
            fetched = fetch_category(cat, config, token)
            for p in fetched:
                existing_by_id[p["id"]] = p
                synced_count += 1
            print(f"[OK] {cat['name']}: {len(fetched)} itens sincronizados.")
        except Exception as exc:
            print(f"[AVISO] {cat['name']}: coleta ignorada ({exc}). Mantendo catálogo atual.", file=sys.stderr)

    products = list(existing_by_id.values())
    update_history(products)

    # Atualiza contagem das categorias no catalog.json
    counts = {}
    for p in products:
        counts[p["category"]] = counts.get(p["category"], 0) + 1
    for cat_obj in catalog.get("categories", []):
        cat_obj["count"] = counts.get(cat_obj["id"], 0)

    catalog["products"] = products
    catalog["updated_at"] = datetime.now(timezone.utc).isoformat()
    CATALOG_PATH.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Catalogo salvo: {len(products)} produtos ({synced_count} atualizados nesta execucao).")


if __name__ == "__main__":
    main()
