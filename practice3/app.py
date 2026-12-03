"""Streamlit entry point for the final part of the clinical pharmacology project."""
import asyncio
import uuid

import streamlit as st

from practice3.harness import Harness
from practice3.pubmed_client import search_publications
from practice3.pubmed_query import build_pubmed_query

st.set_page_config(page_title="Лекарства при ХБП")
st.title("Справочный чат по применению лекарств при хронической болезни почек")
st.info("Учебный справочник. Используйте вымышленные данные. Ответы не предназначены для решений о диагностике и лечении.")

state = st.session_state
if "reference_session" not in state:
    state.reference_session = uuid.uuid4().hex
    state.history = []
    state.harness = None
    state.pending = None
    state.waiting = None
    state.result = None
state.setdefault("pubmed_results", None)
state.setdefault("pubmed_error", False)
state.setdefault("standalone_calculation", False)

with st.sidebar:
    minimum = st.slider("Минимальное сходство", 0.0, 1.0, 0.12, 0.01)
    demo = None
    start_calculation = False
    pending = bool(state.waiting)
    if st.checkbox("Учебный расчёт рСКФ через MCP", disabled=pending):
        demo = {
            "age": st.number_input("Возраст, лет", 18, 120, 67, disabled=pending),
            "sex": st.selectbox("Пол для формулы", ["male", "female"],
                                format_func={"male": "Мужской", "female": "Женский"}.get, disabled=pending),
            "creatinine": st.number_input("Креатинин, мг/дл", 0.2, 20.0, 1.5, 0.1, disabled=pending),
        }
        start_calculation = st.button("Рассчитать рСКФ", disabled=pending)
    sidebar_result = st.empty()


def advance(approved=None):
    """Continue the same harness run after confirmation."""
    with st.spinner("Обработка запроса…"):
        try:
            state.waiting = state.pending.send(approved)
        except StopIteration as finished:
            state.result = finished.value
            state.waiting = state.pending = None
            if state.result["answer"]:
                sources = {row["id"]: row for row in state.harness.hits}
                state.history.append(("assistant", [
                    (text.rsplit(" [", 1)[0], id, sources[id]["url"])
                    for text, id in zip(state.result["answer"], dict.fromkeys(state.result["citations"]))
                ]))


def begin(*, standalone):
    state.result = None
    state.pubmed_results = None
    state.pubmed_error = False
    state.harness = Harness(state.reference_session)
    state.standalone_calculation = standalone


if start_calculation:
    begin(standalone=True)
    state.pending = state.harness.run_calculation(demo)
    advance()
    st.rerun()

if question := st.chat_input("Задайте справочный вопрос", disabled=bool(state.waiting)):
    state.history.append(("user", question))
    begin(standalone=False)
    state.pending = state.harness.run(question, minimum, demo)
    advance()

if state.waiting:
    approval_area = sidebar_result.container() if state.standalone_calculation else st.container()
    with approval_area:
        st.warning(f"Шаг {state.waiting} приостановлен. Требуется подтверждение расчёта.")
        if st.button("Подтвердить расчёт"):
            advance(True)
            st.rerun()
        if st.button("Отклонить"):
            advance(False)
            st.rerun()

for role, content in state.history:
    with st.chat_message(role):
        if role == "user":
            st.text(content)
        else:
            for passage, id, url in content:
                st.write(passage)
                st.markdown(f"[{id}]({url})")

if state.result and state.result["stop"]:
    stop = state.result["stop"]
    st.warning(f"{stop['reason']} · Шаг {stop['step']}")
    if stop["reason"] == "Нет в базе" and stop["step"] in {"search", "select_fragments"}:
        last_question = next(content for role, content in reversed(state.history) if role == "user")
        query = build_pubmed_query(last_question)
        if query is None:
            st.caption("Для поиска в PubMed уточните название препарата, группы или тему вопроса.")
        else:
            with st.expander("Запрос, который будет отправлен в PubMed"):
                st.code(query, language=None, wrap_lines=True)
            if st.button("Найти публикации в PubMed"):
                state.pubmed_results = None
                state.pubmed_error = False
                with st.spinner("Поиск публикаций…"):
                    try:
                        state.pubmed_results = asyncio.run(search_publications(query))
                    except (TimeoutError, RuntimeError, TypeError, KeyError, ValueError):
                        state.pubmed_error = True
            if state.pubmed_error:
                st.warning("Поиск PubMed временно недоступен. Попробуйте позже.")
            if state.pubmed_results is not None:
                total, publications = state.pubmed_results
                if total == 0:
                    st.info("Найдено 0 публикаций. Сформулируйте вопрос иначе — например, укажите название препарата или группы препаратов.")
                else:
                    st.caption(f"Найдено {total}. Показано {len(publications)} по релевантности.")
                    for publication in publications:
                        st.text(publication["title"])
                        types = ", ".join(publication["types"]) or "Тип не указан"
                        st.caption(f"{publication['year'] or 'Год не указан'} · {types} · PMID {publication['pmid']}")
                        st.link_button("Открыть в PubMed", publication["url"])

if state.harness:
    harness = state.harness
    if state.result and not state.result["stop"] and harness.row:
        # A sidebar result belongs to the submitted values, not to subsequent edits.
        if demo == harness.calculation_input:
            with sidebar_result.container():
                st.metric("рСКФ", f"{harness.calculation['value']} {harness.calculation['unit']}")
                st.caption(f"{harness.row['code']} · {harness.row['row']}")
        if not state.standalone_calculation:
            st.subheader("Результаты MCP")
            st.write(f"рСКФ {harness.calculation['value']} {harness.calculation['unit']}")
            st.text(f"Код {harness.row['code']} · Строка учебной таблицы рСКФ: {harness.row['row']}")
    if not state.standalone_calculation:
        with st.expander("Найденные фрагменты", expanded=True):
            if not harness.hits:
                st.caption("Фрагментов нет.")
            for item in harness.hits:
                status = "актуальная" if item["current"] else "архивная"
                st.markdown(f"**{item['id']}** · {item['source']} · {item['version']} · {status} · сходство {item['similarity']:.4f}")
                st.write(item["text"])
                st.markdown(f"[Документ]({item['url']})")
    with st.expander("Трасса JSONL"):
        if harness.trace.exists():
            st.code(harness.trace.read_text(encoding="utf-8"), language="json")
