"""Regresiones de enrutamiento y contexto del chat de salud."""

import unittest
from unittest.mock import patch

import servidor


class DolorChatTest(unittest.TestCase):
    def continuar(self, inicial, siguiente):
        respuesta = servidor.answer(inicial, [])
        return servidor.answer(
            siguiente, respuesta["context"], previous_health=respuesta["health_question"],
        )

    def test_respuestas_conversacionales_locales(self):
        for pregunta, esperado in (
            ("Hola", "¿Cómo te sientes hoy?"),
            ("¿Cómo está usted?", "Muy bien, gracias"),
            ("Bien, gracias. ¿Y tú cómo estás?", "Muy bien, gracias"),
            ("Bien gracias, ¿y tú?", "Muy bien, gracias"),
            ("Me siento mal", "¿Qué te preocupa"),
        ):
            with self.subTest(pregunta=pregunta), patch.object(servidor, "ai_answer", return_value=None) as modelo:
                respuesta = servidor.answer(pregunta, [], "qwen3:4b-instruct")
                self.assertIn(esperado, respuesta["text"])
                self.assertFalse(respuesta["queried"])
                modelo.assert_not_called()

    def test_pregunta_social_conserva_el_contexto_de_dolor(self):
        respuesta = self.continuar("Me duele la cabeza", "Hola, ¿y tú cómo estás?")
        self.assertIn("Muy bien", respuesta["text"])
        seguimiento = servidor.answer("No tengo alergias", [], previous_health=respuesta["health_question"])
        self.assertIn("dolor de cabeza", seguimiento["text"])
        self.assertTrue(seguimiento["products"])

    def test_saludo_acompana_una_consulta_real(self):
        producto = servidor.answer("Hola, ¿tienen Miodel?", [])
        self.assertIn("7752301000311", {p["sku"] for p in producto["products"]})
        urgencia = servidor.answer("Hola, no puedo respirar", [])
        self.assertIn("emergencia ahora", urgencia["text"])

    def test_lenguaje_coloquial(self):
        for mensaje, zona in (
            ("Me molesta un molar al morder", "dientes"),
            ("Tengo una punzada en el talón", "extremidad"),
            ("Me punza la sien al levantarme", "dolor de cabeza"),
            ("Me duele la rodilla, no me duele la espalda", "articulación"),
        ):
            with self.subTest(mensaje=mensaje):
                respuesta = servidor.answer(mensaje, [])
                self.assertTrue(respuesta["health"])
                self.assertIn(zona, respuesta["text"])

    def test_pregunta_breve_conserva_el_dolor(self):
        respuesta = self.continuar("Me molesta un molar al morder", "Desde hoy")
        self.assertIn("dientes", respuesta["text"])
        self.assertNotIn("¿Desde cuándo empezó?", respuesta["text"])

    def test_duracion_de_migrana_con_y_sin_sintoma_previo(self):
        for turnos in (
            ("empezo hace 1 dia", "tienes algo para la migrana"),
            ("Tengo migraña", "empezo hace 1 dia", "tienes algo para la migrana"),
        ):
            with self.subTest(turnos=turnos), patch.object(servidor, "ai_answer") as modelo:
                anterior = ""
                for mensaje in turnos:
                    respuesta = servidor.answer(mensaje, [], "qwen3:4b-instruct", previous_health=anterior)
                    self.assertTrue(respuesta["health"])
                    anterior = respuesta["health_question"]
                self.assertIn("hace 1 dia", anterior)
                self.assertNotIn("¿Hace cuánto empezó?", respuesta["text"])
                self.assertFalse(respuesta["products"])
                self.assertFalse(respuesta["catalog_products"])
                self.assertIn("¿Tienes alergias a medicamentos?", respuesta["text"])
                modelo.assert_not_called()

    def test_inventario_para_migrana_muestra_solo_stock_disponible(self):
        inventario = servidor.inventory()
        for producto in inventario:
            if producto["sku"] == "7751207001767":
                producto["stock"] = 0
        with patch.object(servidor, "inventory", return_value=inventario):
            respuesta = self.continuar("¿Qué pastillas tienen para la migraña?", "No tengo alergias a medicamentos")
        self.assertFalse(respuesta["products"])
        codigos = {p["sku"] for p in respuesta["catalog_products"]}
        self.assertIn("7750831017458", codigos)
        self.assertNotIn("7751207001767", codigos)

    def test_migrana_con_alarma_no_muestra_disponibilidad(self):
        respuesta = self.continuar("Tienes algo para la migraña", "Empezó de golpe")
        self.assertIn("emergencia ahora", respuesta["text"])
        self.assertFalse(respuesta["catalog_products"])

    def test_muestra_catalogo_del_sintoma(self):
        for mensaje, sku in (
            ("¿Qué tienen para la acidez?", "P0797"),
            ("Busco algo para el estreñimiento", "7896070607620"),
            ("¿Tienen algo para la alergia nasal?", "7750304005593"),
        ):
            with self.subTest(mensaje=mensaje):
                respuesta = servidor.answer(mensaje, [])
                self.assertTrue(respuesta["health"])
                self.assertFalse(respuesta["products"])
                self.assertIn(sku, {p["sku"] for p in respuesta["catalog_products"]})

    def test_sintomas_digestivos_con_riesgo_evitan_mostrar_productos(self):
        respuesta = servidor.answer("Tengo estreñimiento y me duele la barriga", [])
        self.assertIn("consulta a un profesional", respuesta["text"])
        self.assertFalse(respuesta["catalog_products"])

    def test_opcion_de_catalogo_para_migrana_diagnosticada_y_leve(self):
        respuesta = self.continuar("Tengo migraña diagnosticada y es leve", "No tengo alergias a medicamentos")
        self.assertIn("7702605151660", {producto["sku"] for producto in respuesta["products"]})
        self.assertIn("pregunta a un farmacéutico", respuesta["text"])

    def test_migrana_con_alarma_no_muestra_productos(self):
        respuesta = self.continuar("Tengo migraña diagnosticada y es leve", "Empezó de golpe")
        self.assertIn("emergencia ahora", respuesta["text"])
        self.assertFalse(respuesta["products"])

    def test_filtro_de_alergia_antes_del_analgesico(self):
        inicial = servidor.answer("Me duele la cabeza", [])
        self.assertIn("¿Tienes alergias a medicamentos?", inicial["text"])
        self.assertFalse(inicial["products"])
        negativa = self.continuar("Me duele la cabeza", "No tengo alergias a medicamentos")
        self.assertIn("7702605151660", {p["sku"] for p in negativa["products"]})
        positiva = self.continuar("Me duele la cabeza", "Soy alérgico al paracetamol")
        self.assertFalse(positiva["products"])

    def test_ibuprofeno_se_muestra_para_dolor_menstrual_leve_tras_pregunta(self):
        inicial = "Tengo cólicos menstruales leves"
        self.assertIn("¿Tienes alergias a medicamentos?", servidor.answer(inicial, [])["text"])
        respuesta = self.continuar(inicial, "No soy alérgica a ningún medicamento")
        self.assertIn("7702605151196-7750215496909", {p["sku"] for p in respuesta["catalog_products"]})
        embarazo = self.continuar(inicial, "Estoy embarazada y no tengo alergias")
        self.assertFalse(embarazo["catalog_products"])

    def test_consulta_de_inventario_de_analgesicos(self):
        respuesta = servidor.answer("¿Qué analgésicos tienen?", [])
        self.assertFalse(respuesta.get("health"))
        self.assertTrue(respuesta["products"])

    def test_alarma_puede_aparecer_en_otro_turno(self):
        for inicial, siguiente in (
            ("Tengo el cuello tieso", "También tengo fiebre"),
            ("Me duele la zona lumbar", "Se me durmió la zona genital"),
        ):
            with self.subTest(siguiente=siguiente):
                respuesta = self.continuar(inicial, siguiente)
                self.assertIn("emergencia ahora", respuesta["text"])
                self.assertFalse(respuesta["products"])

    def test_prioriza_alarma_sobre_la_compra(self):
        respuesta = servidor.answer("¿Tienen paracetamol? Me duele la garganta y no puedo ni tragar", [])
        self.assertIn("emergencia ahora", respuesta["text"])
        self.assertFalse(respuesta["products"])
        self.assertFalse(respuesta["prevention_products"])

    def test_senales_negadas(self):
        for mensaje, zona in (
            ("Me arde la garganta, pero no tengo dificultad para respirar", "dolor de garganta"),
            ("Me molesta el estómago y no he vomitado sangre", "dolor abdominal"),
        ):
            with self.subTest(mensaje=mensaje):
                respuesta = servidor.answer(mensaje, [])
                self.assertIn(zona, respuesta["text"])
                self.assertNotIn("emergencia ahora", respuesta["text"])

    def test_cambia_de_salud_a_catalogo(self):
        respuesta = self.continuar("Me duele el cuello", "¿Tienes hilo dental Colgate?")
        self.assertFalse(respuesta.get("health"))
        self.assertIn("7891024183021", {p["sku"] for p in respuesta["products"]})
