#!/usr/bin/env python3
"""Valida o catalog.json antes de permitir commit.
Deve ser executado como pre-commit hook.
"""
import json
import sys
import re
from pathlib import Path

CATALOG_PATH = Path(__file__).parent.parent / "data" / "catalog.json"

def main():
    if not CATALOG_PATH.exists():
        print(f"ERRO: {CATALOG_PATH} não encontrado")
        return 1

    content = CATALOG_PATH.read_text(encoding="utf-8")

    # Verificar marcadores de conflito
    if '<<<<<<<' in content or '=======' in content or '>>>>>>>' in content:
        print("ERRO CRÍTICO: catalog.json contém marcadores de conflito de merge!")
        print("  Marcadores encontrados: <<<<<<<, ======= ou >>>>>>>")
        print("  Resolva os conflitos antes de fazer commit.")
        # Contar ocorrências
        count_left = content.count('<<<<<<<')
        count_mid = content.count('=======')
        count_right = content.count('>>>>>>>')
        print(f"  <<<<<<< : {count_left}")
        print(f"  ======= : {count_mid}")
        print(f"  >>>>>>> : {count_right}")
        return 1

    # Validar JSON
    try:
        data = json.loads(content)
    except json.JSONDecodeError as e:
        print(f"ERRO CRÍTICO: catalog.json é JSON inválido!")
        print(f"  {e}")
        return 1

    # Validar estrutura
    if not isinstance(data, dict):
        print("ERRO: catalog.json não é um objeto")
        return 1
    if 'products' not in data or not isinstance(data['products'], list):
        print("ERRO: catalog.json não tem array 'products'")
        return 1
    if 'categories' not in data or not isinstance(data['categories'], list):
        print("ERRO: catalog.json não tem array 'categories'")
        return 1

    print(f"OK: catalog.json válido - {len(data['products'])} produtos, {len(data['categories'])} categorias")
    return 0

if __name__ == "__main__":
    sys.exit(main())
