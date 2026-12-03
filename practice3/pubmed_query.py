"""Build PubMed queries exclusively from a local vocabulary."""
import re

from .drug_label_request import normalize_drug_spelling

CKD = '"Renal Insufficiency, Chronic"[mh] OR "chronic kidney disease"[tiab] OR CKD[tiab]'
ARTICLE_TYPES = 'guideline[pt] OR "practice guideline"[pt] OR systematic[sb] OR "meta-analysis"[pt]'
DIALYSIS = 'dialysis[ti] OR hemodialysis[ti] OR haemodialysis[ti] OR "Renal Dialysis"[majr]'
NON_DIALYSIS_TITLES = '"non-dialysis"[ti] OR nondialysis[ti] OR "not on dialysis"[ti] OR "not requiring dialysis"[ti]'

# Each expression recognizes a concept locally. Only the fixed right-hand
# strings may be sent over the network, never any matched user substring.
DRUGS = (
    (r"метформин\w*|metformin|глюкофаж\w*|glucophage", 'metformin[tiab] OR Metformin[mh]'),
    (r"глифлозин\w*|sglt[- ]?2|инглт[- ]?2|ин глт[- ]?2|глюкозо.натриев\w* котранспортер\w*",
     '"SGLT2 inhibitor*"[tiab] OR "SGLT-2 inhibitor*"[tiab] OR gliflozin*[tiab]'),
    (r"дапаглифлозин\w*|dapagliflozin|форсиг\w*|farxiga|forxiga", 'dapagliflozin[tiab]'),
    (r"эмпаглифлозин\w*|empagliflozin|джардинс\w*|jardiance", 'empagliflozin[tiab]'),
    (r"нпвс|нпвп|нсаид|nsaids?|нестероидн\w* противовоспалительн\w*",
     '"Anti-Inflammatory Agents, Non-Steroidal"[mh] OR NSAID*[tiab]'),
    (r"ибупрофен\w*|ibuprofen|нурофен\w*", 'ibuprofen[tiab] OR Ibuprofen[mh]'),
    (r"парацетамол\w*|paracetamol|acetaminophen", 'acetaminophen[tiab] OR paracetamol[tiab]'),
    (r"варфарин\w*|warfarin", 'warfarin[tiab] OR Warfarin[mh]'),
    (r"апиксабан\w*|apixaban|эликвис\w*|eliquis", 'apixaban[tiab]'),
    (r"антикоагулянт\w*|anticoagulant\w*", 'anticoagulant*[tiab] OR Anticoagulants[mh]'),
    (r"финеренон\w*|finerenone", 'finerenone[tiab]'),
    (r"семаглутид\w*|semaglutide", 'semaglutide[tiab]'),
    (r"аспирин\w*|aspirin", 'aspirin[tiab] OR Aspirin[mh]'),
    (r"амоксициллин\w*|amoxicillin", 'amoxicillin[tiab] OR Amoxicillin[mh]'),
    (r"омепразол\w*|omeprazole", 'omeprazole[tiab] OR Omeprazole[mh]'),
    (r"аторвастатин\w*|atorvastatin", 'atorvastatin[tiab]'),
    (r"лозартан\w*|losartan", 'losartan[tiab] OR Losartan[mh]'),
    (r"гпп[- ]?1|glp[- ]?1", '"GLP-1 receptor agonist*"[tiab] OR "glucagon-like peptide 1 receptor agonist*"[tiab]'),
)

TOPICS = (
    (r"доз\w*|dosage|dosing", '"dose adjustment"[tiab] OR dosing[tiab]'),
    (r"нефротоксич\w*|nephrotoxic\w*", 'nephrotoxicity[tiab] OR nephrotoxic[tiab]'),
    (r"контраст\w*|йодсодержащ\w*|contrast", '"Contrast Media"[mh] OR "contrast media"[tiab]'),
    (r"полипрагмаз\w*|polypharmacy|взаимодейств\w*|сочетани\w*",
     'Polypharmacy[mh] OR polypharmacy[tiab] OR "Drug Interactions"[mh] OR "drug interaction*"[tiab]'),
    (r"безрецептур\w*|добавк\w*|бады|over.the.counter", '"Nonprescription Drugs"[mh] OR "over-the-counter"[tiab] OR "Dietary Supplements"[mh]'),
    (r"мониторинг\w*|контрол\w*|monitoring", 'monitoring[tiab]'),
    (r"цистатин\w*|cystatin", '"Cystatin C"[mh] OR "cystatin C"[tiab]'),
    (r"витамин\w* [bв]12|b12", '"Vitamin B 12"[mh] OR "vitamin B12"[tiab]'),
    (r"возобнов\w*|отмен\w*|discontinuation", '"drug discontinuation"[tiab] OR "drug withdrawal"[tiab]'),
)
QUALIFIERS = (
    (r"диализ\w*|гемодиализ\w*|dialysis|hemodialysis|haemodialysis", DIALYSIS),
    (r"диабет\w* (?:2|второго) тип\w*|диабет\w* 2|сд\s?2|type 2 diabetes|t2dm",
     '"Diabetes Mellitus, Type 2"[mh] OR "type 2 diabetes"[tiab]'),
    (r"без диабет\w*|без сахарного диабет\w*|без сд\s?2|without diabetes|недиабетическ\w*",
     '"without diabetes"[tiab] OR "non-diabetic"[tiab] OR nondiabetic[tiab]'),
    (r"беременн\w*|pregnan\w*", 'Pregnancy[mh] OR pregnan*[tiab]'),
    (r"трансплантац\w* поч\w*|kidney transplant\w*", '"Kidney Transplantation"[mh] OR "kidney transplant*"[tiab]'),
    (r"дет(?:и|ей|ям|ьми|ях|ск\w*)|педиатр\w*|pediatric\w*|paediatric\w*", 'Child[mh] OR pediatric*[tiab] OR paediatric*[tiab]'),
    (r"пожил\w*|older adult\w*", 'Aged[mh] OR "older adult*"[tiab]'),
    (r"без (?:гемо)?диализ\w*|не (?:получа\w*|наход\w* на) (?:гемо)?диализ\w*|nondialysis|non-dialysis|not on dialysis",
     '"non-dialysis"[tiab] OR nondialysis[tiab] OR "not on dialysis"[tiab]'),
)


def normalize(text):
    return re.sub(r"[‐‑–—]", "-", text.casefold().replace("ё", "е"))


def terms_in(question, vocabulary):
    question = normalize(question)
    return [clause for pattern, clause in vocabulary if re.search(rf"\b(?:{pattern})\b", question)]


def qualifiers_in(question):
    qualifiers = terms_in(question, QUALIFIERS)
    # Do not require the positive condition when the question excludes it.
    for positive, negative in [(1, 2), (0, 7)]:
        if QUALIFIERS[negative][1] in qualifiers and QUALIFIERS[positive][1] in qualifiers:
            qualifiers.remove(QUALIFIERS[positive][1])
    return qualifiers


def build_pubmed_query(question):
    question = normalize_drug_spelling(question)
    drugs = terms_in(question, DRUGS)
    topics = terms_in(question, TOPICS)
    if not (drugs or topics):
        return None
    qualifiers = qualifiers_in(question)
    query = " AND ".join(f"({clause})" for clause in [*drugs, *topics, CKD, *qualifiers, ARTICLE_TYPES])
    if DIALYSIS in qualifiers:
        # A passing mention in the abstract often describes an excluded population.
        query += f" NOT ({NON_DIALYSIS_TITLES})"
    return query
