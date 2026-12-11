"""Pruebas del chat con una lectura del inventario local y sin llamadas a Groq."""

from functools import partial, update_wrapper
from unittest import FunctionTestCase, TestSuite
from unittest.mock import patch

import servidor


EXACTOS = [
    ("¿Tienes Miodel?", "7752301000311"),
    ("MIODEL", "7752301000311"),
    ("¿Tienen paracetamol genérico 500mg?", "7702605151660"),
    ("¿Tienes Rhino BB?", "7750831017922"),
    ("¿Cuánto cuesta la bolsa de agua caliente?", "P0250"),
    ("¿Vendes Rehydran?", "7753803000816"),
    ("¿Tienes gasas estériles cortadas 5 x 5?", "P0720"),
    ("¿Tienen vitamina C 1G?", "P1611"),
    ("¿Hay jabón Dove?", "P0868"),
    ("¿Tienen hilo dental Colgate?", "7891024183021"),
    ("¿Tienen Dermosol extrema SPF 50 sachet?", "P0476"),
    ("¿Hay amoxicilina 250mg tabletas?", "P292101"),
    ("¿Tienen venditas stándard?", "7751204001166"),
    ("¿Tienes Omega 3 1000mg cápsulas blanda?", "P1136"),
    ("¿Tienen 7752301000311?", "7752301000311"),
]

ERRATAS = [
    ("¿Tienes miodle?", "7752301000311"),
    ("Miodle", "7752301000311"),
    ("miodell", "7752301000311"),
    ("¿Tienes miode?", "7752301000311"),
    ("¿Vendes miodelx?", "7752301000311"),
    ("como miodel relax tabletaz", "7752301000311"),
    ("¿Tienes paracetmaol genérico 500mg?", "7702605151660"),
    ("¿Tienen paracetamoll genérico 500mg?", "7702605151660"),
    ("¿Hay paractamol genérico?", "7702605151660"),
    ("¿Tienes rihno BB gotas nasales?", "7750831017922"),
    ("¿Tienen gasas estérlies cortadas 5 x 5?", "P0720"),
    ("¿Tienes gasas esterles cortadas?", "P0719"),
    ("¿Tienes vitamnia C 1G?", "P1611"),
    ("¿Hay vitaminaa C 1G?", "P1611"),
    ("¿Hay hilo dental colagte?", "7891024183021"),
    ("¿Tienes dermsool extrema SPF 50 sachet?", "P0476"),
    ("¿Hay amoxciilina 250mg tabletas?", "P292101"),
    ("¿Tienes rehydarn?", "7753803000816"),
    ("¿Tienen bolsa de agua calietne?", "P0250"),
    ("¿Tienen vendtias stándard curitas?", "7751204001166"),
]

SIN_COINCIDENCIA = [
    "¿Tienen zzpruebaunica?",
    "¿Tienen 7752301000312?",
    "¿Tienen miodle 999mg?",
    "¿Tienes qzx?",
    "¿Tienen mxxdzz?",
]


def verificar(catalog, kind, question, sku=None):
    with patch.object(servidor, "inventory", return_value=catalog), patch.object(servidor, "ai_answer", return_value=None):
        response = servidor.answer(question, [])
        if kind == "exacto":
            assert sku in {p["sku"] for p in response["products"]}, response
            assert not response.get("confirm_product"), response
        elif kind == "errata":
            assert sku in {p["sku"] for p in response["products"]}, response
            assert response.get("confirm_product") and response["context"] == [], response
        elif kind == "sin coincidencia":
            assert not response["products"] and not response.get("confirm_product"), response
        elif kind == "varios nombres":
            assert response.get("confirm_product") and len(response["products"]) >= 2, response
        elif kind == "seguimiento":
            assert response.get("confirm_product") and sku in {p["sku"] for p in response["products"]}, response
            confirmed = servidor.answer("Confirmo el producto", [], confirmed_sku=sku)
            assert confirmed["context"] == [sku] and not confirmed.get("confirm_product"), confirmed
            followup = servidor.answer("¿Y el precio?", confirmed["context"])
            assert [p["sku"] for p in followup["products"]] == [sku], followup
        elif kind == "salud":
            assert response.get("health") and not response.get("confirm_product"), response
            if sku:
                assert sku in {p["sku"] for p in response["products"]}, response
            else:
                assert not response["products"], response
                if "no puedo tragar" in question:
                    assert "emergencia ahora" in response["text"], response
        elif kind == "código inválido":
            confirmed = servidor.answer(question, [], confirmed_sku=sku)
            assert not confirmed["products"] and not confirmed["context"], confirmed


def load_tests(loader, tests, pattern):
    catalog = servidor.inventory()
    cases = [("exacto", q, sku) for q, sku in EXACTOS]
    cases.extend(("errata", q, sku) for q, sku in ERRATAS)
    cases.extend(("sin coincidencia", q, None) for q in SIN_COINCIDENCIA)
    cases.extend([
        ("varios nombres", "¿Hay hilo dental colagte?", None),
        ("varios nombres", "¿Tienes gasas esterles cortadas?", None),
        ("seguimiento", "¿Tienes Miodle?", "7752301000311"),
        ("seguimiento", "¿Hay hilo dental colagte?", "7891024183021"),
        ("seguimiento", "¿Hay hilo dental colagte?", "7891024183120"),
        ("seguimiento", "¿Tienes gasas esterles cortadas?", "P0721"),
        ("código inválido", "Confirmo un producto", "SKU-NO-EXISTE"),
        ("salud", "tengo una erupción", None),
        ("salud", "tengo dolor de garganta\nNo tengo alergias a medicamentos", "7702605151660"),
        ("salud", "tengo dolor de garganta y no puedo tragar", None),
    ])
    return TestSuite(
        FunctionTestCase(
            update_wrapper(partial(verificar, catalog, kind, question, sku), verificar),
            description=f"{kind} · {question}",
        )
        for kind, question, sku in cases
    )
