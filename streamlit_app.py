"""Web UI for three MCP providers and the JSON-RPC inspector."""

from __future__ import annotations

import asyncio
import json
import os

import streamlit as st

from clinical_mcp.client import call_tool, list_tools
from clinical_mcp.sanitizer import default_for, sanitize

st.set_page_config(page_title="MCP · Клинический фармаколог", page_icon="⚕", layout="wide")
st.caption("Клинические калькуляторы и поиск медицинских публикаций. Без LLM.")

GLAMA_PUBMED_URL = "https://glama.ai/mcp/servers/cyanheads/pubmed-mcp-server"
SOURCES = {
    "Локальный · stdio": ("stdio", ""),
    "Сетевой · Streamable HTTP": ("network", os.getenv("MCP_NETWORK_URL", "http://127.0.0.1:8000/mcp")),
    "Внешний · PubMed MCP из Glama": ("remote", os.getenv(
        "MCP_REMOTE_URL", "https://pubmed.caseyjhand.com/mcp")),
}
PREFERRED_TOOLS = {
    "stdio": "calculate_bmi",
    "network": "calculate_gcs",
    "remote": "pubmed_search_articles",
}
SMART_DEFAULTS = {
    "weight_kg": 70.0,
    "height_cm": 175.0,
    "creatinine_mg_dl": 1.0,
    "age_years": 60,
    "eye": 4,
    "verbal": 5,
    "motor": 6,
    "page": 1,
    "query": "metformin chronic kidney disease",
    "maxResults": 5,
    "summaryCount": 3,
}
FIELD_LABELS = {
    "weight_kg": "Масса, кг",
    "height_cm": "Рост, см",
    "age_years": "Возраст, лет",
    "creatinine_mg_dl": "Креатинин, мг/дл",
}

source_label = st.sidebar.selectbox("Источник", list(SOURCES))
source, default_url = SOURCES[source_label]
url = default_url
if source != "stdio":
    url = st.sidebar.text_input("MCP URL", default_url)
if source == "remote":
    st.sidebar.link_button("Карточка MCP в Glama", GLAMA_PUBMED_URL, width="stretch")
    st.sidebar.caption("Сервер выбран из каталога Glama: Biology & Medicine · Research & Data · Search.")

if st.sidebar.button("Обновить инструменты", width="stretch") or "tools_key" not in st.session_state:
    try:
        tools, exchange = asyncio.run(list_tools(source, url))
        st.session_state.tools_key = (source, url)
        st.session_state.tools = tools
        st.session_state.list_exchange = exchange
    except Exception as exc:
        st.error(str(exc))
        st.stop()

if st.session_state.get("tools_key") != (source, url):
    try:
        tools, exchange = asyncio.run(list_tools(source, url))
        st.session_state.tools_key = (source, url)
        st.session_state.tools = tools
        st.session_state.list_exchange = exchange
    except Exception as exc:
        st.error(str(exc))
        st.stop()

tools = st.session_state.get("tools", [])
if not tools:
    st.info("Этот источник не вернул доступных инструментов.")
    st.stop()

labels = {f"{tool.get('name')} — {tool.get('description', '')}": tool for tool in tools}
label_list = list(labels)
preferred = PREFERRED_TOOLS.get(source)
preferred_index = next(
    (index for index, label in enumerate(label_list) if labels[label].get("name") == preferred),
    0,
)
selected_label = st.selectbox(
    "Инструмент",
    label_list,
    index=preferred_index,
    help="Откройте список и начните вводить русское или латинское название для фильтрации.",
)
tool = labels[selected_label]
schema = tool.get("inputSchema") or tool.get("input_schema") or {"type": "object", "properties": {}}

st.subheader(tool.get("description") or tool.get("name"))
values = {}
columns = st.columns(2)
for index, (name, field) in enumerate(schema.get("properties", {}).items()):
    with columns[index % 2]:
        label = field.get("description") or FIELD_LABELS.get(name, name)
        default = field.get("default", SMART_DEFAULTS.get(name, default_for(field)))
        key = f"arg_{source}_{tool.get('name')}_{name}"
        if field.get("enum"):
            values[name] = st.selectbox(label, field["enum"], key=key)
        elif field.get("type") == "boolean":
            values[name] = st.checkbox(label, value=bool(default), key=key)
        elif field.get("type") in {"number", "integer"}:
            minimum, maximum = field.get("minimum"), field.get("maximum")
            kwargs = {"value": int(default) if field.get("type") == "integer" else float(default), "key": key}
            if minimum is not None:
                kwargs["min_value"] = int(minimum) if field.get("type") == "integer" else float(minimum)
            if maximum is not None:
                kwargs["max_value"] = int(maximum) if field.get("type") == "integer" else float(maximum)
            values[name] = st.number_input(label, **kwargs)
        elif field.get("type") in {"array", "object"}:
            initial = "" if default in (None, [], {}) else json.dumps(default, ensure_ascii=False)
            values[name] = st.text_area(f"{label} · JSON", value=initial, key=key)
        else:
            values[name] = st.text_input(label, value=str(default), key=key)

if st.button("Выполнить", type="primary"):
    try:
        arguments = sanitize(schema, values)
        with st.spinner("MCP tools/call"):
            result, exchange = asyncio.run(call_tool(source, url, tool["name"], arguments))
        st.session_state.result = result
        st.session_state.result_key = (source, url, tool["name"])
        st.session_state.call_exchange = exchange
        st.session_state.call_exchange_key = (source, url, tool["name"])
    except Exception as exc:
        st.error(str(exc))

current_key = (source, url, tool["name"])
result = st.session_state.get("result") if st.session_state.get("result_key") == current_key else None
if result:
    risk_colors = {"low": "green", "attention": "blue", "moderate": "orange",
                   "high": "red", "critical": "red"}
    if "value" in result:
        st.metric(result.get("name", "Результат"), f"{result['value']} {result.get('unit', '')}".strip())
    if result.get("risk"):
        color = risk_colors.get(result["risk"], "gray")
        st.markdown(f":{color}[**{result['risk'].upper()} · {result.get('interpretation', '')}**]")
    if result.get("components"):
        st.dataframe([{"компонент": key, "значение": value}
                      for key, value in result["components"].items()], hide_index=True, width="stretch")
    candidates = result.get("candidates") or result.get("labels") or result.get("summaries")
    if candidates:
        st.dataframe(candidates, hide_index=True, width="stretch")
    source_url = result.get("source_url") or result.get("source") or result.get("searchUrl")
    if source_url:
        st.link_button("Источник", source_url)
    with st.expander("Полный результат"):
        st.json(result)

with st.expander("JSON-RPC инспектор"):
    st.caption("Представление вызовов MCP и результатов SDK в формате JSON-RPC.")
    exchange = (
        st.session_state.get("call_exchange")
        if st.session_state.get("call_exchange_key") == current_key
        else st.session_state.get("list_exchange")
    )
    if exchange:
        left, right = st.columns(2)
        with left:
            st.code(json.dumps(exchange.request, ensure_ascii=False, indent=2), language="json")
        with right:
            st.code(json.dumps(exchange.response, ensure_ascii=False, indent=2), language="json")
