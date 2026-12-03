# analista-dados

Agente analista de dados conversacional construído com o
[Mistral Agents SDK](https://docs.mistral.ai/studio/agents/getting-started/quickstart).
O agente está em `main.py`.

Ele recupera um documento do Google Drive pela conexão `google_drive_mcp` do usuário
e responde perguntas em linguagem natural usando ferramentas fixas de análise —
**sem execução arbitrária de código** (o agente roda sem sandbox):

| Ferramenta | O que faz |
| --- | --- |
| `carregar_dados` | Analisa o texto do documento e registra as tabelas detectadas |
| `listar_conjuntos` | Lista os conjuntos já carregados na sessão |
| `descrever_colunas` | Tipo, nulos, distintos, mín/máx/soma e valores mais frequentes |
| `filtrar_linhas` | Filtra linhas por condição (`igual`, `maior`, `contem`, ...) |
| `agregar_dados` | Agrupa e calcula `contagem`, `soma`, `media`, `minimo`, `maximo`, `distintos` |
| `prever_linhas` | Amostra as primeiras linhas para conferência |

Os conjuntos ficam em memória por sessão (`ToolCallbackContext.session.id`), então
perguntas de acompanhamento reutilizam o que já foi carregado.

## Uso local

Defina `MISTRAL_API_KEY` no `.env` (chave de [API keys](https://console.mistral.ai/api-keys)).
O `.env` é ignorado pelo git: nunca o envie.

```bash
uv run --env-file .env agents info     # mostra o que o CLI carrega
uv run --env-file .env agents chat     # conversa com o agente neste processo
uv run --env-file .env agents serve    # executa como worker durável
uv run --env-file .env agents deploy   # deployment gerenciado no Mistral Cloud
```

`agents deploy` constrói o commit enviado ao GitHub; o projeto precisa estar em um
repositório GitHub com o conector GitHub habilitado na sua conta do Mistral Studio.

## Interação pelo Vibe

Após o deploy, converse com o agente em
`https://chat.mistral.ai/managed-agents/analista-dados` (link completo é impresso
pelo `agents deploy`). As sessões são duráveis: o agente lembra do arquivo e do
contexto da conversa entre perguntas.
