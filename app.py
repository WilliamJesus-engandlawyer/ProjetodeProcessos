"""
Consulta de Processos - DataJud + DJEN (Comunica PJe)
------------------------------------------------------
POC em Streamlit que combina duas fontes públicas e gratuitas:

  1. DataJud (CNJ)  -> capa processual + linha do tempo (movimentos)
     https://api-publica.datajud.cnj.jus.br/api_publica_tjsp/_search

  2. DJEN / Comunica PJe -> publicações (intimações, decisões, despachos)
     com texto integral e certidão em PDF, SEM necessidade de login
     https://comunicaapi.pje.jus.br/api/v1/comunicacao

ATENÇÃO: rode e confira os nomes dos campos do DJEN no primeiro retorno.
A API não é oficialmente documentada para consulta pública, então os nomes
podem variar (data_publicacao x data_disponibilizacao, etc.). O código já
tenta as variações mais comuns via a função `pegar()`.
"""

import re
import json
from datetime import datetime

import requests
import streamlit as st

# ---------------------------------------------------------------------------
# Configuração
# ---------------------------------------------------------------------------
st.set_page_config(page_title="Consulta DataJud + DJEN", page_icon="🔍", layout="centered")

DATAJUD_URL = "https://api-publica.datajud.cnj.jus.br/api_publica_tjsp/_search"
DJEN_BASE = "https://comunicaapi.pje.jus.br/api/v1"

CHAVE_PADRAO = "APIKey cDZHYzlZa0JadVREZDJCendQbXY6SkJlTzNjLV9TRENyQk1RdnFKZGRQdw=="
try:
    DATAJUD_API_KEY = st.secrets["DATAJUD_API_KEY"]
except Exception:
    DATAJUD_API_KEY = CHAVE_PADRAO


# ---------------------------------------------------------------------------
# Helpers gerais
# ---------------------------------------------------------------------------
def limpar_numero(numero: str) -> str:
    """Mantém só os dígitos."""
    return re.sub(r"\D", "", numero or "")


def formatar_numero_cnj(numero: str) -> str:
    """20 dígitos -> NNNNNNN-DD.AAAA.J.TR.OOOO."""
    n = limpar_numero(numero)
    if len(n) != 20:
        return numero
    return f"{n[0:7]}-{n[7:9]}.{n[9:13]}.{n[13:14]}.{n[14:16]}.{n[16:20]}"


def formatar_data_ajuizamento(raw: str) -> str:
    try:
        return datetime.strptime(raw, "%Y%m%d%H%M%S").strftime("%d/%m/%Y %H:%M:%S")
    except (ValueError, TypeError):
        return raw or "N/A"


def formatar_data_iso(raw: str) -> str:
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).strftime("%d/%m/%Y %H:%M")
    except (ValueError, TypeError, AttributeError):
        return raw or "N/A"


def formatar_data_simples(raw: str) -> str:
    """'2025-05-19' -> '19/05/2025' (aceita também com hora)."""
    if not raw:
        return "N/A"
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw[:19], fmt).strftime("%d/%m/%Y")
        except ValueError:
            continue
    return raw


def pegar(dic: dict, *chaves, default="N/A"):
    """Retorna o primeiro campo existente e não-vazio entre as chaves dadas."""
    for c in chaves:
        v = dic.get(c)
        if v not in (None, "", []):
            return v
    return default


# ---------------------------------------------------------------------------
# Chamadas às APIs
# ---------------------------------------------------------------------------
@st.cache_data(ttl=3600, show_spinner=False)
def consultar_datajud(numero_limpo: str) -> dict:
    headers = {"Authorization": DATAJUD_API_KEY, "Content-Type": "application/json"}
    payload = {"query": {"match": {"numeroProcesso": numero_limpo}}}
    r = requests.post(DATAJUD_URL, headers=headers, json=payload, timeout=30)
    r.raise_for_status()
    return r.json()


@st.cache_data(ttl=3600, show_spinner=False)
def consultar_djen(numero_mascara: str) -> list:
    """Busca publicações no DJEN pelo número do processo (formato com máscara)."""
    params = {
        "numeroProcesso": numero_mascara,
        "meio": "D",              # D = Diário
        "pagina": 1,
        "itensPorPagina": 50,
    }
    r = requests.get(f"{DJEN_BASE}/comunicacao", params=params, timeout=30)
    r.raise_for_status()
    data = r.json()
    # a API costuma devolver os registros em "items"
    return data.get("items", data if isinstance(data, list) else [])


@st.cache_data(ttl=3600, show_spinner=False)
def baixar_certidao(hash_comunicacao: str) -> bytes:
    """Baixa o PDF da certidão de uma publicação a partir do hash."""
    r = requests.get(f"{DJEN_BASE}/comunicacao/{hash_comunicacao}/certidao", timeout=30)
    r.raise_for_status()
    return r.content


# ---------------------------------------------------------------------------
# Interface
# ---------------------------------------------------------------------------
st.title("🔍 Consulta de Processos - DataJud + DJEN")
st.caption("Capa e movimentações (DataJud) + publicações com PDF (Comunica PJe/DJEN)")

numero_input = st.text_input(
    "Número do Processo",
    placeholder="Ex: 1168026-32.2023.8.26.0100 (com ou sem pontuação)",
)

