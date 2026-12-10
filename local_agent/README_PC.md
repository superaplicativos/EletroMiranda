# Agente local Eletro Miranda - DESATIVADO

## ⚠️ ATENÇÃO: AGENTE DESATIVADO

Este agente foi **DESATIVADO** porque estava causando problemas no site:
- Deixava marcadores de conflito de merge (`<<<<<<<` / `>>>>>>>`) no catalog.json
- Quebrava o JSON e derrubava TODOS os produtos do ar
- Fazia commits automáticos diários que sobrescreviam correções manuais

## Para reativar (NÃO RECOMENDADO)

Se você realmente precisa reativar, antes precisa:
1. Corrigir o bug do `git pull --rebase` que deixa conflitos não resolvidos
2. Adicionar validação JSON antes de cada commit (verificar se o arquivo é válido)
3. Adicionar um teste que impede o push se o JSON estiver quebrado

## Como o site funciona agora (sem agente)

- O `data/catalog.json` é atualizado **manualmente** via commits
- Para adicionar produtos, edite o JSON e faça commit
- O site é hospedado no GitHub Pages automaticamente a cada push
- Não há mais atualizações automáticas de preço

## Como atualizar preços manualmente

1. Acesse o produto no Mercado Livre
2. Anote o novo preço
3. Edite `data/catalog.json` no GitHub (interface web ou clone local)
4. Faça commit - o site atualiza em 1-2 minutos

## Arquivos originais mantidos

Os scripts originais do agente estão em `local_agent/_disabled/` para referência:
- `agent_ml.py` - script principal
- `instalar_windows.bat` - instalador
- `run_agent.ps1` - executador

NÃO execute estes scripts sem antes corrigir os bugs de merge.
