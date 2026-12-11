"""Verifica el transporte y el respaldo de Gemini sin llamadas externas."""

import json
import unittest
from io import BytesIO
from urllib.error import HTTPError
from unittest.mock import patch

import interpretacion
import servidor


class GeminiTest(unittest.TestCase):
    def test_401_registra_el_motivo_sin_mostrar_datos_privados(self):
        body = {"error": {
            "status": "UNAUTHENTICATED", "message": "clave-confidencial",
            "details": [{"reason": "ACCESS_TOKEN_TYPE_UNSUPPORTED"}],
        }}
        error = HTTPError(interpretacion.GEMINI_CHAT, 401, "Unauthorized", {},
                          BytesIO(json.dumps(body).encode()))
        with patch.object(interpretacion, "open_model_request", side_effect=error), self.assertLogs(
            interpretacion.LOGGER, level="WARNING",
        ) as logs:
            plan = interpretacion.interpret(interpretacion.GEMINI_MODEL, "Hola", [], [],
                                             gemini_key="clave-de-prueba")
        self.assertIsNone(plan)
        self.assertIn("HTTP 401 (ACCESS_TOKEN_TYPE_UNSUPPORTED)", logs.output[0])
        self.assertNotIn("clave-confidencial", logs.output[0])

    def test_interpreta_la_respuesta_estructurada(self):
        plan = {
            "tipo": "salud", "skus": [], "stock": "cualquiera",
            "maximo_centimos": -1, "precio_ascendente": False, "solo_uno": False,
            "equivalencia": "ninguna",
        }
        envelope = {"candidates": [{
            "finishReason": "STOP",
            "content": {"parts": [{"thought": True, "text": "internal"}, {"text": json.dumps(plan)}]},
        }]}
        with patch.object(interpretacion, "open_model_request", return_value=BytesIO(json.dumps(envelope).encode())) as send:
            response = servidor.answer(
                "¿Qué pomadas parael acne podría usar?", [], interpretacion.GEMINI_MODEL, gemini_key="clave-de-prueba",
            )
        request = send.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/gemini-3.5-flash-lite:generateContent"))
        self.assertEqual(dict(request.header_items())["X-goog-api-key"], "clave-de-prueba")
        payload = json.loads(request.data)
        self.assertNotIn(b"clave-de-prueba", request.data)
        self.assertEqual(payload["generationConfig"]["responseMimeType"], "application/json")
        self.assertTrue(response["health"])
        self.assertFalse(response["products"])

    def test_con_limite_de_cuota_responde_con_reglas(self):
        error = HTTPError(interpretacion.GEMINI_CHAT, 429, "Too Many Requests", {}, None)
        with patch.object(interpretacion, "open_model_request", side_effect=error), self.assertLogs(
            interpretacion.LOGGER, level="WARNING",
        ) as logs:
            response = servidor.answer("¿Me orientas con esta consulta?", [],
                                        interpretacion.GEMINI_MODEL, gemini_key="clave-de-prueba")
        self.assertEqual(response["mode"], "respaldo")
        self.assertIn("HTTP 429", logs.output[0])
        self.assertNotIn("clave-de-prueba", logs.output[0])

    def test_vitaminas_busca_en_sqlite_sin_gemini(self):
        for query in ("y vitaminas", "¿Qué vitaminas tienen?", "vitaminas disponibles"):
            with self.subTest(query=query), patch.object(interpretacion, "open_model_request") as send:
                response = servidor.answer(query, ["P0868"], interpretacion.GEMINI_MODEL,
                                            gemini_key="clave-de-prueba")
                send.assert_not_called()
                self.assertTrue(response["queried"])
                self.assertIn("P1611", [product["sku"] for product in response["products"]])
                self.assertTrue(all(product["stock"] > 0 for product in response["products"]))

    def test_las_urgencias_no_llaman_a_gemini(self):
        with patch.object(interpretacion, "open_model_request") as send:
            response = servidor.answer("No puedo respirar", [], interpretacion.GEMINI_MODEL,
                                        gemini_key="clave-de-prueba")
        send.assert_not_called()
        self.assertIn("emergencia ahora", response["text"])
