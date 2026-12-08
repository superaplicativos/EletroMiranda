# Agente local Eletro Miranda

Roda no PC, todos os dias as 06:00 e 18:00, pelo Agendador de Tarefas (`EletroMirandaAgenteDiario`).

## O que ele faz

1. Le `data/catalogo_mestre.json` (tudo que e monitorado).
2. Para cada produto: acha o anuncio real no Mercado Livre, le preco, preco riscado, Pix, parcelamento e disponibilidade direto da pagina.
3. Garante um link `https://meli.la/...` gerado na sua conta e valida o redirect (precisa cair no mesmo anuncio).
4. Procura ate 2 produtos novos por categoria.
5. Publica em `data/catalog.json` **so** o que teve preco confirmado nas ultimas 30 horas e meli.la validado. O resto fica fora do site ate ser confirmado. Paginas estaticas de produtos fora do catalogo sao apagadas.
6. Gera blog e SEO e faz `git pull --rebase`, commit e push.

## Arquivos

- `instalar_windows.bat`: instala dependencias, registra a tarefa e publica o codigo. Pode rodar de novo a qualquer momento.
- `login_mercadolivre.bat`: refaz o login quando o agente avisar que a sessao expirou.
- `run_agent.ps1`: o que a tarefa executa. Log em `logs\agente_<data>.log`, resumo em `logs\ultimo_status.json`.

## Comandos uteis

```
Start-ScheduledTask -TaskName EletroMirandaAgenteDiario     # roda agora
Get-ScheduledTaskInfo -TaskName EletroMirandaAgenteDiario   # LastTaskResult 0 = ok
python local_agent\agent_ml.py --visible --no-push          # ciclo com janela visivel, sem publicar
python local_agent\agent_ml.py --probe <url do anuncio>     # diagnostico de leitura de preco
python local_agent\agent_ml.py --probe-link <url>           # diagnostico do gerador de meli.la
```

Codigos de saida: 0 ok, 2 login/verificacao do ML, 3 falha no git, 4 nada verificado.

Se o Mercado Livre pedir login, captcha ou verificacao, o agente para e avisa. Ele nao tenta burlar.
