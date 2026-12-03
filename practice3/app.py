"""Streamlit entry point for the final part of the clinical pharmacology project."""
import uuid

import streamlit as st

from practice3.egfr_request import is_calculation_request, parse_calculation_fields
from practice3.drug_label_request import is_label_request, recognize_products
from practice3.harness import Harness, validate_calculation_arguments

st.set_page_config(page_title="Лекарства при ХБП")
# Keep the viewport still when new messages move the browser's scroll anchor.
st.html("<style>#stMain { overflow-anchor: none; }</style>")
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
state.setdefault("reference_harness", None)
state.setdefault("label_lookup", False)
state.setdefault("reference_result", state.result)
state.setdefault("reference_hits", state.harness.hits if state.harness else [])
state.setdefault("question_number", 0)

with st.sidebar:
    st.subheader("Поиск по базе")
    minimum = st.slider("Минимальное сходство", 0.0, 1.0, 0.12, 0.01)

before_fragments = st.container()
product_actions = st.container()
fragments_view = st.empty()
after_fragments = st.container()


def show_fragments(hits):
    with fragments_view.container(), st.expander("Найденные фрагменты", key=f"fragments-{state.question_number}"):
        if not hits:
            st.caption("Фрагментов нет.")
        for item in hits:
            status = "актуальная" if item["current"] else "архивная"
            st.markdown(f"**{item['id']}** · {item['source']} · {item['version']} · {status} · сходство {item['similarity']:.4f}")
            st.write(item["text"])
            st.markdown(f"[Документ]({item['url']})")


def advance(response=None):
    """Continue the same harness run with form values or a decision."""
    with st.spinner("Обработка запроса…"):
        try:
            state.waiting = state.pending.send(response)
        except StopIteration as finished:
            state.result = finished.value
            if not state.label_lookup:
                state.reference_result = state.result
                state.reference_hits = state.harness.hits
                state.reference_harness = state.harness
            state.waiting = state.pending = None
            if state.result["answer"]:
                sources = {row["id"]: row for row in state.harness.hits}
                state.history.append(("assistant", [
                    (text.rsplit(" [", 1)[0], id, sources[id]["url"])
                    for text, id in zip(state.result["answer"], state.result["citations"])
                ]))
            elif not state.result["stop"] and state.harness.calculation:
                calculation = state.harness.calculation
                number = f"{calculation['value']:.1f}".replace(".", ",")
                state.history.append(("calculation", f"рСКФ {number} {calculation['unit']}"))
            elif not state.result["stop"] and state.harness.drug_label:
                state.history.append(("drug_label", state.harness.drug_label))


def start(question, label_product=None):
    state.result = None
    state.label_lookup = label_product is not None
    if not state.label_lookup:
        state.reference_result = None
        state.reference_hits = []
        state.reference_harness = None
    state.harness = Harness(state.reference_session)
    state.pending = state.harness.run(question, minimum, label_product=label_product, on_hits=show_fragments)
    advance()


# Use the explicit bottom container to pin the input without chat auto-scroll.
submitted_question = st.bottom.chat_input(
    "Задайте вопрос, рассчитайте рСКФ или найдите инструкцию", disabled=bool(state.waiting),
)
if submitted_question:
    state.question_number += 1
    state.history.append(("user", submitted_question))
    start(submitted_question)
    if state.waiting == "calculation_inputs":
        st.rerun()


def product_description(args):
    forms = {"tablet": "таблетки", "immediate_release_tablet": "обычные таблетки",
             "extended_release_tablet": "пролонгированные таблетки", "capsule": "капсулы"}
    description = [args["identifier"]]
    if args["strength_mg"] is not None:
        description.append(f"{args['strength_mg']:g} мг")
    if args["form"]:
        description.append(forms[args["form"]])
    return " · ".join(description)


if state.waiting == "calculation_inputs":
    with after_fragments.form(key=f"egfr-form-{state.question_number}"):
        age = st.text_input("Возраст, лет", placeholder="67")
        sex = st.selectbox("Пол", ["Мужской", "Женский"], index=None, placeholder="Выберите пол")
        creatinine = st.text_input("Креатинин, мг/дл", placeholder="1,5")
        actions = st.columns(2)
        calculate = actions[0].form_submit_button("Рассчитать рСКФ")
        cancel = actions[1].form_submit_button("Отмена")
        if calculate:
            try:
                arguments = parse_calculation_fields(age, sex or "", creatinine)
                validate_calculation_arguments(arguments)
            except ValueError as exc:
                st.warning(str(exc))
            else:
                advance(arguments)
                # Submitting the form is the user's approval of these values.
                if state.waiting == "calculate_egfr":
                    advance(True)
                st.rerun()
        if cancel:
            advance()
            st.rerun()
elif state.waiting:
    confirmation = "Подтвердить расчёт"
    if state.waiting == "calculate_egfr":
        st.warning("Шаг calculate_egfr приостановлен. Подтвердите параметры расчёта рСКФ.")
        args = state.harness.calculation_arguments
        sex = "мужской" if args["sex"] == "male" else "женский"
        creatinine = str(args["creatinine"]).replace(".", ",")
        st.caption(f"Возраст: {args['age']} лет · Пол: {sex} · Креатинин: {creatinine} мг/дл")
    elif state.waiting == "find_drug_label":
        st.warning("Шаг find_drug_label приостановлен. Подтвердите поиск в RxNorm и DailyMed.")
        st.text(product_description(state.harness.drug_label_arguments))
        confirmation = "Подтвердить поиск"
    yes, no = st.columns(2)
    if yes.button(confirmation):
        advance(True)
        st.rerun()
    if no.button("Отклонить"):
        advance(False)
        st.rerun()

