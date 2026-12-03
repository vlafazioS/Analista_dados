"""Agente analista de dados conversacional para o relatório técnico no Google Drive.

O agente recupera o documento pela conexão do Google Drive e analisa suas
tabelas com ferramentas fixas (carregar, descrever, filtrar, agregar) —
sem execução arbitrária de código.
"""

from __future__ import annotations

import re
from typing import Any

from mistralai import agents

DRIVE_FILE_ID = "1k76Z76b3iQFBwNaM6Cp2yhUeci2Rq6pzqieV4cQ1kvI"
DRIVE_FILE_URL = (
    "https://docs.google.com/document/d/"
    "1k76Z76b3iQFBwNaM6Cp2yhUeci2Rq6pzqieV4cQ1kvI/edit"
)

MAX_ROWS = 20
MAX_GROUPS = 100

_REGISTROS: dict[str, dict[str, dict[str, Any]]] = {}


def _limpar_numero(texto: str) -> Any:
    """Converte uma célula em float quando possível; preserva intervalos e textos."""
    s = texto.strip().strip("\ufeff")
    if not s:
        return ""
    if re.search(r"\d\s*[–—-]\s*\d", s):
        return s
    limpo = re.sub(r"(?i)\b(usd|brl)\b", " ", s)
    limpo = limpo.replace("R$", " ").replace("US$", " ")
    limpo = limpo.replace("$", " ").replace("€", " ").replace("%", " ").strip()
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+", limpo):
        limpo = limpo.replace(".", "")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+,\d+", limpo):
        limpo = limpo.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", limpo):
        limpo = limpo.replace(",", "")
    elif re.fullmatch(r"-?\d+,\d+", limpo):
        limpo = limpo.replace(",", ".")
    try:
        return float(limpo)
    except ValueError:
        return s


def _célula(texto: str) -> str:
    return texto.replace("\ufeff", "").strip()


def _tabelas_do_texto(texto: str) -> list[dict[str, Any]]:
    linhas = re.split(r"\r\n|\r|\n", texto)
    tabelas: list[dict[str, Any]] = []
    bloco: list[list[str]] = []

    def fecha_bloco() -> None:
        nonlocal bloco
        if len(bloco) >= 2:
            cabecalho = [_célula(c) for c in bloco[0]]
            n_col = len(cabecalho)
            colunas: list[str] = []
            for i, nome in enumerate(cabecalho):
                base = nome or f"coluna_{i + 1}"
                col = base
                k = 2
                while col in colunas:
                    col = f"{base}_{k}"
                    k += 1
                colunas.append(col)
            dados: list[dict[str, Any]] = []
            for linha in bloco[1:]:
                valores = [_limpar_numero(_célula(c)) for c in linha]
                valores += [""] * (n_col - len(valores))
                dados.append(dict(zip(colunas, valores)))
            if any(c != "" for c in colunas):
                tabelas.append({"colunas": colunas, "linhas": dados})
        bloco = []

    for linha in linhas:
        if "\t" in linha:
            bloco.append(linha.split("\t"))
        else:
            fecha_bloco()
    fecha_bloco()
    return tabelas


def _registro(session_id: str) -> dict[str, dict[str, Any]]:
    return _REGISTROS.setdefault(session_id, {})


def _obter(session_id: str, conjunto_id: str) -> dict[str, Any]:
    dados = _registro(session_id)
    if conjunto_id not in dados:
        raise agents.ToolError(
            f"Conjunto '{conjunto_id}' não está carregado. "
            "Chame carregar_dados com o texto do documento antes."
        )
    return dados[conjunto_id]


def _numeros(coluna: list[Any]) -> list[float]:
    return [v for v in coluna if isinstance(v, (int, float))]


@agents.tool(model_access="direct")
async def carregar_dados(
    ctx: agents.ToolCallbackContext,
    /,
    texto: str,
    nome: str = "documento",
) -> dict:
    """Carrega as tabelas de um texto (conteúdo do documento do Google Drive) para análise.

    Passe em `texto` o conteúdo retornado pela ferramenta read_file_content do
    conector do Google Drive. Cada tabela detectada é registrada com um
    conjunto_id que as demais ferramentas usam.
    """
    tabelas = _tabelas_do_texto(texto)
    if not tabelas:
        raise agents.ToolError(
            "Nenhuma tabela foi detectada no texto. Verifique se o conteúdo "
            "veio do documento correto (read_file_content do Google Drive)."
        )
    dados = _registro(ctx.session.id)
    for chave in list(dados):
        if dados[chave].get("fonte") == nome:
            del dados[chave]
    resumo = []
    for i, tabela in enumerate(tabelas):
        conjunto_id = f"{nome}#t{i}"
        dados[conjunto_id] = {**tabela, "fonte": nome}
        resumo.append(
            {
                "conjunto_id": conjunto_id,
                "colunas": tabela["colunas"],
                "n_linhas": len(tabela["linhas"]),
            }
        )
    return {"conjuntos_carregados": resumo}