if st.button("🔎 Buscar", type="primary"):
    numero_limpo = limpar_numero(numero_input)

    if len(numero_limpo) != 20:
        st.error(f"O número deve ter 20 dígitos (você digitou {len(numero_limpo)}).")
        st.stop()

    numero_mascara = formatar_numero_cnj(numero_limpo)

    tab_datajud, tab_djen = st.tabs(["📁 Processo (DataJud)", "📰 Publicações (DJEN)"])

    # ---------------- ABA DATAJUD ----------------
    with tab_datajud:
        try:
            with st.spinner("Consultando DataJud..."):
                data = consultar_datajud(numero_limpo)
            hits = data.get("hits", {}).get("hits", [])

            if not hits:
                st.warning("Nenhum processo encontrado no DataJud.")
            else:
                p = hits[0]["_source"]
                st.success("✅ Processo encontrado!")

                c1, c2 = st.columns(2)
                with c1:
                    st.write("**Número:**", formatar_numero_cnj(p.get("numeroProcesso", "")))
                    st.write("**Classe:**", p.get("classe", {}).get("nome", "N/A"))
                    st.write("**Grau:**", p.get("grau", "N/A"))
                with c2:
                    st.write("**Órgão:**", p.get("orgaoJulgador", {}).get("nome", "N/A"))
                    st.write("**Ajuizamento:**", formatar_data_ajuizamento(p.get("dataAjuizamento", "")))
                    st.write("**Sistema:**", p.get("sistema", {}).get("nome", "N/A"))

                st.subheader("📌 Assunto")
                for a in p.get("assuntos", []) or [{"nome": "Não informado"}]:
                    st.write(f"- {a.get('nome', 'N/A')}")

                movimentos = sorted(
                    p.get("movimentos", []),
                    key=lambda m: m.get("dataHora", ""),
                    reverse=True,
                )
                st.subheader(f"📋 Movimentações ({len(movimentos)})")
                for m in movimentos:
                    comp = m.get("complementosTabelados", [])
                    detalhe = ""
                    if comp:
                        detalhe = " — " + ", ".join(c.get("nome", "") for c in comp if c.get("nome"))
                    st.markdown(f"**{formatar_data_iso(m.get('dataHora',''))}** — {m.get('nome','')}{detalhe}")

        except requests.exceptions.HTTPError as e:
            st.error(f"Erro no DataJud: {e.response.status_code}")
        except requests.exceptions.RequestException as e:
            st.error(f"Erro de conexão (DataJud): {e}")

    # ---------------- ABA DJEN ----------------
    with tab_djen:
        st.info(
            "As publicações no DJEN existem a partir da adesão de cada tribunal. "
            "No TJSP, a partir de 16/05/2025.",
            icon="ℹ️",
        )
        try:
            with st.spinner("Consultando DJEN (Comunica PJe)..."):
                publicacoes = consultar_djen(numero_mascara)

            if not publicacoes:
                st.warning("Nenhuma publicação encontrada no DJEN para este processo.")
            else:
                st.success(f"✅ {len(publicacoes)} publicação(ões) encontrada(s).")

                for pub in publicacoes:
                    data_pub = formatar_data_simples(
                        pegar(pub, "data_disponibilizacao", "datadisponibilizacao",
                              "data_publicacao", "dataPublicacao", default="")
                    )
                    tribunal = pegar(pub, "siglaTribunal", "sigla_tribunal", default="")
                    tipo = pegar(pub, "tipoComunicacao", "tipo_documento", "tipoDocumento", default="Publicação")
                    orgao = pegar(pub, "nomeOrgao", "orgao", "nome_orgao", default="")

                    titulo = f"📄 {data_pub} — {tipo}"
                    if tribunal:
                        titulo += f" ({tribunal})"

                    with st.expander(titulo):
                        if orgao:
                            st.caption(orgao)

                        texto = pegar(pub, "texto", "conteudo", default="")
                        if texto:
                            st.write(texto)

                        # Link para o documento original no sistema do tribunal
                        link = pegar(pub, "link", default="")
                        if link and str(link).startswith("http"):
                            st.link_button("🔗 Abrir no sistema do tribunal", link)

                        # Certidão em PDF (o "download do PDF")
                        hash_com = pegar(pub, "hash", default="")
                        if hash_com and hash_com != "N/A":
                            url_certidao = f"{DJEN_BASE}/comunicacao/{hash_com}/certidao"
                            st.link_button("📥 Certidão (PDF)", url_certidao)

                            # Alternativa: baixar os bytes e servir via download_button
                            # (descomente se preferir o arquivo dentro do app)
                            # try:
                            #     pdf = baixar_certidao(hash_com)
                            #     st.download_button(
                            #         "📥 Baixar certidão",
                            #         data=pdf,
                            #         file_name=f"certidao_{hash_com}.pdf",
                            #         mime="application/pdf",
                            #         key=f"cert_{hash_com}",
                            #     )
                            # except requests.exceptions.RequestException:
                            #     st.caption("Certidão indisponível no momento.")

        except requests.exceptions.HTTPError as e:
            st.error(f"Erro no DJEN: {e.response.status_code}")
        except requests.exceptions.RequestException as e:
            st.error(f"Erro de conexão (DJEN): {e}")
