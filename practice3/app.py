"""Streamlit entry point for the final part of the clinical pharmacology project."""
import json
import uuid

import streamlit as st

from practice3.harness import Harness

st.set_page_config(page_title="Метформин при ХБП")
st.title("Справочный чат «Метформин при ХБП»")
st.info("Учебный справочник. Используйте вымышленные данные. Ответы не предназначены для решений о диагностике и лечении.")

state = st.session_state
if "reference_session" not in state:
    state.reference_session = uuid.uuid4().hex
    state.history = []
    state.harness = None
    state.pending = None
    state.waiting = None
    state.result = None

with st.sidebar:
    minimum = st.slider("Минимальное сходство", 0.0, 1.0, 0.12, 0.01)
    demo = None
    if st.checkbox("Учебный расчёт рСКФ через MCP"):
        demo = {
            "age": st.number_input("Возраст, лет", 18, 120, 67),
            "sex": st.selectbox("Пол для формулы", ["male", "female"],
                                format_func={"male": "Мужской", "female": "Женский"}.get),
            "creatinine": st.number_input("Креатинин, мг/дл", 0.2, 20.0, 1.5, 0.1),
        }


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


if question := st.chat_input("Задайте справочный вопрос", disabled=bool(state.waiting)):
    state.history.append(("user", question))
    state.result = None
    state.harness = Harness(state.reference_session)
    state.pending = state.harness.run(question, minimum, demo)
    advance()

if state.waiting:
    st.warning(f"Шаг {state.waiting} приостановлен. Требуется подтверждение расчёта.")
    yes, no = st.columns(2)
    if yes.button("Подтвердить расчёт"):
        advance(True)
        st.rerun()
    if no.button("Отклонить"):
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

if state.harness:
    harness = state.harness
    if state.result and not state.result["stop"] and harness.row:
        st.subheader("Результаты MCP")
        st.write(f"рСКФ {harness.calculation['value']} {harness.calculation['unit']}")
        st.write(f"Код {harness.row['code']} · Строка {harness.row['row']}")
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