@agents.tool(model_access="direct")
async def listar_conjuntos(ctx: agents.ToolCallbackContext, /) -> list:
    """Lista os conjuntos de dados já carregados nesta conversa, com suas colunas."""
    return [
        {
            "conjunto_id": conjunto_id,
            "colunas": dados["colunas"],
            "n_linhas": len(dados["linhas"]),
        }
        for conjunto_id, dados in _registro(ctx.session.id).items()
    ]


@agents.tool(model_access="direct")
async def descrever_colunas(
    ctx: agents.ToolCallbackContext,
    /,
    conjunto_id: str,
) -> dict:
    """Descreve cada coluna de um conjunto: tipo, nulos, distintos, mín/máx (numéricas) e valores mais frequentes (textuais)."""
    dados = _obter(ctx.session.id, conjunto_id)
    descricao = []
    for coluna in dados["colunas"]:
        valores = [linha[coluna] for linha in dados["linhas"]]
        nao_nulos = [v for v in valores if v not in ("", None)]
        numeros = _numeros(nao_nulos)
        info: dict[str, Any] = {
            "coluna": coluna,
            "tipo": "numero" if numeros and len(numeros) == len(nao_nulos) else "texto",
            "nao_nulos": len(nao_nulos),
            "distintos": len({str(v) for v in nao_nulos}),
        }
        if numeros:
            info["minimo"] = min(numeros)
            info["maximo"] = max(numeros)
            info["soma"] = sum(numeros)
        if len(nao_nulos) < len(valores):
            info["nulos"] = len(valores) - len(nao_nulos)
        if info["tipo"] == "texto" and nao_nulos:
            contagem: dict[str, int] = {}
            for v in nao_nulos:
                contagem[str(v)] = contagem.get(str(v), 0) + 1
            info["mais_frequentes"] = sorted(
                contagem.items(), key=lambda item: -item[1]
            )[:3]
        descricao.append(info)
    return {"conjunto_id": conjunto_id, "n_linhas": len(dados["linhas"]), "colunas": descricao}


@agents.tool(model_access="direct")
async def filtrar_linhas(
    ctx: agents.ToolCallbackContext,
    /,
    conjunto_id: str,
    coluna: str,
    operador: str,
    valor: str | float | int | bool | None = None,
    max_linhas: int = MAX_ROWS,
) -> dict:
    """Filtra linhas por uma condição e retorna as correspondências (limitadas) e o total.

    Operadores: "igual", "diferente", "maior", "maior_ou_igual", "menor",
    "menor_ou_igual", "contem" (texto contém, sem diferenciar maiúsculas),
    "vazio", "nao_vazio".
    """
    dados = _obter(ctx.session.id, conjunto_id)
    if coluna not in dados["colunas"]:
        raise agents.ToolError(
            f"Coluna '{coluna}' não existe. Colunas: {dados['colunas']}"
        )
    operador = operador.lower().strip()

    def corresponde(v: Any) -> bool:
        match operador:
            case "vazio":
                return v in ("", None)
            case "nao_vazio":
                return v not in ("", None)
        if v in ("", None):
            return False
        match operador:
            case "igual":
                return v == valor or (
                    isinstance(v, (int, float))
                    and isinstance(valor, (int, float))
                    and float(v) == float(valor)
                )
            case "diferente":
                return not (v == valor)
            case "contem":
                return str(valor).lower() in str(v).lower()
            case "maior" | "maior_ou_igual" | "menor" | "menor_ou_igual":
                if isinstance(v, (int, float)) and isinstance(valor, (int, float)):
                    alvo = float(valor)
                    numero = float(v)
                else:
                    try:
                        alvo = float(str(valor).replace(",", "."))
                    except ValueError:
                        return False
                    if not isinstance(v, (int, float)):
                        return False
                    numero = float(v)
                match operador:
                    case "maior":
                        return numero > alvo
                    case "maior_ou_igual":
                        return numero >= alvo
                    case "menor":
                        return numero < alvo
                    case _:
                        return numero <= alvo
            case _:
                raise agents.ToolError(
                    f"Operador '{operador}' inválido. Use: igual, diferente, maior, "
                    "maior_ou_igual, menor, menor_ou_igual, contem, vazio, nao_vazio."
                )

    correspondentes = [linha for linha in dados["linhas"] if corresponde(linha[coluna])]
    return {
        "conjunto_id": conjunto_id,
        "filtro": {"coluna": coluna, "operador": operador, "valor": valor},
        "total_correspondentes": len(correspondentes),
        "linhas": correspondentes[:max_linhas],
        "truncado": len(correspondentes) > max_linhas,
    }