def show_drug_label(result, active_selection=None):
    status = result["status"]
    if status == "clarify":
        choices = {option["rxcui"]: f"RxCUI {option['rxcui']} · {option['name']}" for option in result["options"]}
        if active_selection is None:
            for label in choices.values():
                st.text(label)
            return
        with st.form(key=f"rxnorm-selection-{active_selection}"):
            selected = st.radio("Выберите форму с инструкцией в DailyMed", choices, index=None, format_func=choices.__getitem__)
            if st.form_submit_button("Найти инструкцию в DailyMed"):
                if selected is None:
                    st.warning("Выберите одну запись из списка.")
                    return
                state.result = None
                state.label_lookup = True
                state.harness = Harness(state.reference_session)
                state.pending = state.harness.run_label_selection(result, selected)
                advance()
                # The form explicitly authorizes the search for the selected product.
                if state.waiting == "find_drug_label":
                    advance(True)
                st.rerun()
        return
    if status == "specify_product":
        st.write("Этот RxCUI обозначает вещество. Укажите RxCUI конкретной формы препарата или введите название с дозировкой и формой.")
        return
    if status == "not_found":
        st.write("В DailyMed не найдено подтверждённых инструкций для этого запроса.")
        return
    drug = result["drug"]
    if result.get("selection") == "corpus":
        st.text(drug["name"])
        st.caption(f"Инструкция из корпуса · RxCUI для проверки {drug['rxcui']}")
    else:
        st.text(f"{drug['name']} · RxCUI {drug['rxcui']}")
        st.caption(f"Найдено инструкций DailyMed: {result['total']}. Показано: {len(result['labels'])}.")
    for label in result["labels"]:
        with st.container(border=True):
            st.text(label["title"])
            st.caption(f"SET ID {label['set_id']}")
            st.link_button(
                "Открыть в DailyMed",
                f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={label['set_id']}",
            )


last_user_index = max((index for index, (role, _) in enumerate(state.history) if role == "user"), default=-1)
for index, (role, content) in enumerate(state.history):
    area = before_fragments if index <= last_user_index else after_fragments
    with area.chat_message("user" if role == "user" else "assistant"):
        if role in {"user", "calculation"}:
            st.text(content)
        elif role == "drug_label":
            selectable = index == len(state.history) - 1 and index > last_user_index and not state.waiting
            show_drug_label(content, index if selectable else None)
        else:
            for passage, id, url in content:
                st.write(passage)
                st.markdown(f"[{id}]({url})")

if state.label_lookup and state.result and state.result["stop"]:
    stop = state.result["stop"]
    st.warning(f"{stop['reason']} · Шаг {stop['step']}")

if state.reference_result and state.reference_result["stop"]:
    stop = state.reference_result["stop"]
    st.warning(f"{stop['reason']} · Шаг {stop['step']}")
    if stop["reason"] == "Нет в базе" and stop["step"] in {"search", "generate_answer"}:
        reference = state.reference_harness
        query = reference.publication_query if reference else None
        if query is None:
            st.caption("Для поиска в PubMed уточните название препарата, группы или тему вопроса.")
        else:
            with st.expander("Поисковый запрос PubMed", key=f"pubmed-query-{state.question_number}"):
                st.code(query, language=None, wrap_lines=True)
            with st.expander("Публикации PubMed", key=f"pubmed-publications-{state.question_number}"):
                if reference.publications is None and st.button("Найти публикации в PubMed", disabled=bool(state.waiting)):
                    with st.spinner("Поиск публикаций…"):
                        reference.search_sources()
                    st.rerun()
                if reference.publication_error:
                    st.warning("Поиск PubMed временно недоступен. Попробуйте позже.")
                if reference.publications is not None:
                    total, publications = reference.publications
                    if total == 0:
                        st.info("Найдено 0 публикаций. Сформулируйте вопрос иначе — например, укажите название препарата или группы препаратов.")
                    else:
                        st.caption(f"PubMed · Найдено {total}. Показано {len(publications)} по релевантности.")
                        for publication in publications:
                            st.text(publication["title"])
                            types = ", ".join(publication["types"]) or "Тип не указан"
                            st.caption(f"{publication['year'] or 'Год не указан'} · {types} · PMID {publication['pmid']}")
                            st.link_button("Открыть в PubMed", publication["url"])

if state.harness:
    harness = state.harness
    question = next(text for role, text in reversed(state.history) if role == "user")
    stop = state.reference_result["stop"] if state.reference_result else None
    scope_blocked = stop and stop["step"] == "scope" and stop["reason"] != "Нет в базе"
    if not (is_calculation_request(question) or is_label_request(question)):
        if not state.waiting and not scope_blocked:
            for index, product in enumerate(recognize_products(question)):
                if product_actions.button(f"Открыть инструкцию · {product_description(product)}", key=f"instruction-{index}"):
                    start(question, label_product=product)
                    st.rerun()
        if not submitted_question and (not stop or stop["step"] != "scope"):
            show_fragments(state.reference_hits)
    with st.expander("Трасса JSONL", key=f"trace-{state.question_number}"):
        if harness.trace.exists():
            st.code(harness.trace.read_text(encoding="utf-8"), language="json")
