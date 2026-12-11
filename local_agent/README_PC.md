# Agente local Eletro Miranda (ATIVO)

Roda no PC todos os dias as 06:00 e 18:00 pelo Agendador de Tarefas (`EletroMirandaAgenteDiario`).

## Ordem de cada rodada (por que nao quebra mais)

1. Fica igual ao GitHub ANTES de tudo (`git fetch` + `git reset --hard origin/main`). O que voce ou outra IA mudou no site entra primeiro.
2. Le o `data/catalog.json` do site. Se estiver quebrado, usa a ultima versao valida do historico.
3. Todo produto que esta no site e o agente nao conhece vira produto "manual" e e preservado. Fotos, textos e specs editados no site prevalecem.
4. Atualiza precos e cria meli.la SO pelo Hub de Afiliados (lista da vitrine + busca do Hub). Nao abre pagina de produto, entao nao cai em captcha.
5. Gera as paginas e VALIDA: JSON valido, sem marcador de conflito, sem queda grande de produtos. Se falhar, nao publica nada e o site fica como estava.
6. Commit e push. Se o GitHub mudou no meio, refaz em cima da versao nova. Nunca usa autostash.

## Arquivos

- `rodar_agora.bat`: dispara a tarefa agendada agora.
- `teste_sem_publicar.bat`: roda sem publicar.
- `login_mercadolivre.bat`: refaz o login se o agente avisar.
- `instalar_windows.bat`: reinstala dependencias e a tarefa.
- Logs: `logs\agente_<data>.log` e `logs\ultimo_status.json`.

Codigos: 0 ok, 2 login/verificacao do ML, 3 GitHub, 4 validacao barrou a publicacao.