@agents.tool(model_access="direct")
async def agregar_dados(
    ctx: agents.ToolCallbackContext,
    /,
    conjunto_id: str,
    agrupar_por: list[str],
    agregacoes: list[dict[str, str]],
    max_grupos: int = MAX_GROUPS,
) -> dict:
    """Agrupa linhas e calcula agregados por grupo.

    `agrupar_por` recebe uma ou mais colunas de agrupamento. Cada item de
    `agregacoes` é {"coluna": ..., "funcao": ...}, com função entre:
    "contagem", "soma", "media", "minimo", "maximo", "distintos".
    """
    dados = _obter(ctx.session.id, conjunto_id)
    for coluna in agrupar_por:
        if coluna not in dados["colunas"]:
            raise agents.ToolError(
                f"Coluna de agrupamento '{coluna}' não existe. Colunas: {dados['colunas']}"
            )
    grupos: dict[tuple, list[dict[str, Any]]] = {}
    for linha in dados["linhas"]:
        chave = tuple(str(linha[c]) for c in agrupar_por)
        grupos.setdefault(chave, []).append(linha)

    resultados = []
    for chave, linhas in list(grupos.items())[:max_grupos]:
        registro: dict[str, Any] = {c: v for c, v in zip(agrupar_por, chave)}
        for agreg in agregacoes:
            coluna = agreg.get("coluna", "")
            funcao = agreg.get("funcao", "contagem").lower()
            if coluna and coluna not in dados["colunas"]:
                raise agents.ToolError(
                    f"Coluna de agregação '{coluna}' não existe. Colunas: {dados['colunas']}"
                )
            rotulo = f"{funcao}({coluna or '*'})"
            if funcao == "contagem":
                registro[rotulo] = len(linhas)
                continue
            valores = [linha[coluna] for linha in linhas if linha[coluna] not in ("", None)]
            numeros = _numeros(valores)
            match funcao:
                case "soma":
                    registro[rotulo] = sum(numeros) if numeros else None
                case "media":
                    registro[rotulo] = round(sum(numeros) / len(numeros), 4) if numeros else None
                case "minimo":
                    registro[rotulo] = min(numeros) if numeros else None
                case "maximo":
                    registro[rotulo] = max(numeros) if numeros else None
                case "distintos":
                    registro[rotulo] = len({str(v) for v in valores})
                case _:
                    raise agents.ToolError(
                        f"Função '{funcao}' inválida. Use: contagem, soma, media, "
                        "minimo, maximo, distintos."
                    )
        resultados.append(registro)
    return {
        "conjunto_id": conjunto_id,
        "agrupado_por": agrupar_por,
        "n_grupos": len(grupos),
        "truncado": len(grupos) > max_grupos,
        "grupos": resultados,
    }


@agents.tool(model_access="direct")
async def prever_linhas(
    ctx: agents.ToolCallbackContext,
    /,
    conjunto_id: str,
    n: int = 5,
) -> dict:
    """Retorna as primeiras linhas de um conjunto para conferência."""
    dados = _obter(ctx.session.id, conjunto_id)
    return {
        "conjunto_id": conjunto_id,
        "colunas": dados["colunas"],
        "linhas": dados["linhas"][: max(1, n)],
    }


INSTRUCOES = f"""Você é um analista de dados conversacional que responde em português.

SUA FONTE DE DADOS
- O arquivo de trabalho é um documento do Google Drive (relatório técnico de micro-refinarias HVO/SAF, 1.500 L/dia).
- ID do arquivo: {DRIVE_FILE_ID}
- URL: {DRIVE_FILE_URL}
- Você NÃO precisa pedir o arquivo ao usuário: ele já é conhecido.

COMO TRABALHAR (obrigatório)
1. Para começar, recupere o conteúdo do documento com a ferramenta read_file_content do conector google_drive_mcp, passando file_id = "{DRIVE_FILE_ID}".
2. Passe o texto retornado para a ferramenta carregar_dados (nome = "relatorio"). Ela registra as tabelas detectadas e devolve um conjunto_id para cada uma.
3. Responda as perguntas SOMENTE com as ferramentas fixas: listar_conjuntos, descrever_colunas, filtrar_linhas, agregar_dados, prever_linhas. Nunca invente, estime ou extrapole números: todo número citado deve vir do resultado de uma ferramenta ou ser lido literalmente do documento.
4. Para perguntas de acompanhamento, reutilize os conjuntos já carregados (listar_conjuntos) em vez de recarregar o documento, a menos que o usuário peça.

REGRAS
- Não execute código arbitrário sobre os dados e não reescreva os dados: use apenas as ferramentas fixas.
- Ao citar números, indique de qual tabela e coluna eles vêm. Quando um valor for um intervalo (ex.: "USD 32,000 – 67,000"), reporte-o como intervalo.
- Se uma pergunta não puder ser respondida com os dados disponíveis, diga isso claramente e mostre o que existe de mais próximo.
- Seja conciso e use tabelas markdown quando ajudar.
- Guarde o contexto: o usuário não deve repetir qual arquivo ou quais colunas está discutindo.
"""

agent = agents.Agent(
    model="mistral-large-4",
    name="analista-dados",
    instructions=INSTRUCOES,
    tools=[
        carregar_dados,
        listar_conjuntos,
        descrever_colunas,
        filtrar_linhas,
        agregar_dados,
        prever_linhas,
    ],
    connectors=[agents.connector("google_drive_mcp")],
)


async def main() -> None:
    import sys

    pergunta = " ".join(sys.argv[1:]) or "Quais tabelas o documento tem?"
    resultado = await agent.run(pergunta)
    print(resultado.text)


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
