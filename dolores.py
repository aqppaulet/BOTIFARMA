"""Reconoce consultas de dolor y formula preguntas sobre la zona afectada."""

import re


SINTOMA = (
    r"(?:(?:dolor(?:es)?|punzadas?)(?: muy fuertes?| intens[oa]s?)?(?: (?:de|del|en|al))?|"
    r"me (?:duele[n]?|arde[n]?|molesta[n]?|punza[n]?|late[n]?|pesa[n]?|raspa|tironea)|"
    r"(?:siento )?molestias?(?: (?:de|en))?|ardor (?:de|en))"
)
ANTES_DE_ZONA = SINTOMA + r" (?:(?:todos?|todas?|una?|la|los|las|el|mi|mis|al|en|entre|dentro|de|del) ){0,4}"
ZONAS = {
    "cabeza": (
        r"cabesa|cabeza|sien(?:es)?|frente",
        r"cefaleas?",
        r"cabeza (?:adolorida|pesada)",
    ),
    "espalda": (
        r"espalda|espalada|cintura|zona lumbar|parte baja de la espalda|debajo de la cintura",
        r"lumbago|lumbalgia|dolor lumbar",
        r"espalda (?:adolorida|cargada)",
    ),
    "garganta": (
        r"garganta|gaganta|tragar",
        r"carraspera",
        r"garganta (?:irritada|adolorida)",
    ),
    "menstrual": (
        r"menstrual|de regla|del periodo",
        r"(?:colicos?|calambres?|dolor(?:es)?)\b[^.!?\n]{0,55}\b"
        r"(?:menstrua\w*|(?:la|mi) regla|(?:el|del|mi) periodo)",
        "",
    ),
    "abdomen": (
        r"abdomen|abdominal|estomago|barriga|panza|(?:bajo )?vientre|boca del estomago|"
        r"(?:por encima|debajo|alrededor) del ombligo",
        r"retortijones?",
        r"(?:panza|barriga|vientre) me (?:duele|arde|molesta)",
    ),
    "dental": (
        r"muelas?|mela|molar(?:es)?|dientes?|encias?",
        r"sensibilidad dental",
        r"(?:muelas?|dientes?|encias?) (?:adolorid[oa]s?|me duele[n]?)",
    ),
    "oido": (
        r"oidos?|orejas?",
        "",
        r"oidos? (?:tapados?|adoloridos?)(?: y me duele)?",
    ),
    "cuello": (
        r"cuello|nuca|regi[oó]n cervical|cervical",
        r"dolor cervical",
        r"cuello (?:cargado|adolorido|tieso)",
    ),
    "hombro": (r"hombros?", "", r"hombros? (?:cargados?|adoloridos?)"),
    "extremidades": (
        r"articulaci(?:on|ones)|rodillas?|tobillos?|munecas?|piernas?|brazos?|"
        r"tal(?:on|ones)|pies?|dedos?|caderas?|codos?",
        r"dolor articular",
        "",
    ),
}
PATRONES = {
    zona: re.compile(r"\b(?:" + "|".join(
        part for part in (ANTES_DE_ZONA + "(?:" + lugar + ")", directo, estado) if part
    ) + r")\b")
    for zona, (lugar, directo, estado) in ZONAS.items()
}
NEGACION = re.compile(
    r"\b(?:sin|no|ya no|tampoco|nunca)\s+(?:(?:me|le|tengo|tiene|siento|siente|"
    r"hay|presento|presenta|es|he|ha|ni|ningun[oa]?|much[oa]|la|el|un[oa]?|los|las)\s+){0,5}$"
)
MENCION_MENSTRUAL = re.compile(r"\b(?:menstrua\w*|regla|periodo)\b")
TIEMPO_TRANSCURRIDO = (
    r"(?:desde\s+(?:ayer|hoy|anoche|esta manana)|"
    r"(?:desde\s+)?hace\s+(?:medio|media|\d+|un[oa]?|dos|tres|cuatro|cinco|varias?|varios)"
    r"\s+(?:minutos?|horas?|dias?|semanas?|mes(?:es)?|anos?)|"
    r"(?:empezo|comenzo)\s+(?:ayer|hoy|anoche|esta manana))"
)
DURACION = re.compile(r"\b" + TIEMPO_TRANSCURRIDO + r"\b")
SOLO_DURACION = re.compile(
    r"[¿¡\s]*(?:(?:me\s+)?(?:empezo|comenzo)\s+|llevo\s+)?"
    + TIEMPO_TRANSCURRIDO + r"[.!?\s]*"
)

PREGUNTAS = {
    "abdomen": ("el dolor abdominal", "¿En qué parte del abdomen lo sientes? ¿Has tenido vómitos o fiebre?"),
    "dental": ("el dolor de dientes o encías", "¿Duele al masticar o con frío o calor? ¿Hay hinchazón?"),
    "oido": ("el dolor de oído", "¿Es en uno o en ambos oídos? ¿Has notado secreción o cambios en la audición?"),
    "cuello": ("el dolor de cuello", "¿Apareció después de un golpe o empeora al girar la cabeza?"),
    "hombro": ("el dolor de hombro", "¿Apareció después de un golpe o empeora al mover el brazo?"),
    "extremidades": ("el dolor en una articulación o extremidad", "¿Hubo algún golpe? ¿Hay hinchazón o dificultad para mover la zona?"),
    "menstrual": ("el dolor menstrual", "¿Se parece al de otros ciclos? ¿Has notado un cambio en el sangrado?"),
}


def mencionado(patron, mensaje):
    return any(not NEGACION.search(mensaje[:match.start()]) for match in patron.finditer(mensaje))


def localizar_dolor(mensaje):
    # El último turno con un dolor explícito prevalece sobre los detalles anteriores.
    for turno in reversed(mensaje.splitlines()):
        # Un conector puede introducir un síntoma distinto, con su propia negación.
        for frase in re.split(r"[,;.!?]|\bpero\b", turno):
            if not frase.strip():
                continue
            for zona, patron in PATRONES.items():
                if mencionado(patron, frase):
                    if zona == "abdomen" and mencionado(MENCION_MENSTRUAL, frase):
                        return "menstrual"
                    return zona
    return None


def orientar_dolor(zona, mensaje):
    etiqueta, pregunta = PREGUNTAS[zona]
    duracion = "" if DURACION.search(mensaje) else " ¿Desde cuándo empezó?"
    return f"Para orientarte sobre {etiqueta}, necesito algunos detalles. {pregunta}{duracion}"
