"""Mide 100 consultas de catálogo sin modificar SQLite."""

import argparse
import io
import json
import os
import re
import sys
from collections import Counter
from time import monotonic
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import Request

import interpretacion
import servidor
from interpretacion import open_model_request


PRODUCTS = (
    ("7752301000311", "miodel", "relax", ("miodle", "miodell", "miode", "mioed")),
    ("7702605151660", "paracetamol", "genérico 500mg", ("paraectamol", "parracetamol", "paracetmol", "paratcmol")),
    ("7750831017922", "rhino", "bb gotas nasales", ("rhnio", "rhhino", "rhno", "rhnn")),
    ("P0250", "caliente", "bolsa de agua", ("calietne", "caliiente", "calinte", "caletne")),
    ("7753803000816", "rehydran", "sobres", ("rehdyran", "rehyydran", "rehydrn", "rehidrn")),
    ("P0720", "estériles", "gasas cortadas 5 x 5", ("estérlies", "estériiles", "estérles", "estrels")),
    ("P1611", "vitamina", "c 1g", ("vtiamina", "vittamina", "vitamna", "vtamna")),
    ("P0868", "jabón", "dove", ("jaóbn", "jabbón", "jabó", "jbo")),
    ("7891024183021", "colgate", "hilo dental", ("clogate", "collgate", "colgte", "clgte")),
    ("P0476", "dermosol", "extrema spf 50 sachet", ("dermsool", "dermmosol", "dermsol", "drmsol")),
)


def make_cases():
    for sku, name, other_terms, (swap, insert, deletion, multiple) in PRODUCTS:
        terms = f"{name} {other_terms}"
        yield sku, "nombre y presentación", f"¿Tienen {terms}?"
        yield sku, "consulta de stock", f"¿Hay {terms}?"
        yield sku, "código exacto", f"¿Tienen {sku}?"
        yield sku, "mayúsculas", f"TIENES {terms.upper()}"
        yield sku, "letras intercambiadas", f"¿Tienes {swap} {other_terms}?"
        yield sku, "letra extra", f"¿Hay {insert} {other_terms}?"
        yield sku, "letra omitida", f"¿Tienen {deletion} {other_terms}?"
        yield sku, "varias erratas", f"¿Vendes {multiple} {other_terms}?"
        yield sku, "verbo mal escrito", f"¿Tiemes {terms}?"
        yield sku, "frase coloquial", f"Porfa, ¿me dices si queda {terms}?"


