# Instrucoes para qualquer IA que for editar este site

Este site e atualizado automaticamente por um agente no PC do dono (`local_agent/agent_ml.py`), 06:00 e 18:00.

PODE:
- Editar o visual (css, html, js, imagens).
- Adicionar ou editar produtos direto em `data/catalog.json` (precisa ter `id` unico, `category` existente ou nova categoria em `categories`, e `affiliate_url` no formato https://meli.la/...). O agente PRESERVA esses produtos e respeita fotos, textos e specs.

NAO PODE:
- Desativar, mover ou apagar `local_agent/`.
- Editar `data/catalogo_mestre.json` ou `data/historico_precos.json` (sao do agente).
- Commitar arquivo com marcador de conflito (<<<<<<< ======= >>>>>>>). Valide com `python scripts/validate_catalog.py`.

Se algo parecer errado com o agente, veja `local_agent/README_PC.md` e avise o dono em vez de desligar.
