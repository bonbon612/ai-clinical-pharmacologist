"""Streamlit entry point for the final part of the clinical pharmacology project."""
import asyncio
import uuid

import streamlit as st

from practice3.egfr_request import is_calculation_request
from practice3.harness import Harness
from practice3.pubmed_client import search_publications
from practice3.pubmed_query import build_pubmed_query

st.set_page_config(page_title="Лекарства при ХБП")
st.title("Справочный чат по применению лекарств при хронической болезни почек")
st.info("Учебный справочник. Ответы не предназначены для решений о диагностике и лечении.")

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

with st.sidebar:
    st.subheader("Поиск по базе")
    minimum = st.slider("Минимальное сходство", 0.0, 1.0, 0.12, 0.01)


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
            elif not state.result["stop"] and state.harness.row:
                calculation, row = state.harness.calculation, state.harness.row
                number = f"{calculation['value']:.1f}".replace(".", ",")
                state.history.append(("calculation", (
                    f"рСКФ {number} {calculation['unit']}\n"
                    f"Код {row['code']} · Строка учебной таблицы: {row['row']}"
                )))


if question := st.chat_input("Задайте вопрос или напишите «Рассчитай учебную рСКФ»", disabled=bool(state.waiting)):
    state.history.append(("user", question))
    state.result = None
    state.pubmed_results = None
    state.pubmed_error = False
    state.harness = Harness(state.reference_session)
    state.pending = state.harness.run(question, minimum)
    advance()

if state.waiting:
    st.warning(f"Шаг {state.waiting} приостановлен. Требуется подтверждение расчёта.")
    if state.waiting == "calculate_egfr":
        args = state.harness.calculation_arguments
        sex = "мужской" if args["sex"] == "male" else "женский"
        creatinine = str(args["creatinine"]).replace(".", ",")
        st.caption(f"Возраст: {args['age']} лет · Пол: {sex} · Креатинин: {creatinine} мг/дл")
    yes, no = st.columns(2)
    if yes.button("Подтвердить расчёт"):
        advance(True)
        st.rerun()
    if no.button("Отклонить"):
        advance(False)
        st.rerun()

for role, content in state.history:
    with st.chat_message("assistant" if role == "calculation" else role):
        if role in {"user", "calculation"}:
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
    if not is_calculation_request(next(text for role, text in reversed(state.history) if role == "user")):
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