def access_error(exc, key):
    try:
        raw = exc.read(8192)
    except OSError:
        raw = b""
    try:
        error = json.loads(raw).get("error", {})
    except (ValueError, AttributeError, OSError):
        error = {}
    if not isinstance(error, dict):
        error = {}
    code = error.get("code")
    messages = {
        "model_permission_blocked_org": "El modelo está bloqueado en la configuración de la organización.",
        "model_permission_blocked_project": "El modelo está bloqueado en la configuración del proyecto.",
        "model_terms_required": "Groq indica que falta aceptar los términos de este modelo en su consola.",
    }
    detail = messages.get(code) if isinstance(code, str) else None
    if detail is None:
        if exc.code == 403 and raw.strip() == b"error code: 1010":
            detail = "Cloudflare rechazó el cliente HTTP. Si persiste con curl, contacta a Groq con el identificador de red."
        elif exc.code == 401:
            detail = "Comprueba que la clave corresponda a GroqCloud y siga activa."
        elif exc.headers and "text/html" in exc.headers.get("Content-Type", "").lower():
            detail = "El servidor devolvió una página HTML. Revisa si tu red o un proxy bloquea el acceso."
        else:
            detail = "Comprueba los permisos del modelo y el proyecto de la clave en la consola de GroqCloud."
    lines = [f"Groq devolvió HTTP {exc.code} al consultar el modelo. {detail}"]
    headers = exc.headers or {}
    content_type = headers.get("Content-Type", "")
    for label, value in (
        ("Tipo", error.get("type")),
        ("Código", code),
        ("Detalle", error.get("message") or (raw.decode("utf-8", "replace") if content_type.startswith("text/plain") else "")),
        ("ID de solicitud", headers.get("x-request-id") or headers.get("x-groq-request-id")),
        ("Identificador de red", headers.get("cf-ray")),
        ("Servidor", headers.get("Server")),
        ("Contenido", content_type or "tipo ausente"),
    ):
        if isinstance(value, str) and value.strip():
            value = value.replace(key, "[clave oculta]")
            value = re.sub(r"\b(?:gsk_|xai-)[a-zA-Z0-9_-]+", "[clave oculta]", value)
            value = " ".join(value.split())[:360]
            lines.append(f"{label} · {value}")
    if not raw:
        lines.append("El servidor no envió detalles en el cuerpo de la respuesta.")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--groq-real", action="store_true", help="Usa Groq y suma los tokens reportados por su API.")
    mode.add_argument("--verificar-groq", action="store_true", help="Comprueba la clave guardada con una llamada breve.")
    mode.add_argument("--ollama", metavar="MODELO", help="Mide el modelo local y los tokens que reporte Ollama.")
    args = parser.parse_args()
    key = None if args.ollama else "simulada"
    model = args.ollama or interpretacion.GROQ_MODEL
    live = bool(args.ollama or args.groq_real)
    provider = "Ollama" if args.ollama else "Groq"
    if args.groq_real or args.verificar_groq:
        key = os.environ.get("GROQ_API_KEY", "").strip()
        if not key:
            try:
                key = servidor.groq_key_path().read_text(encoding="utf-8").strip()
            except (OSError, UnicodeError):
                parser.error("No se pudo leer la clave local de Groq.")
        if not key:
            parser.error("La clave de Groq está vacía.")
    if args.verificar_groq:
        payload = {
            "model": interpretacion.GROQ_MODEL,
            "messages": [{"role": "user", "content": "Responde solo OK."}],
            "max_completion_tokens": 64,
            "reasoning_effort": "low",
        }
        request = Request(
            interpretacion.GROQ_CHAT, data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )
        try:
            with open_model_request(request, timeout=15) as response:
                data = json.load(response)
        except HTTPError as exc:
            parser.exit(1, access_error(exc, key) + "\n")
        except URLError as exc:
            parser.exit(1, f"{exc.reason}.\n")
        except (OSError, ValueError):
            parser.exit(1, "No se pudo obtener una respuesta válida de la API de Groq.\n")
        if not isinstance(data, dict) or not data.get("choices"):
            parser.exit(1, "Groq respondió sin una generación válida.\n")
        tokens = data.get("usage") or {}
        print(f"Clave aceptada por la API para {interpretacion.GROQ_MODEL}.")
        if type(tokens.get("total_tokens")) is int:
            print(f"Tokens de la comprobación: {tokens['total_tokens']}.")
        return
    catalog = servidor.inventory()
    attempted = 0
    usage = Counter()
    reported_usage = 0
    api_errors = Counter()
    totals = Counter()
    errors = Counter()
    cases_failed = []
    cases = list(make_cases())
    started = monotonic()
    if live:
        print(f"Ejecutando {len(cases)} casos con {provider} ({model}).", file=sys.stderr, flush=True)

    def count_api_requests(request, timeout):
        nonlocal attempted, reported_usage
        payload = json.loads(request.data)
        assert payload["model"] == model
        attempted += 1
        if not live:
            raise URLError("Groq simulado para medir el reconocimiento local")
        print(f"  Consultando a {provider} · llamada {attempted}…", file=sys.stderr, flush=True)
        try:
            with open_model_request(request, timeout=timeout) as response:
                body = response.read()
        except HTTPError as exc:
            if args.groq_real and exc.code in (401, 403):
                parser.exit(1, access_error(exc, key) + "\n")
            if args.ollama and exc.code == 404:
                parser.exit(1, "Ollama no encontró el modelo o la ruta configurada. Revisa `ollama list` y la URL.\n")
            api_errors[f"HTTP {exc.code}"] += 1
            raise
        except (URLError, OSError):
            if attempted == 1:
                parser.exit(1, f"Falló la conexión en la primera consulta real a {provider}. La medición no se completó.\n")
            api_errors["conexión"] += 1
            raise
        envelope = json.loads(body)
        tokens = envelope.get("usage", {})
        if args.ollama:
            prompt = envelope.get("prompt_eval_count")
            completion = envelope.get("eval_count")
            if type(prompt) is int and type(completion) is int:
                tokens = {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}
        if isinstance(tokens, dict) and type(tokens.get("total_tokens")) is int:
            reported_usage += 1
            for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
                if type(tokens.get(field)) is int:
                    usage[field] += tokens[field]
        return io.BytesIO(body)

    with patch.object(servidor, "inventory", return_value=catalog), patch.object(
        interpretacion, "open_model_request", side_effect=count_api_requests
    ):
        for index, (sku, kind, query) in enumerate(cases, start=1):
            totals[kind] += 1
            if live:
                print(f"Caso {index}/{len(cases)} · {query}", file=sys.stderr, flush=True)
            response = servidor.answer(query, [], model, groq_key=key)
            candidate_skus = {product["sku"] for product in response["products"]}
            recognized = sku in candidate_skus
            if recognized and response.get("confirm_product"):
                confirmed = servidor.answer("Confirmo el producto", [], confirmed_sku=sku)
                recognized = confirmed["context"] == [sku]
            if not recognized:
                errors[kind] += 1
                cases_failed.append((sku, kind, query))
            if live:
                print(
                    f"  Completados {index}/{len(cases)} · {index - len(cases_failed)} aciertos · "
                    f"{len(cases_failed)} fallos · {usage['total_tokens']} tokens reportados · "
                    f"{monotonic() - started:.0f} s",
                    file=sys.stderr, flush=True,
                )

    total = sum(totals.values())
    failed = sum(errors.values())
    assert total == 100
    for kind, count in totals.items():
        print(f"{kind}: {count - errors[kind]}/{count} correctas")
    print(f"Total: {total - failed}/{total} correctas. Error: {failed / total:.0%}.")
    if live:
        print(f"Llamadas a {provider}: {attempted}. Respuestas con consumo reportado: {reported_usage}.")
        print(f"Tokens reportados: {usage['total_tokens']} (entrada: {usage['prompt_tokens']}, salida: {usage['completion_tokens']}).")
        if api_errors:
            print(f"Errores de {provider}: {dict(api_errors)}.")
    else:
        print(f"Intentos con Groq simulado: {attempted}. Tokens reales consumidos: 0.")
    for sku, kind, query in cases_failed:
        print(f"FALLO · {kind} · {sku} · {query}")


if __name__ == "__main__":
    main()
