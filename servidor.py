import argparse
import csv
import json
import os
import re
import sqlite3
import sys
import unicodedata
from contextlib import closing
from decimal import Decimal
from getpass import GetPassWarning, getpass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlsplit
from warnings import catch_warnings, simplefilter

from dolores import DURACION, PREGUNTAS, SOLO_DURACION, localizar_dolor, mencionado, orientar_dolor
from interpretacion import GEMINI_MODEL, GROQ_MODEL, interpret
from reglas_catalogo import PRODUCTOS_POR_REGLA, REGLA_POR_SKU

ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "inventario.db"
CATALOG_SOURCE = ROOT / "catalogo.csv"
PAGE_SIZE = 30
CHAT_PRODUCT_LIMIT = 20
DEMO_SKUS = ("VC01", "VD03", "OM03", "MG01", "PS50", "JS01", "GA01", "CR01")
USE_REVIEW_URL = "https://www.digemid.minsa.gob.pe/FichasTecnicas/"

PRODUCTS = [
    ("VC01", "Vitamina C", "Vitaminas", "30 tabletas", 2490, 12, "vitamina c|ascorbico"),
    ("VD03", "Vitamina D3", "Vitaminas", "60 cápsulas", 3590, 4, "vitamina d3|vitamina d|d3"),
    ("OM03", "Omega 3", "Suplementos", "60 cápsulas", 4590, 0, "omega 3|omega"),
    ("MG01", "Magnesio", "Suplementos", "60 cápsulas", 3290, 9, "magnesio"),
    ("PS50", "Protector solar FPS 50", "Cuidado personal", "50 ml", 3990, 6, "protector solar|bloqueador|fps 50"),
    ("JS01", "Jabón suave", "Cuidado personal", "90 g", 890, 15, "jabon suave|jabon"),
    ("GA01", "Gasas estériles", "Botiquín", "10 unidades", 650, 18, "gasas esteriles|gasas|gasa"),
    ("CR01", "Curitas", "Botiquín", "20 unidades", 750, 2, "curitas|curita|apósitos adhesivos"),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS productos (
    sku TEXT PRIMARY KEY,
    nombre TEXT NOT NULL,
    categoria TEXT NOT NULL,
    presentacion TEXT NOT NULL,
    precio_centimos INTEGER NOT NULL CHECK (precio_centimos >= 0),
    stock INTEGER NOT NULL CHECK (stock >= 0),
    alias TEXT NOT NULL
)
"""
IMPORT_SCHEMA = """
CREATE TABLE IF NOT EXISTS catalogo_importado (
    sku TEXT PRIMARY KEY REFERENCES productos(sku),
    cantidad_reportada TEXT NOT NULL
)
"""


def connect():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def initialize():
    with closing(connect()) as conn, conn:
        conn.execute(SCHEMA)
        conn.execute(IMPORT_SCHEMA)
        conn.executemany("INSERT OR IGNORE INTO productos VALUES (?, ?, ?, ?, ?, ?, ?)", PRODUCTS)
        if CATALOG_SOURCE.is_file():
            with CATALOG_SOURCE.open(encoding="utf-8", newline="") as source:
                rows = list(csv.DictReader(source))
            conn.executemany(
                "INSERT OR IGNORE INTO productos VALUES (?, ?, ?, ?, ?, ?, ?)",
                ((row["sku"], row["nombre"], "Catálogo", row["unidad"], int(row["precio_centimos"]),
                  float(max(Decimal(0), Decimal(row["cantidad"]))), "") for row in rows),
            )
            conn.executemany(
                "INSERT OR IGNORE INTO catalogo_importado VALUES (?, ?)",
                ((row["sku"], row["cantidad"]) for row in rows),
            )


def inventory():
    with closing(connect()) as conn:
        demo_placeholders = ", ".join("?" for _ in DEMO_SKUS)
        return [dict(row) for row in conn.execute(f"""
            SELECT productos.*, catalogo_importado.cantidad_reportada FROM productos
            LEFT JOIN catalogo_importado USING (sku)
            WHERE catalogo_importado.sku IS NOT NULL OR productos.sku NOT IN ({demo_placeholders})
                OR NOT EXISTS (SELECT 1 FROM catalogo_importado)
            ORDER BY nombre COLLATE NOCASE, productos.sku
        """, DEMO_SKUS)]


def public_product(product):
    data = {key: value for key, value in product.items() if key not in ("alias", "cantidad_reportada")}
    reported = product.get("cantidad_reportada")
    if reported and reported.startswith("-"):
        data["saldo_reportado"] = reported
    rule = REGLA_POR_SKU.get(product["sku"].upper())
    if rule:
        data.update(uso=PRODUCTOS_POR_REGLA[rule]["uso"], fuente_uso=PRODUCTOS_POR_REGLA[rule]["fuente"])
    else:
        data["fuente_uso"] = USE_REVIEW_URL
    return data


def normalize(value):
    plain = unicodedata.normalize("NFD", value.lower())
    return "".join(char for char in plain if unicodedata.category(char) != "Mn")


def matches(message, phrase):
    phrase = normalize(phrase).strip()
    return bool(phrase and re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", message))


def search_catalog(catalog, query):
    terms = set(re.findall(r"\w+", normalize(query)))
    if not terms:
        return catalog
    return [
        product for product in catalog
        if terms.issubset(re.findall(r"\w+", normalize(
            f"{product['sku']} {product['nombre']} {product['alias']}"
        )))
    ]


def one_typo(first, second):
    if abs(len(first) - len(second)) > 1:
        return False
    if len(first) != len(second):
        shorter, longer = sorted((first, second), key=len)
        mismatch = next((index for index, letters in enumerate(zip(shorter, longer)) if letters[0] != letters[1]), len(shorter))
        return shorter == longer[:mismatch] + longer[mismatch + 1:]
    differences = [index for index, letters in enumerate(zip(first, second)) if letters[0] != letters[1]]
    if len(differences) == 1:
        return True
    if len(differences) == 2:
        left, right = differences
        return right == left + 1 and first[left] == second[right] and first[right] == second[left]
    return False


def typo_distance(word, name):
    """Distancia de edición que también cuenta un intercambio vecino como una errata."""
    if word == name:
        return 0
    if abs(len(word) - len(name)) > 2:
        return 3
    if one_typo(word, name):
        return 1
    previous = list(range(len(name) + 1))
    before_previous = previous
    for row, character in enumerate(word, 1):
        current = [row]
        for column, candidate in enumerate(name, 1):
            edits = min(current[-1] + 1, previous[column] + 1, previous[column - 1] + (character != candidate))
            if row > 1 and column > 1 and character == name[column - 2] and word[row - 2] == candidate:
                edits = min(edits, before_previous[column - 2] + 1)
            current.append(edits)
        before_previous, previous = previous, current
    return previous[-1]


def similar_products(catalog, query):
    terms = set(re.findall(r"\w+", query))
    matches = []
    distances = {}
    for product in catalog:
        names = set(re.findall(r"\w+", normalize(f"{product['nombre']} {product['alias']}")))
        missing = terms - names
        if len(missing) != 1:
            continue
        word = next(iter(missing))
        if not word.isalpha() or len(word) < (4 if len(terms) > 1 else 5):
            continue
        corroborated = len(terms) >= 3 or any(len(term) >= 4 for term in terms - missing)
        best_distance = 3
        for name in names:
            if not name.isalpha() or len(name) < 5:
                continue
            key = (word, name)
            if key not in distances:
                distances[key] = typo_distance(word, name) if corroborated else (1 if one_typo(word, name) else 3)
            distance = distances[key]
            if distance == 1 or (distance == 2 and corroborated):
                best_distance = min(best_distance, distance)
                if best_distance == 1:
                    break
        if best_distance < 3:
            matches.append((best_distance, product))
    matches.sort(key=lambda item: item[0])
    return [product for _, product in matches]


BUDGET = re.compile(
    r"(?P<op>menos de|menor a|por debajo de|hasta|maximo(?: de)?|presupuesto(?: de)?)"
    r"\s*(?:s/\.?\s*)?(?P<amount>\d{1,7}(?:[.,]\d{1,2})?)(?![\d.,])"
)
MEDICAL = re.compile(
    r"\b(dosis|diagnostic\w*|tratamiento|recet\w*|enfermedad)\b|"
    r"\b(que|cual) (puedo |podria |debo )?(tomar|comprar|compro) para\b|"
    r"\b(cuantas|cuantos|como|cuando)\b.{0,25}\btom[ao]\w*\b|"
    r"\b(me duele|me arde|me pica|me siento|me salio|estoy enferm[oa]|"
    r"tengo (?:fiebre|dolor|nauseas|mareos?|vomitos?|picazon|sarpullido)|"
    r"para (?:el dolor|la fiebre|las nauseas|el mareo|la alergia|el estrenimiento)|"
    r"sintomas?|fiebre|nauseas?|mareos?|vomitos?|sarpullido|ardor|acidez|"
    r"alergias?|estrenimiento|comezon|calambres?|hinchazon|dolor (?:abdominal|muscular|de espalda|de oido|de muela))\b"
)
URGENT = re.compile(
    r"\b(dolor (?:en el|de) pecho|presion en el pecho|dificultad para respirar|"
    r"me cuesta respirar|no puedo respirar|me falta el aire|labios (?:azules|morados)|"
    r"desmay\w*|convulsion\w*|confusion|no (?:puedo|puede) hablar|"
    r"dificultad para hablar|debilidad de un lado|rigidez (?:de|en el) cuello|"
    r"sangrado abundante|no (?:para|deja) de sangrar|"
    r"(?:diarrea|heces|vomitos?) con sangre|vomit(?:e|o|a|ando) sangre|"
    r"sangre en (?:el|mi|su) vomito|no (?:puedo|puede) retener liquidos|"
    r"dolor (?:abdominal|de (?:estomago|barriga)) (?:intenso|muy fuerte)|"
    r"(?:dolor de cabeza|me duele (?:la )?cabeza) (?:repentinamente|repentino|subito|muy fuerte|intenso|de golpe)|"
    r"peor dolor de cabeza)\b"
)
HEADACHE = re.compile(r"\b(cefalea|dolor de cabeza|me duele (?:la )?cabeza)\b")
MIGRAINE = re.compile(r"\bmigranas?\b")
HEADACHE_EMERGENCY = re.compile(
    r"\b(empezo de golpe|empezo de repente|inicio subito|perdi (?:la )?vision|"
    r"migrana (?:subita|repentina)|vision doble repentina|se me durmio (?:la cara|un brazo|una pierna))\b"
)
FEVER = re.compile(r"\bfiebre\b")
FEVERISH = re.compile(r"\b(me siento calient[ea]|siento el cuerpo caliente|tengo calentura|tengo temperatura alta)\b")
FEVER_FOLLOWUP = re.compile(
    r"\s*[¿¡]?(?:y\s+)?(?:dame algo|que (?:puedo|podria|debo) (?:tomar|hacer)|"
    r"tienes algo|hay algo|algo|como hago)\s+para\s+(?:bajarl[oa]|bajar (?:la fiebre|la temperatura))[.!?¡¿\s]*"
)
TEMPERATURE = re.compile(
    r"(?:^|\bfiebre de\s+|\btemperatura de\s+)(?:\s*[¿¡]?(?:tengo |me sale |me dio )?)"
    r"(?P<value>3[5-9]|4[0-4])(?P<fraction>[.,]\d+)?"
    r"(?:\s*(?:°\s*c?|grados(?: centigrados)?|c))?(?!\d|[.,]\d|\s*(?:°\s*)?f\b)"
    r"(?=$|[\s.,!?])"
)
OTHER_OPTION = re.compile(
    r"^[¿¡\s]*(?:y\s+)?(?:algo|otra cosa|otra opcion|otro producto|otra alternativa|"
    r"otro medicamento|otra pastilla|uno|una|que hay)\s+"
    r"(?:distint[oa]|mejor|mas (?:fuerte|potente|efecti(?:v|b)[oa]|eficaz))\b"
    r"|^[¿¡\s]*(?:y\s+)?(?:otra (?:cosa|opcion|alternativa|pastilla)|otro (?:producto|medicamento)|"
    r"algo distinto|no me (?:funciono|hizo efecto|sirvio))[.!?¡¿\s]*$"
)
HEALTH_TREATMENT_DETAIL = re.compile(
    r"^[¿¡\s]*(?:si[,\s]+)?(?:ya (?:tome|probe|me diagnosticaron)|(?:es |fue )?mi primera vez|"
    r"me da seguido|tengo (?:nauseas|vomitos)|me molesta la luz)\b"
)
CARE_FOLLOWUP = re.compile(
    r"\s*[¿¡]?(?:y\s+)?cuando (?:debo |deberia |tengo que )?"
    r"(?:consultar|ir al medico|buscar atencion)[.!?¡¿\s]*"
)
FOLLOWUP_ACTIONS = {
    "otra_opcion": "¿Otra opción?",
    "cuando_consultar": "¿Cuándo debo consultar?",
}
COMMON_FOLLOWUPS = (
    (re.compile(r"\s*[¿¡]?(?:y\s+)?(?:para eso que hay|que hay para eso|que hago con eso)[.!?¡¿\s]*$"), "otra_opcion"),
    (re.compile(r"\s*[¿¡]?(?:y\s+)?si (?:sigue igual|no mejora|no se me pasa)[.!?¡¿\s]*$"), "cuando_consultar"),
)
CONTEXT_REFERENCE = re.compile(r"\b(?:eso|esto|aquello|lo mismo|sigue igual)\b|^\s*[¿¡]?y\s+(?:si|para)\b")
KNOWN_MIGRAINE = re.compile(
    r"\b(?:migranas? diagnosticadas?|ya me diagnosticaron(?: migrana\b|(?=[ \t]*(?:[.,!?\n]|y\b|$))))"
)
MIGRAINE_RELIEF_REQUEST = re.compile(
    r"[¿¡\s]*(?:y\s+)?(?:(?:tienes?|tienen|hay|quiero|busco) (?:algo|pastillas?)|"
    r"que (?:puedo tomar|podria tomar|me recomiendas|(?:pastillas|medicamentos) (?:tienes?|tienen|hay))) "
    r"para (?:la )?migrana[.!?\s]*"
)
SYMPTOM_CATALOG = {
    "acidez": (
        re.compile(r"\b(?:acidez|agruras?|ardor de estomago)\b"),
        "¿La acidez es ocasional o te pasa seguido? Si se repite o tienes dificultad para tragar, consulta a un médico.",
    ),
    "estrenimiento": (
        re.compile(r"\b(?:estrenimiento|estrenid[oa]|constipacion)\b"),
        "¿Desde cuándo tienes estreñimiento? Si hay dolor abdominal, vómitos o sangre en las heces, consulta a un profesional de salud.",
    ),
    "alergia_nasal": (
        re.compile(r"\b(?:rinitis alergica|alergia nasal|estornudos? (?:por|de) (?:la )?alergia)\b"),
        "Para la alergia nasal, ¿qué síntomas tienes y desde cuándo? Si tienes dificultad para respirar, busca atención de emergencia.",
    ),
}
MEDICINE_TRIED = re.compile(r"\bya (?:tome|probe)\b")
MEDICINE_TIME = re.compile(r"\b(?:ya (?:tome|probe)[^\n.!?]*(?:hace\s+\w+|a las?\s+\d{1,2}(?::\d{2})?))\b")
BACK_PAIN = re.compile(r"\b(dolor (?:de espalda|lumbar|en la espalda)|me duele (?:la )?espalda|lumbago)\b")
BACK_EMERGENCY = re.compile(
    r"\b(no puedo orinar|dificultad para orinar|perdi (?:el )?control (?:de (?:la orina|la vejiga|los esfinteres)|para orinar)|"
    r"se me escapa la orina|incontinencia|(?:debilidad|entumecimiento) en ambas piernas|"
    r"adormecimiento en (?:la entrepierna|los genitales)|"
    r"se (?:me|le) durmio (?:la entrepierna|la zona genital)|"
    r"(?:entrepierna|zona genital) (?:dormida|adormecida)|"
    r"no (?:siento|siente) (?:la entrepierna|los genitales)|accidente grave)\b"
)
STIFF_NECK = re.compile(
    r"\b(?:rigidez (?:de|en) (?:el )?(?:cuello|nuca)|"
    r"(?:cuello|nuca) (?:rigid[oa]|ties[oa])|"
    r"no (?:puedo|puede) mover (?:el cuello|la nuca)|"
    r"no (?:puedo|puede) moverlo de la rigidez)\b"
)
BACK_REVIEW = re.compile(r"\b(fiebre|caida fuerte|golpe fuerte|debilidad en (?:una|la) pierna|intenso|fuerte|empeora rapidamente)\b")
FLU = re.compile(r"\b(gripe|gripa|influenza)\b")
COMMON_COLD = re.compile(r"\b(resfrios?|resfriad[oa]s?)\b")
COUGH = re.compile(r"\btos\b")
SORE_THROAT = re.compile(
    r"\b(dolor (?:de|en la) garganta|me (?:duele|arde) (?:la )?garganta|"
    r"garganta (?:irritada|adolorida)|me duele (?:al )?tragar|dolor al tragar)\b"
)
NASAL_CONGESTION = re.compile(
    r"\b(congestion nasal|nariz (?:tapada|congestionada)|se me tapo la nariz)\b"
)
THROAT_EMERGENCY = re.compile(
    r"\b(no (?:puedo|puede) (?:ni )?tragar(?!\s+(?:pastillas|tabletas|capsulas))|"
    r"no (?:puedo|puede) pasar (?:la )?saliva|garganta (?:cerrada|apretada))\b"
)
DROOLING = re.compile(r"\b(babeo|estoy babeando)\b")
THROAT_REVIEW = re.compile(
    r"\b(fiebre|me cuesta tragar|dificultad para tragar|placas (?:blancas|en la garganta)|pus|empeora rapidamente)\b"
)
NEGATED_SYMPTOM = re.compile(
    r"\b(?:sin|no)\s+(?:(?:es|tengo|tiene|hay|siento|presento|presenta)\s+)?(?:(?:la|el|una|un)\s+)?$"
)
PARACETAMOL_NOTE = (
    "Si eres adulto, pregunta a un farmacéutico si el paracetamol es adecuado para ti. "
    "Evita combinarlo con otros medicamentos que también lo contengan."
)
NO_DRUG_ALLERGIES = re.compile(
    r"[¿¡\s]*(?:no[,\s]+)?(?:(?:no tengo|no conozco|sin) alergias?"
    r"(?: conocidas?)?(?: (?:a|a los|a ningun) medicamentos?)?"
    r"|no soy alergic[oa] a (?:ningun medicamento|los medicamentos))[.!?\s]*"
)
DRUG_ALLERGY = re.compile(
    r"\b(?:alergi(?:a|as|co|ca|cos|cas)\s+(?:al?|a los|a las)|"
    r"(?:tengo|tiene|si tengo) alergias?|me da alergia)\b"
)
ANALGESIC_RISK = re.compile(
    r"\b(?:ulcera|anticoagulantes?|warfarina|sangrado|gastritis|"
    r"(?:dolor )?intens[oa]|muy fuerte|tome|probe)\b"
)
ANALGESIC_INVENTORY = re.compile(
    r"[¿¡\s]*(?:(?:que\s+)?analgesicos?(?:\s+(?:tienes?|tienen|hay|venden|disponibles?))?"
    r"|(?:tienes?|tienen|hay|venden|busco) analgesicos?)[.!?\s]*"
)
ANALGESIC_ACTIVE = re.compile(
    r"\b(?:paracetamol|acetaminofen|ibuprofeno|naproxeno|diclofenaco|ketoprofeno|"
    r"ketorolaco|metamizol|tramadol)\b"
)
GREETING_PREFIX = re.compile(r"^[¿¡\s]*(?:hola|buenos dias|buenas tardes|buenas noches|buenas)[,.!\s]+")
SOCIAL_REPLIES = (
    (re.compile(r"(?:(?:muy )?bien(?:[,.\s]+gracias)?[,.\s]+)?"
                r"(?:(?:y\s+)?tu(?:\s*,\s*|\s+))?"
                r"(?:como (?:estas?|te encuentras|te va|andas)(?: usted| tu)?|que tal)"
                r"|(?:bien[,.\s]+gracias[,.\s]+)?(?:y )?tu"),
     "Muy bien, gracias por preguntar. ¿Y tú, cómo te sientes?"),
    (re.compile(r"hola|buenos dias|buenas tardes|buenas noches|buenas"),
     "¡Hola! ¿Cómo te sientes hoy? Si algo te molesta, cuéntame. También puedo ayudarte a buscar un producto."),
    (re.compile(r"gracias(?: por tu ayuda)?|muchas gracias|te agradezco"),
     "De nada. Si tienes otra duda o quieres contarme cómo te sientes, aquí estoy."),
    (re.compile(r"(?:me siento|estoy) (?:muy )?mal|no (?:estoy|me siento) bien"),
     "Siento que te sientas así. ¿Qué te preocupa o qué molestia notas?"),
    (re.compile(r"quien eres|que (?:puedes|sabes) hacer|en que me puedes ayudar"),
     "Soy el asistente de Farmacia María Victoria A.S.A. Puedes contarme cómo te sientes o preguntarme por un producto, su precio o disponibilidad."),
)
DIARRHEA = re.compile(r"\b(diarrea|gripe estomacal)\b")
MINOR_WOUND = re.compile(r"\b(me corte|cortadura|raspadura|raspon|herida(?:s)?|corte (?:leve|superficial))\b")
RASH = re.compile(r"\b(erupci(?:on|ones)|sa[lr]pullid[oa]s?|ronchas?|urticaria|dermatitis)\b")
RASH_EMERGENCY = re.compile(
    r"\b(dificultad para tragar|me cuesta tragar|garganta (?:cerrada|apretada)|"
    r"(?:cara|rostro|labios|lengua|ojos) (?:hinchad[oa]s?|inflamad[oa]s?)|"
    r"hinchazon (?:de|en) (?:la |los |el )?(?:cara|rostro|labios|lengua|ojos)|"
    r"se (?:me |le )?hinch(?:a|o|aron) (?:la |los |el )?(?:cara|rostro|labios|lengua|ojos))\b"
)
RASH_RISK = re.compile(
    r"\b(fiebre|ampollas?|pus|dolor intenso|todo el cuerpo|se (?:extiende|esparce) rapid\w*|"
    r"medicamento nuevo|nuevo medicamento)\b"
)
PREVENTION = re.compile(r"\b(prevencion|preven\w+|evitar|evito|proteger\w*|no contagiar\w*)\b")
SUN_EXPOSURE = re.compile(r"\b(sol|rayos uv|quemaduras? solares?|quemarme al sol)\b")
DENTAL_PREVENTION = re.compile(r"\b(caries|higiene (?:dental|bucal)|cuidar (?:mis |los )?dientes)\b")
DIRECT_PRODUCT_QUERY = re.compile(
    r"^[¿¡\s]*(?:(?:porfa(?:vor)?|por favor)[,\s]+[¿¡\s]*)?"
    r"(?:(?:me (?:dices|puedes decir) si)\s+)?"
    r"(?:tienes|tienen|tiemes|tienem|hay|queda(?:n)?|vendes|venden|busco|cuanto cuesta(?:n)?|precio (?:de|del))"
    r"\s+(.+?)[?!.\s]*$"
)
PRODUCT_USE_QUERY = re.compile(r"^[¿¡\s]*para que sirve(?:n)?\s+(.+?)[?!.\s]*$")
PRODUCT_EXAMPLE_QUERY = re.compile(r"^[¿¡\s]*(?:como|por ejemplo)\s+(.+?)[?!.\s]*$")
HAS_FLU = re.compile(r"\b(?:tengo|tiene|tenemos) (?:la )?(?:gripe|gripa|influenza)\b")
RISK = re.compile(
    r"\b(bebe|recien nacid[oa]|nin[oa]|menor de edad|mi hij[oa]|embaraz\w*|gestante|inmunosuprimid[oa]|"
    r"adulto mayor|diabetes|asma|enfermedad (?:renal|hepatica|cardiaca)|"
    r"herida profunda|corte profundo|mordedura|fiebre alta|golpe en la cabeza|"
    r"cirrosis|hepatitis|alergi\w* (?:al|a) (?:paracetamol|acetaminofen))\b"
)
HEALTH_FOLLOWUP = re.compile(
    r"\s*[¿¡]?(?:y\s+|pero\s+)?(?:que (?:me )?(?:sugieres|recomiendas)|"
    r"que (?:puedo|podria) tomar|(?:me )?(?:sugieres|recomiendas) algo|"
    r"debes sugerir(?:me)?(?: algo)?|(?:sugiereme|recomiendame) (?:algo|un producto))[.!?¡¿\s]*"
)
ORAL_MEDICATION = re.compile(r"\b(pastillas?|tabletas?|capsulas?|analgesicos?|antiinflamatorios?|relajantes?)\b")
MUSCLE_RELAXANT = re.compile(r"\brelajantes?(?: muscular(?:es)?)?\b")
MEDICATION_FOLLOWUP = re.compile(
    r"^[¿¡\s]*(?:y\s+)?(?:(?:hay|tienen|quiero|quisiera|busco|necesito|recomiendame|"
    r"que tal)\s+)?(?:(?:un|una|algun|alguna)\s+)?"
    r"(?:pastillas?|tabletas?|capsulas?|analgesicos?|antiinflamatorios?|relajantes?)"
    r"(?:\s+para (?:eso|el dolor))?(?=$|[.!?,¡¿\s])"
)
HEALTH_DETAIL = re.compile(
    r"^[¿¡\s]*(?:(?:es |esta )?(?:leve|moderad[oa]|(?:muy )?(?:fuerte|intens[oa]))(?=$|[\s.,!?])|"
    r"(?:desde(?: hace)?|hace)\s+(?:ayer|hoy|anoche|\d+|un[oa]?|dos|tres|varios?)(?=$|[\s.,!?]))"
)
HEALTH_EQUIVALENCES = {
    "prevenir_resfriado": "prevención del resfriado común",
    "prevenir_gripe": "prevención de la influenza",
    "resfriado": "tengo resfriado",
    "gripe": "tengo gripe",
    "garganta": "dolor de garganta",
    "nariz_tapada": "congestión nasal",
    "cabeza": "dolor de cabeza",
    "migrana": "migraña",
    "posible_fiebre": "me siento caliente",
    "espalda": "dolor de espalda",
    "dolor_abdominal": "dolor abdominal",
    "dolor_dental": "dolor de dientes",
    "dolor_oido": "dolor de oído",
    "dolor_cuello": "dolor de cuello",
    "dolor_hombro": "dolor de hombro",
    "dolor_articular": "dolor articular",
    "dolor_menstrual": "dolor menstrual",
    "diarrea": "diarrea",
    "herida": "corte superficial leve",
    "erupcion": "sarpullido",
    "prevenir_quemaduras_solares": "prevenir una quemadura solar",
    "higiene_dental": "higiene dental",
}


def result(text, products=(), keep_context=False, context=None, queried=True):
    products = products[:CHAT_PRODUCT_LIMIT]
    return {
        "text": text,
        "products": [public_product(product) for product in products],
        "context": context if keep_context else [product["sku"] for product in products],
        "queried": queried,
    }


def products_for_rule(catalog, rule):
    if rule is None:
        return []
    criteria = PRODUCTOS_POR_REGLA[rule]
    codes = {sku.strip().upper() for sku in criteria.get("skus", ())}
    names = {normalize(name).strip() for name in criteria.get("nombres", ())}
    return [
        product for product in catalog
        if product["stock"] > 0 and (
            product["sku"].strip().upper() in codes or normalize(product["nombre"]).strip() in names
        )
    ]


def reports_symptom(pattern, message):
    return any(
        not NEGATED_SYMPTOM.search(message[:match.start()])
        for match in pattern.finditer(message)
    )


def needs_emergency(message, zone):
    return (
        mencionado(URGENT, message)
        or mencionado(THROAT_EMERGENCY, message)
        or ((zone == "cabeza" or mencionado(MIGRAINE, message) or mencionado(HEADACHE, message))
            and mencionado(HEADACHE_EMERGENCY, message))
        or ((zone == "espalda" or mencionado(BACK_PAIN, message)) and mencionado(BACK_EMERGENCY, message))
        or ((zone == "garganta" or mencionado(SORE_THROAT, message)) and mencionado(DROOLING, message))
        or (mencionado(FEVER, message) and mencionado(STIFF_NECK, message))
        or (mencionado(RASH, message) and mencionado(RASH_EMERGENCY, message))
    )


def health_response(message, context, *, classified=False, allow_generic=True):
    zone = localizar_dolor(message)
    relief_options = {}
    catalog_rule = None
    prevention_rule = None
    followups = ["¿Otra opción?", "¿Cuándo debo consultar?"]
    is_flu = FLU.search(message) and not DIARRHEA.search(message)
    is_cold = COMMON_COLD.search(message)
    is_rash = RASH.search(message)
    is_back_pain = zone == "espalda" or reports_symptom(BACK_PAIN, message)
    migraine = reports_symptom(MIGRAINE, message)
    headache = zone == "cabeza" or reports_symptom(HEADACHE, message)
    feverish = reports_symptom(FEVER, message) or reports_symptom(FEVERISH, message)
    wants_alternative = any(OTHER_OPTION.search(part) for part in message.splitlines())
    asks_about_relaxant = reports_symptom(MUSCLE_RELAXANT, message) and (
        is_back_pain or "muscular" in message or "analgesico" in message
    )
    asks_when_to_consult = bool(CARE_FOLLOWUP.fullmatch(message.splitlines()[-1])) if message else False
    sore_throat = zone == "garganta" or reports_symptom(SORE_THROAT, message)
    congestion = reports_symptom(NASAL_CONGESTION, message)
    if needs_emergency(message, zone):
        text = "Si eso está ocurriendo, busca atención de emergencia ahora. Pide ayuda a alguien cercano si la necesitas."
        followups = []
    elif is_rash and RASH_RISK.search(message):
        text = "Si la erupción viene con esos síntomas o apareció tras empezar un medicamento nuevo, busca atención médica hoy."
        followups = []
    elif sore_throat and reports_symptom(THROAT_REVIEW, message):
        text = (
            "Si además del dolor de garganta tienes fiebre, placas o dificultad para tragar, "
            "consulta hoy con un profesional de salud. Si no puedes tragar saliva o respirar, busca atención de emergencia."
        )
        followups = []
    elif is_flu and PREVENTION.search(message) and not (HAS_FLU.search(message) or sore_throat or congestion):
        text = (
            "La vacuna anual es la medida principal para reducir el riesgo de influenza. "
            "Lavarte las manos con agua y jabón, ventilar y evitar el contacto cercano con personas enfermas también ayuda."
        )
        prevention_rule = "higiene_de_manos"
    elif RISK.search(message):
        text = "Si tú o la persona afectada presenta estos síntomas, contacta hoy a un profesional de salud para que evalúe qué producto o tratamiento es adecuado."
        followups = []
    elif (migraine or headache) and reports_symptom(FEVER, message):
        text = (
            "Si tienes fiebre y dolor de cabeza, contacta hoy a un profesional de salud para que evalúe la causa. "
            "Si además tienes rigidez en el cuello, confusión o dolor de cabeza súbito e intenso, busca atención de emergencia."
        )
        followups = []
    elif is_back_pain and reports_symptom(BACK_REVIEW, message):
        text = "Por el dolor de espalda y los otros detalles que mencionas, busca valoración médica hoy."
    elif feverish:
        readings = [TEMPERATURE.search(part) for part in reversed(message.splitlines())]
        reading = next((value for value in readings if value), None)
        if reading:
            temperature = float(reading["value"] + (reading["fraction"] or "").replace(",", "."))
            if temperature >= 40.5:
                text = "Por esa temperatura, busca valoración médica de inmediato."
                followups = []
            else:
                text = (
                    f"Me dices que mediste {str(temperature).replace('.', ',')} °C. Bebe líquidos y descansa si los toleras. "
                    "¿Qué edad tienes y cómo te mediste la temperatura? Consulta pronto si se mantiene alta o empeoras."
                )
        else:
            text = (
                "Mídete la temperatura con un termómetro si tienes uno. Mientras tanto, bebe líquidos y descansa. "
                "¿Cuánto marcó y tienes algún otro síntoma?"
            )
        text += " Si te cuesta respirar, tienes confusión o rigidez en el cuello, busca atención de emergencia."
        followups = []
    elif (catalog_symptom := next(
        (rule for rule, (pattern, _) in SYMPTOM_CATALOG.items() if mencionado(pattern, message)),
        None,
    )):
        _, text = SYMPTOM_CATALOG[catalog_symptom]
        # Si se describe dolor abdominal o un cuadro digestivo con vómitos, prioriza la valoración.
        digestive_risk = catalog_symptom in {"acidez", "estrenimiento"} and (
            zone == "abdomen" or re.search(r"\b(?:vomit\w*|fiebre|sangre|nauseas?|distension)\b", message)
        )
        if not digestive_risk:
            catalog_rule = catalog_symptom
    elif zone in PREGUNTAS and not (wants_alternative or asks_when_to_consult):
        text = orientar_dolor(zone, message)
        if zone == "menstrual" and re.search(r"\bleves?\b", message) and not ANALGESIC_RISK.search(message):
            catalog_rule = "dolor_menstrual"
    elif asks_when_to_consult:
        text = "Consulta a un profesional si la molestia persiste, empeora o te impide tus actividades habituales."
        if zone in PREGUNTAS:
            label, _ = PREGUNTAS[zone]
            text = f"Por {label}, consulta a un profesional si persiste, empeora o te impide tus actividades habituales."
        if migraine or headache:
            text += " Busca atención de emergencia si el dolor empieza de golpe y es muy intenso, o si tienes dificultad para hablar o mover una parte del cuerpo."
        elif sore_throat:
            text += " Busca atención de emergencia si te cuesta respirar o no puedes tragar saliva."
        elif is_back_pain:
            text += " Busca atención de emergencia si pierdes el control de la orina o las heces."
        followups = ["¿Otra opción?"]
    elif asks_about_relaxant and not OTHER_OPTION.search(message.splitlines()[-1]):
        symptom = " el dolor de espalda" if is_back_pain else " tu dolor"
        text = (
            f"Antes de combinar un analgésico con un relajante muscular para{symptom}, consulta a un profesional de salud. "
            "Los relajantes pueden causar somnolencia e interactuar con otros medicamentos. "
            "Si ya tomaste algo, indica el nombre y la hora al consultar."
        )
        if is_back_pain:
            text += " Mientras tanto, prueba caminar despacio o cambiar de postura si lo toleras."
    elif wants_alternative:
        if migraine or headache:
            if MEDICINE_TIME.search(message):
                next_question = "Como ya tomaste un medicamento, consulta a un farmacéutico antes de repetirlo o combinarlo."
            elif MEDICINE_TRIED.search(message):
                next_question = "Ya me dijiste qué tomaste. ¿A qué hora lo tomaste?"
            else:
                next_question = "Dime qué tomaste y a qué hora."
            onset = "" if DURACION.search(message) else "¿Desde cuándo te duele? "
            text = (
                "Mientras aclaramos qué está pasando, descansa en un lugar tranquilo y prueba un paño fresco sobre la frente. "
                f"{onset}¿Se parece a otros episodios que has tenido? "
                f"{next_question} Si el dolor empezó de golpe, es el peor que has tenido o tienes dificultad para hablar "
                "o mover una parte del cuerpo, busca atención de emergencia."
            )
        else:
            if is_back_pain:
                suggestion = "Prueba caminar despacio o cambiar de postura si lo toleras."
            elif sore_throat:
                suggestion = "Prueba tomar agua a pequeños sorbos si puedes tragar con normalidad."
            elif DIARRHEA.search(message):
                suggestion = "Toma líquidos a pequeños sorbos para reponer lo que pierdes."
            elif is_rash:
                suggestion = "Evita rascarte y aplicar productos perfumados en la zona."
            else:
                suggestion = "Si ya probaste un medicamento, consulta a un farmacéutico antes de combinarlo con otro."
            details = orientar_dolor(zone, message) if zone in PREGUNTAS else (
                "Para valorar otra opción, dime qué síntoma sigue, desde cuándo y qué producto has probado."
            )
            text = f"{suggestion} {details} Si empeora rápido o es intenso, busca atención médica."
        followups = ["¿Cuándo debo consultar?"]
    elif migraine:
        confirmed = mencionado(KNOWN_MIGRAINE, message)
        mild = bool(re.search(r"\bleve\b", message)) and not re.search(
            r"\b(?:no (?:es )?leve|muy fuerte|intens[oa])\b", message,
        )
        onset = "" if DURACION.search(message) else "¿Hace cuánto empezó? "
        diagnosis = "¿Se parece a tus crisis habituales? " if confirmed else (
            "¿Ya te diagnosticaron migraña y este dolor se parece a tus crisis habituales? "
        )
        severity = "" if mild else "¿El dolor es leve, moderado o intenso? "
        text = (
            f"{diagnosis}{severity}{onset}Mientras tanto, puedes descansar en un lugar oscuro y tranquilo. "
            "Si el dolor empezó de golpe o aparece dificultad para hablar, busca atención de emergencia."
        )
        if confirmed and mild and not re.search(r"\b(?:tome|probe)\b", message):
            relief_options["dolor_leve_adultos"] = PARACETAMOL_NOTE
        if any(MIGRAINE_RELIEF_REQUEST.fullmatch(turn) for turn in message.splitlines()):
            catalog_rule = "migrana"
    elif is_back_pain:
        if reports_symptom(ORAL_MEDICATION, message):
            text = (
                "Para el dolor de espalda, un farmacéutico puede ayudarte a elegir si te conviene un medicamento oral. "
                "Cuéntale desde cuándo te duele, qué otros medicamentos tomas y qué problemas de salud tienes. "
                "Si pierdes el control de la orina o las heces, busca atención de emergencia."
            )
        elif re.search(r"\bleve\b", message) and not re.search(r"\bno (?:es )?leve\b", message):
            text = (
                "Para el dolor leve de espalda, prueba mantenerte en movimiento suave según lo toleres. "
                "Consulta si empeora o persiste. Si pierdes el control de la orina o las heces, busca atención de emergencia."
            )
            relief_options["calor_espalda"] = (
                "Si sientes rigidez, una bolsa de agua tibia envuelta en una toalla puede aliviarla."
            )
        elif re.search(r"\bmoderad[oa]\b", message):
            text = "Si el dolor de espalda te limita en tus actividades o no mejora, consulta a un profesional de salud."
        else:
            text = "¿El dolor de espalda es leve, moderado o intenso? Si pierdes el control de la orina o las heces, busca atención de emergencia."
    elif is_cold and PREVENTION.search(message) and not (sore_throat or congestion):
        text = (
            "Para reducir el riesgo de resfriarte, lávate las manos con agua y jabón, "
            "ventila los espacios cerrados y evita el contacto cercano con personas enfermas. "
            "Si ya tienes síntomas, cúbrete al toser o estornudar."
        )
        prevention_rule = "higiene_de_manos"
    elif is_rash:
        text = (
            "Una erupción puede tener distintas causas. Si es leve, evita rascarte y aplicar productos nuevos o perfumados en la zona. "
            "Para elegir un producto adecuado, primero conviene valorar la causa. "
            "Consulta a un médico si empeora, se extiende rápido, aparecen ampollas, tienes fiebre "
            "o empezó tras tomar un medicamento nuevo. "
            "Si se te hinchan la cara, los labios o la lengua, o te cuesta respirar o tragar, busca atención de emergencia."
        )
    elif PREVENTION.search(message) and SUN_EXPOSURE.search(message):
        text = (
            "Para prevenir quemaduras solares, busca sombra y usa ropa que te cubra. "
            "Elige un protector solar de amplio espectro y sigue las indicaciones de la etiqueta."
        )
        prevention_rule = "proteccion_solar"
    elif DENTAL_PREVENTION.search(message) and (PREVENTION.search(message) or "higiene" in message):
        text = "Para cuidar los dientes, cepíllate con pasta fluorada y limpia también entre ellos."
        prevention_rule = "higiene_dental"
    elif DIARRHEA.search(message):
        relief_options["diarrea_leve"] = "La solución de rehidratación oral ayuda a recuperar líquidos y electrolitos."
        text = (
            "Si la diarrea es leve, hidrátate. "
            "Busca atención médica si hay sangre en las heces, "
            "dolor intenso, poca orina, fiebre alta o dificultad para retener líquidos."
        )
    elif headache and not sore_throat:
        relief_options["dolor_leve_adultos"] = PARACETAMOL_NOTE
        text = (
            "Si el dolor de cabeza es leve, prueba tomar agua y descansar. "
            "Si el dolor empeora o se repite, consulta a un médico. "
            "Si aparece de golpe y es muy intenso, sigue a un golpe o viene con confusión o dificultad para hablar, busca atención urgente."
        )
    elif sore_throat or congestion or is_flu or is_cold or COUGH.search(message):
        if sore_throat:
            text = (
                "Si el dolor de garganta es leve, toma líquidos y evita el humo. Consulta a un médico si "
                "empeora, tienes fiebre o persiste más de una semana. Si no puedes tragar saliva o te cuesta respirar, "
                "busca atención de emergencia."
            )
            relief_options["dolor_leve_adultos"] = PARACETAMOL_NOTE
        else:
            text = (
                "Si los síntomas son leves, descansa y toma líquidos. Consulta a un profesional si empeoran. "
                "Si te cuesta respirar o tienes dolor en el pecho, busca atención urgente."
            )
        if congestion:
            relief_options["congestion_nasal"] = "Para la nariz tapada, la solución salina nasal puede aliviar la congestión."
        if is_flu or is_cold:
            text += " Para reducir el contagio, lávate las manos con agua y jabón y cúbrete al toser o estornudar."
            prevention_rule = "higiene_de_manos"
    elif MINOR_WOUND.search(message):
        relief_options["herida_leve"] = "Puedes cubrir un corte pequeño o un raspón con una curita o gasa estéril."
        text = (
            "Si es un corte pequeño o un raspón, límpialo con agua. "
            "Si la herida es profunda, fue causada por una mordedura o sigue sangrando pese a la presión directa, busca atención médica."
        )
    elif allow_generic and (classified or MEDICAL.search(message)):
        text = (
            "Cuéntame cuál es el síntoma principal, desde cuándo lo tienes y si es leve o intenso. "
            "Un profesional de salud puede orientarte sobre qué producto sería adecuado. "
            "Si el síntoma es intenso, empeora rápidamente o te preocupa, busca atención médica."
        )
    else:
        return None
    if "dolor_leve_adultos" in relief_options or catalog_rule in {"migrana", "dolor_menstrual"}:
        allergy_answers = message.splitlines()
        allergy_reported = any(
            DRUG_ALLERGY.search(turn) and not NO_DRUG_ALLERGIES.fullmatch(turn)
            for turn in allergy_answers
        )
        allergy_clear = any(NO_DRUG_ALLERGIES.fullmatch(turn) for turn in allergy_answers)
        if allergy_reported or not allergy_clear:
            relief_options.pop("dolor_leve_adultos", None)
            catalog_rule = None
            if allergy_reported:
                text += " Dile al farmacéutico a qué medicamento eres alérgico y qué reacción tuviste."
            else:
                text += " ¿Tienes alergias a medicamentos? Indica a cuál o responde «No tengo alergias a medicamentos»."
    query_catalog = bool(relief_options or prevention_rule or catalog_rule)
    catalog = inventory() if query_catalog else []
    products = []
    for rule, note in relief_options.items():
        matched_products = products_for_rule(catalog, rule)
        if matched_products:
            products.extend(matched_products)
            text += " " + note
    prevention_products = products_for_rule(catalog, prevention_rule)
    catalog_products = products_for_rule(catalog, catalog_rule)
    if catalog_rule:
        if catalog_products:
            text += " Un farmacéutico puede revisar cuál es apropiado para ti y si requiere receta. Dile qué medicamentos ya tomaste."
        else:
            text += " No encontré existencias en las presentaciones registradas para esta consulta."
    if relief_options and not products:
        text += " No encontré un producto con stock para aliviar esos síntomas."
    return {
        **result(text, products, keep_context=True, context=context, queried=query_catalog),
        "health": True,
        "followups": followups,
        "prevention_products": [public_product(product) for product in prevention_products],
        "catalog_products": [public_product(product) for product in catalog_products],
    }


def ai_answer(question, context, products, model, *, groq_key=None, gemini_key=None, previous_health=""):
    plan = interpret(
        model, question, products, context, groq_key=groq_key, gemini_key=gemini_key,
        equivalences=HEALTH_EQUIVALENCES, previous_health=previous_health,
    )
    if plan is None:
        return None
    if plan["tipo"] == "salud":
        message = normalize(question)
        continuation = plan.get("seguimiento_salud")
        if previous_health and continuation in ("otra_opcion", "cuando_consultar", "detalles"):
            continued_question = f"{previous_health}\n{question}"
            action = FOLLOWUP_ACTIONS.get(continuation)
            if action:
                continued_question += "\n" + action
            response = health_response(normalize(continued_question), context, classified=True)
            response["health_question"] = continued_question if len(continued_question) <= 500 else previous_health
            return response
        variant = HEALTH_EQUIVALENCES.get(plan.get("equivalencia"))
        if variant:
            message += " · " + normalize(variant)
        return health_response(message, context, classified=True)
    if plan["tipo"] == "fuera":
        return result(
            "Puedo consultar el catálogo de la botica. Prueba con un nombre, una categoría o un presupuesto.",
            keep_context=True, context=context, queried=False,
        )

    if not products:
        return None
    codes = plan["skus"]
    selection = [product for product in products if not codes or product["sku"] in codes]
    if plan["stock"] == "disponible":
        selection = [product for product in selection if product["stock"] > 0]
    elif plan["stock"] == "agotado":
        selection = [product for product in selection if product["stock"] == 0]
    if plan["maximo_centimos"] >= 0:
        selection = [product for product in selection if product["precio_centimos"] <= plan["maximo_centimos"]]
    if plan["precio_ascendente"] or plan["solo_uno"]:
        selection.sort(key=lambda product: product["precio_centimos"])
    if plan["solo_uno"]:
        selection = selection[:1]
    return describe(selection)


def confirm_product_matches(products, previous_health):
    text = "¿Te refieres a este producto?" if len(products) == 1 else "Encontré varios nombres parecidos. Elige el producto correcto."
    return {
        **result(text, products, keep_context=True, context=[]),
        "mode": "reglas",
        "confirm_product": True,
        "health_question": previous_health,
        "followups": [],
    }


def answer(question, context, model=None, *, groq_key=None, gemini_key=None, previous_health="", confirmed_sku=""):
    if confirmed_sku:
        selected = [product for product in inventory() if product["sku"] == confirmed_sku]
        return {**describe(selected), "mode": "reglas", "health_question": previous_health}

    message = normalize(question)
    if needs_emergency(message, localizar_dolor(message)):
        return {**health_response(message, context), "health_question": question}
    if previous_health:
        previous_message = normalize(previous_health)
        combined = f"{previous_message}\n{message}"
        if needs_emergency(combined, localizar_dolor(combined)) and not needs_emergency(
            previous_message, localizar_dolor(previous_message)
        ):
            return {**health_response(combined, context), "health_question": question}
    greeting = GREETING_PREFIX.match(message)
    if greeting and message[greeting.end():].strip(" ¿?¡!."):
        message = message[greeting.end():]
    social_message = message.replace("¿", "").replace("¡", "").strip(" ?!.")
    for pattern, reply in SOCIAL_REPLIES:
        if pattern.fullmatch(social_message):
            return {
                **result(reply, keep_context=True, context=context, queried=False),
                "health_question": previous_health,
            }
    if ANALGESIC_INVENTORY.fullmatch(message):
        codes = {
            sku for rule in ("dolor_leve_adultos", "migrana", "dolor_menstrual")
            for sku in PRODUCTOS_POR_REGLA[rule]["skus"]
        }
        return {**describe([
            product for product in inventory() if product["stock"] > 0 and product["sku"] != "P1512"
            and (product["sku"] in codes or ANALGESIC_ACTIVE.search(normalize(product["nombre"])))
        ]), "mode": "reglas"}
    usage_query = PRODUCT_USE_QUERY.fullmatch(message)
    example_query = PRODUCT_EXAMPLE_QUERY.fullmatch(message)
    product_query = usage_query or DIRECT_PRODUCT_QUERY.fullmatch(message) or example_query
    products = None
    if product_query:
        products = inventory()
        subject = re.sub(r"^(?:el|la|los|las)\s+", "", product_query[1])
        candidates = search_catalog(products, subject)
        if candidates and re.search(r"\w{2}", subject):
            response = describe(candidates)
            if usage_query:
                if len(candidates) > 1:
                    response["text"] = "Encontré varias presentaciones. Busca el nombre completo o el código para identificar el producto."
                else:
                    response["text"] = response["products"][0].get("uso") or (
                        "El catálogo tiene los datos de venta de este producto. "
                        "Consulta el envase o a un farmacéutico para confirmar su uso y condición de venta."
                    )
            if example_query and previous_health:
                response["text"] += " Si lo estás considerando para esa molestia, confirma con un farmacéutico si es adecuado para ti."
                response["health_question"] = previous_health
            return {**response, "mode": "reglas"}
        if not candidates and not usage_query and not MEDICAL.search(subject) and not URGENT.search(subject):
            similar = similar_products(products, subject)
            if similar:
                return confirm_product_matches(similar, previous_health)
    health_question = question
    common_action = next((action for pattern, action in COMMON_FOLLOWUPS if pattern.fullmatch(message)), None)
    if not previous_health and SOLO_DURACION.fullmatch(message):
        return {
            **result("Entiendo cuándo empezó. ¿Qué molestia tienes y en qué parte del cuerpo la sientes?",
                     keep_context=True, context=context, queried=False),
            "health": True, "health_question": question, "followups": [],
        }
    if previous_health and common_action:
        health_question = f"{previous_health}\n{question}\n{FOLLOWUP_ACTIONS[common_action]}"
        message = normalize(health_question)
        if len(health_question) > 500:
            health_question = previous_health
    elif previous_health and HEALTH_FOLLOWUP.fullmatch(message):
        message = normalize(previous_health)
        health_question = previous_health
    elif previous_health and (
        SOLO_DURACION.fullmatch(message) or HEALTH_DETAIL.match(message) or MEDICATION_FOLLOWUP.match(message)
        or NO_DRUG_ALLERGIES.fullmatch(message) or DRUG_ALLERGY.search(message)
        or OTHER_OPTION.search(message) or HEALTH_TREATMENT_DETAIL.match(message)
        or CARE_FOLLOWUP.fullmatch(message)
        or (MIGRAINE_RELIEF_REQUEST.fullmatch(message) and mencionado(MIGRAINE, previous_message))
        or (SOLO_DURACION.fullmatch(previous_message)
            and (localizar_dolor(message) or mencionado(MIGRAINE, message) or MEDICAL.search(message)))
        or (
            (reports_symptom(FEVER, normalize(previous_health)) or reports_symptom(FEVERISH, normalize(previous_health)))
            and (FEVER_FOLLOWUP.fullmatch(message) or TEMPERATURE.match(message))
        )
    ):
        health_question = f"{previous_health}\n{question}"
        message = normalize(health_question)
        if len(health_question) > 500:
            health_question = previous_health
    guidance = health_response(message, context, allow_generic=not model)
    if guidance is not None:
        return {**guidance, "health_question": health_question}

    if products is None:
        products = inventory()
    if not product_query and re.fullmatch(r"[a-z]{5,}[?!.]?", message):
        subject = message.rstrip("?!.")
        exact = search_catalog(products, subject)
        if exact:
            return {**describe(exact), "mode": "reglas"}
        similar = similar_products(products, subject)
        if similar:
            return confirm_product_matches(similar, previous_health)
    medical = bool(MEDICAL.search(message))
    if medical:
        candidates = []
    elif len(products) > CHAT_PRODUCT_LIMIT:
        response = rule_answer(question, context, products)
        if response["queried"]:
            return {**response, "mode": "reglas"}
        words = set(re.findall(r"\w{4,}", message))
        # Envía al modelo solo coincidencias del catálogo para mantener acotada la consulta.
        candidates = [
            product for product in products
            if product["sku"] in context or words.intersection(re.findall(r"\w{4,}", normalize(product["nombre"])))
        ][:CHAT_PRODUCT_LIMIT]
    else:
        candidates = products
    tried_model = bool(model)
    ambiguous_followup = bool(previous_health and CONTEXT_REFERENCE.search(message))
    if tried_model:
        available_health_context = previous_health if ambiguous_followup and not groq_key else ""
        if gemini_key:
            response = ai_answer(question, context, candidates, model, gemini_key=gemini_key)
        elif available_health_context:
            response = ai_answer(
                health_question, context, candidates, model, groq_key=groq_key,
                previous_health=available_health_context,
            )
        else:
            response = ai_answer(health_question, context, candidates, model, groq_key=groq_key)
        if response is not None:
            if response.get("health"):
                return {**response, "health_question": response.get("health_question", health_question), "mode": "ia", "model": model}
            if not medical and not (ambiguous_followup and not response.get("products")):
                return {**response, "mode": "ia", "model": model}

    if ambiguous_followup:
        return {
            **result("¿Te refieres a la molestia anterior o quieres consultar por otro producto?",
                     keep_context=True, context=context, queried=False),
            "health": True,
            "health_question": previous_health,
            "followups": ["¿Otra opción?", "¿Cuándo debo consultar?"],
        }
    if medical:
        guidance = health_response(message, context)
        return {**guidance, "health_question": health_question}
    response = rule_answer(question, context, products)
    return {**response, "mode": "respaldo" if tried_model else "reglas"}


VITAMIN_CATEGORY = re.compile(
    r"[¿¡\s]*(?:y\s+)?(?:(?:que|tienes?|tienen|hay|busco)\s+)?(?:las\s+)?"
    r"(?:vitaminas|multivitaminicos?)(?:\s+(?:tienes?|tienen|hay|disponibles?|"
    r"(?:con|en|sin) stock|agotad[oa]s?))*[?!.,\s]*"
)
VITAMIN_NAME = re.compile(r"\b(?:vitaminas?|multivitamin(?:as?|icos?|icas?))\b")


def rule_answer(question, context, products):
    message = normalize(question)
    explicit = [
        product for product in products
        if any(matches(message, alias) for alias in [product["sku"], product["nombre"], *product["alias"].split("|")])
    ]
    categories = {product["categoria"] for product in products if matches(message, product["categoria"])}
    budget = BUDGET.search(message)
    only_out = bool(re.search(r"\b(sin stock|agotad[oa]s?)\b", message))
    only_available = bool(re.search(r"\b(disponibles?|con stock|en stock)\b", message)) and not only_out
    cheapest = bool(re.search(r"\b(barat[oa]s?|economicos?|economicas?|menor precio)\b", message))
    catalog = bool(re.search(r"\b(catalogo|productos|inventario)\b|\bque (venden|tienen)\b", message))
    followup = bool(re.fullmatch(
        r"[¿¡\s]*(?:y\s+)?(?:cuanto(?:\s+(?:cuesta[n]?|vale[n]?))?|"
        r"(?:(?:cual es )?el\s+)?precio|(?:hay|tienen?|queda[n]?)\s+(?:stock|unidades)|"
        r"stock|cuantas\s+(?:quedan|hay)|(?:que\s+)?presentacion)[?!.,\s]*", message
    ))
    stock_list = only_out or only_available or bool(re.search(r"\bque\s+(?:hay|queda)\s+en\s+stock\b", message))
    if explicit:
        selection = explicit
    elif VITAMIN_CATEGORY.fullmatch(message):
        selection = [
            product for product in products
            if VITAMIN_NAME.search(normalize(product["nombre"]))
            and (product["stock"] == 0 if only_out else product["stock"] > 0)
        ]
    elif categories:
        selection = [product for product in products if product["categoria"] in categories]
    elif followup and context:
        selection = [product for product in products if product["sku"] in context]
    elif budget or catalog or cheapest or stock_list:
        selection = products
    else:
        return result("Escribe un nombre o un código de producto. También puedes probar «¿Qué hay por menos de S/ 30?»", keep_context=True, context=context, queried=False)
    if only_out and not explicit:
        selection = [product for product in selection if product["stock"] == 0]
    elif (only_available or budget or cheapest) and not explicit:
        selection = [product for product in selection if product["stock"] > 0]
    if budget:
        whole, _, fraction = budget["amount"].replace(",", ".").partition(".")
        ceiling = int(whole) * 100 + int(fraction.ljust(2, "0"))
        if budget["op"] in {"menos de", "menor a", "por debajo de"}:
            ceiling -= 1
        selection = [product for product in selection if 0 < product["precio_centimos"] <= ceiling]
    elif cheapest:
        selection = [product for product in selection if product["precio_centimos"] > 0]
    if budget or cheapest:
        selection.sort(key=lambda product: product["precio_centimos"])
    if cheapest and re.search(r"\b(?:el mas barato|la mas barata|menor precio)\b", message):
        selection = selection[:1]
    return describe(selection)


def describe(selection):
    if not selection:
        return result("No encontré productos que cumplan esa consulta.")
    if len(selection) == 1:
        product = selection[0]
        stock = product["stock"]
        if stock == 1:
            status = "Queda 1 unidad."
        elif stock:
            status = f"Stock disponible: {stock:g}."
        else:
            status = "Sin stock."
        price = product["precio_centimos"] / 100
        price_text = f" · S/ {price:.2f}" if price else " · Precio por confirmar"
        return result(f"{product['nombre']}{price_text}. {status}", selection)
    if len(selection) > CHAT_PRODUCT_LIMIT:
        return result(
            f"Encontré {len(selection)} productos. Muestro los primeros {CHAT_PRODUCT_LIMIT}. "
            "Puedes acotar la búsqueda o usar el buscador del catálogo.", selection,
        )
    return result(f"Encontré {len(selection)} productos en el inventario.", selection)


class Handler(BaseHTTPRequestHandler):
    assets = {
        "/": ("index.html", "text/html"),
        "/app.js": ("app.js", "text/javascript"),
        "/mascota.js": ("mascota.js", "text/javascript"),
        "/style.css": ("style.css", "text/css"),
        "/portada.webp": ("portada.webp", "image/webp"),
        "/mascota-farmacia.webp": ("mascota-farmacia.webp", "image/webp"),
        "/logo-farmacia-maria-victoria.png": ("logo-farmacia-maria-victoria.png", "image/png"),
    }

    def send(self, status, mime, content):
        self.send_response(status)
        self.send_header("Content-Type", mime if mime.startswith("image/") else f"{mime}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def json(self, status, data):
        self.send(status, "application/json", json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):
        url = urlsplit(self.path)
        path = url.path
        if path in self.assets:
            name, mime = self.assets[path]
            self.send(200, mime, (ROOT / "web" / name).read_bytes())
        elif path == "/api/config":
            self.json(200, {
                "model": self.server.model,
                "provider": self.server.provider,
                "stock_editable": not getattr(self.server, "read_only", False),
            })
        elif path == "/api/ranking":
            available = [product for product in inventory() if product["stock"] > 0]
            available.sort(key=lambda product: product["stock"], reverse=True)
            self.json(200, [public_product(product) for product in available[:5]])
        elif path == "/api/inventario":
            params = parse_qs(url.query, keep_blank_values=True)
            if "pagina" not in params:
                self.json(200, [public_product(product) for product in inventory()])
                return
            try:
                page = max(1, int(params["pagina"][0]))
            except ValueError:
                return self.json(400, {"error": "Página inválida."})
            products = search_catalog(inventory(), params.get("q", [""])[0][:150])
            pages = max(1, (len(products) + PAGE_SIZE - 1) // PAGE_SIZE)
            page = min(page, pages)
            start = (page - 1) * PAGE_SIZE
            self.json(200, {
                "productos": [public_product(product) for product in products[start:start + PAGE_SIZE]],
                "total": len(products), "pagina": page, "paginas": pages,
            })
        else:
            self.json(404, {"error": "Ruta inexistente."})

    def do_POST(self):
        if self.headers.get_content_type() != "application/json":
            return self.json(415, {"error": "Envía un cuerpo JSON."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 8192:
                raise ValueError
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError
        except (ValueError, UnicodeError):
            return self.json(400, {"error": "Solicitud inválida."})

        path = urlsplit(self.path).path
        if path == "/api/chat":
            question = data.get("mensaje")
            context = data.get("contexto", [])
            previous_health = data.get("consulta_salud_anterior", "")
            confirmed_sku = data.get("sku_confirmado", "")
            if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
                return self.json(400, {"error": "Escribe un mensaje de hasta 500 caracteres."})
            if not isinstance(context, list) or len(context) > 20 or not all(isinstance(sku, str) for sku in context):
                return self.json(400, {"error": "Contexto inválido."})
            if not isinstance(previous_health, str) or len(previous_health) > 500:
                return self.json(400, {"error": "Consulta de salud anterior inválida."})
            if not isinstance(confirmed_sku, str) or len(confirmed_sku) > 150:
                return self.json(400, {"error": "Código de producto inválido."})
            return self.json(200, answer(
                question.strip(), context, self.server.model, groq_key=self.server.groq_key,
                gemini_key=self.server.gemini_key, previous_health=previous_health, confirmed_sku=confirmed_sku,
            ))
        if path == "/api/stock":
            if getattr(self.server, "read_only", False):
                return self.json(403, {"error": "El inventario es de solo lectura."})
            sku, stock = data.get("sku"), data.get("stock")
            if not isinstance(sku, str) or type(stock) not in (int, float) or not 0 <= stock <= 100000:
                return self.json(400, {"error": "Ingresa un stock entre 0 y 100 000."})
            with closing(connect()) as conn, conn:
                updated = conn.execute("UPDATE productos SET stock = ? WHERE sku = ?", (stock, sku)).rowcount
            if not updated:
                return self.json(404, {"error": "Producto inexistente."})
            return self.json(200, {"sku": sku, "stock": stock})
        self.json(404, {"error": "Ruta inexistente."})


def groq_key_path():
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return config_home / "botica-lab" / "groq.key"


def save_groq_key(path, key):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temp_path = Path(file.name)
        try:
            file.write(key + "\n")
            file.close()
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Botica Lab, un laboratorio local de chat e inventario.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--solo-lectura", action="store_true", help="Desactiva los cambios de stock en la web y la API.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--modelo", metavar="NOMBRE", help="Activa un modelo local de Ollama, por ejemplo qwen3:4b.")
    modes.add_argument("--groq", action="store_true", help="Activa Groq con la clave local o GROQ_API_KEY.")
    modes.add_argument("--gemini", action="store_true", help="Activa Gemini con GEMINI_API_KEY.")
    modes.add_argument("--verificar-gemini", action="store_true", help="Prueba Gemini sin iniciar el servidor web.")
    modes.add_argument("--guardar-clave-groq", action="store_true", help="Guarda o reemplaza la clave de Groq en tu configuración local.")
    args = parser.parse_args()
    groq_key = os.environ.get("GROQ_API_KEY", "").strip() if args.groq else None
    if args.groq and not groq_key:
        try:
            groq_key = groq_key_path().read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError):
            parser.error("No se pudo leer la clave local de Groq.")
    if args.guardar_clave_groq and not sys.stdin.isatty():
        parser.error("--guardar-clave-groq necesita una terminal interactiva.")
    if (args.guardar_clave_groq or (args.groq and not groq_key)) and sys.stdin.isatty():
        try:
            with catch_warnings():
                simplefilter("error", GetPassWarning)
                groq_key = getpass("Pega tu clave de Groq y pulsa Enter: ").strip()
        except GetPassWarning:
            parser.error("No se puede ocultar la entrada. Configura la variable GROQ_API_KEY.")
        except (EOFError, KeyboardInterrupt):
            parser.exit(1, "\nSe canceló la entrada de la clave de Groq.\n")
    if args.guardar_clave_groq:
        if not groq_key:
            parser.error("La clave de Groq está vacía.")
        try:
            save_groq_key(groq_key_path(), groq_key)
        except OSError:
            parser.error("No se pudo guardar la clave en la configuración local.")
        parser.exit(0, "Clave de Groq guardada en la configuración local.\n")
    if args.groq and not groq_key:
        parser.error("--groq requiere una clave. Pégala cuando el servidor la pida o configura GROQ_API_KEY.")
    use_gemini = args.gemini or args.verificar_gemini
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip() if use_gemini else None
    if use_gemini and not gemini_key and sys.stdin.isatty():
        try:
            with catch_warnings():
                simplefilter("error", GetPassWarning)
                gemini_key = getpass("Pega tu clave de Gemini y pulsa Enter: ").strip()
        except GetPassWarning:
            parser.error("No se puede ocultar la entrada. Configura la variable GEMINI_API_KEY.")
        except (EOFError, KeyboardInterrupt):
            parser.exit(1, "\nSe canceló la entrada de la clave de Gemini.\n")
    if use_gemini and not gemini_key:
        parser.error("Gemini requiere una clave. Pégala cuando la terminal la pida o configura GEMINI_API_KEY.")
    if args.verificar_gemini:
        plan = interpret(GEMINI_MODEL, "¿Qué productos hay?", [], [], gemini_key=gemini_key)
        if plan is None:
            parser.exit(1, "No se pudo verificar Gemini. Revisa el diagnóstico anterior.\n")
        parser.exit(0, f"Gemini respondió correctamente con {GEMINI_MODEL}.\n")
    initialize()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.model = GEMINI_MODEL if args.gemini else GROQ_MODEL if args.groq else args.modelo
        server.read_only = args.solo_lectura
        server.provider = "gemini" if args.gemini else "groq" if args.groq else None
        server.groq_key = groq_key
        server.gemini_key = gemini_key
        print(f"Abre http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
