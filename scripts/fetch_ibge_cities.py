#!/usr/bin/env python3
import json
import re
import unicodedata
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parent.parent
CITIES_PATH = ROOT / "data" / "cities.json"
IBGE_URL = "https://servicodados.ibge.gov.br/api/v1/localidades/municipios"

UF_PROFILE = {
    "AC": {"voltage": "127V", "climate": "Equatorial Quente e Úmido", "delivery": "4 a 7 dias úteis"},
    "AL": {"voltage": "220V", "climate": "Tropical Litorâneo", "delivery": "2 a 4 dias úteis"},
    "AM": {"voltage": "127V", "climate": "Equatorial Quente", "delivery": "3 a 6 dias úteis"},
    "AP": {"voltage": "127V", "climate": "Equatorial Úmido", "delivery": "4 a 7 dias úteis"},
    "BA": {"voltage": "127V", "climate": "Tropical / Semiárido", "delivery": "2 a 4 dias úteis"},
    "CE": {"voltage": "220V", "climate": "Tropical Quente", "delivery": "2 a 4 dias úteis"},
    "DF": {"voltage": "220V", "climate": "Tropical Seco", "delivery": "1 a 2 dias úteis"},
    "ES": {"voltage": "127V", "climate": "Tropical Litorâneo", "delivery": "1 a 3 dias úteis"},
    "GO": {"voltage": "220V", "climate": "Tropical Sazonal", "delivery": "1 a 3 dias úteis"},
    "MA": {"voltage": "220V", "climate": "Tropical Quente", "delivery": "3 a 5 dias úteis"},
    "MG": {"voltage": "127V", "climate": "Tropical de Altitude", "delivery": "1 a 2 dias úteis"},
    "MS": {"voltage": "127V", "climate": "Tropical Quente", "delivery": "2 a 3 dias úteis"},
    "MT": {"voltage": "127V", "climate": "Tropical Continental Quente", "delivery": "2 a 4 dias úteis"},
    "PA": {"voltage": "127V", "climate": "Equatorial Úmido", "delivery": "3 a 6 dias úteis"},
    "PB": {"voltage": "220V", "climate": "Tropical Quente", "delivery": "2 a 4 dias úteis"},
    "PE": {"voltage": "220V", "climate": "Tropical Litorâneo", "delivery": "2 a 3 dias úteis"},
    "PI": {"voltage": "220V", "climate": "Tropical Semiárido", "delivery": "3 a 5 dias úteis"},
    "PR": {"voltage": "127V", "climate": "Subtropical", "delivery": "1 a 2 dias úteis"},
    "RJ": {"voltage": "127V", "climate": "Tropical Quente", "delivery": "1 a 2 dias úteis"},
    "RN": {"voltage": "220V", "climate": "Tropical Quente", "delivery": "2 a 4 dias úteis"},
    "RO": {"voltage": "127V", "climate": "Equatorial Quente", "delivery": "3 a 6 dias úteis"},
    "RR": {"voltage": "127V", "climate": "Equatorial", "delivery": "5 a 8 dias úteis"},
    "RS": {"voltage": "220V", "climate": "Subtropical", "delivery": "1 a 3 dias úteis"},
    "SC": {"voltage": "220V", "climate": "Subtropical", "delivery": "1 a 2 dias úteis"},
    "SE": {"voltage": "127V", "climate": "Tropical Litorâneo", "delivery": "2 a 4 dias úteis"},
    "SP": {"voltage": "127V", "climate": "Subtropical / Tropical", "delivery": "1 dia útil"},
    "TO": {"voltage": "220V", "climate": "Tropical Quente", "delivery": "2 a 4 dias úteis"},
}


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")


def main():
    resp = requests.get(IBGE_URL, timeout=30)
    resp.raise_for_status()
    municipios = resp.json()

    cities = []
    seen = set()
    for m in municipios:
        name = m["nome"]
        uf = (
            ((m.get("microrregiao") or {}).get("mesorregiao") or {}).get("UF", {}).get("sigla")
            or ((m.get("regiao-imediata") or {}).get("regiao-intermediaria") or {}).get("UF", {}).get("sigla")
            or ""
        )
        if not uf:
            continue
        slug = f"{slugify(name)}-{uf.lower()}"
        if slug in seen:
            continue
        seen.add(slug)
        prof = UF_PROFILE.get(uf, {"voltage": "127V/220V", "climate": "Tropical", "delivery": "2 a 4 dias úteis"})
        cities.append({
            "ibge_id": m["id"],
            "slug": slug,
            "city": name,
            "uf": uf,
            "voltage": prof["voltage"],
            "climate": prof["climate"],
            "full_delivery_days": prof["delivery"],
        })

    CITIES_PATH.write_text(json.dumps(cities, ensure_ascii=False), encoding="utf-8")
    print(f"IBGE sincronizado: {len(cities)} municípios salvos em {CITIES_PATH}")


if __name__ == "__main__":
    main()
