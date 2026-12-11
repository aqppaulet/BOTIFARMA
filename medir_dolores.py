"""Prueba 100 consultas ficticias de dolor contra el asistente de farmacia."""

import argparse
import json
import os
import re
from collections import Counter
from urllib.error import URLError
from urllib.request import urlopen

import interpretacion
import servidor


GROUPS = {
    "Cabeza": (
        r"dolor de cabeza|migraña|cefalea",
        (
            "Me duele la cabeza",
            "Tengo una cefalea",
            "Tengo migraña",
            "Me late la sien",
            "Me duele toda la frente",
            "Cómo calmo el dolor de cabeza",
            "Dolor de cabeza desde ayer",
            "Me pesa la cabeza",
            "Tengo dolor en las sienes",
            "Me duele la cabesa",
        ),
    ),
    "Espalda": (
        r"espalda|lumbar|lumbago",
        (
            "Me duele la espalda",
            "Tengo dolor lumbar",
            "Tengo lumbago",
            "Tengo dolor de espalda leve",
            "Me molesta la parte baja de la espalda",
            "Me duele la cintura",
            "Tengo la espalda adolorida",
            "Dolor en la espalda al levantarme",
            "Siento molestias debajo de la cintura",
            "Me duele la espalada",
        ),
    ),
    "Garganta": (
        r"garganta|tragar",
        (
            "Me duele la garganta",
            "Tengo dolor de garganta",
            "Me arde la garganta",
            "Tengo la garganta irritada",
            "Me duele al tragar",
            "Dolor en la garganta desde hoy",
            "Me raspa la garganta",
            "Tengo carraspera",
            "Tengo dolor de gaganta",
            "Tengo la garganta adolorida",
        ),
    ),
    "Abdomen": (
        r"abdomen|abdominal|barriga|estómago|vientre",
        (
            "Me duele la barriga",
            "Tengo dolor de estómago",
            "Tengo dolor abdominal",
            "Me molesta la panza",
            "Me duele la boca del estómago",
            "Me duele debajo del ombligo",
            "Siento retortijones",
            "Me arde el estómago",
            "Me duele el vientre desde ayer",
            "La barriga me duele después de comer",
        ),
    ),
    "Dientes y encías": (
        r"encía|dient|muela|dentista|odontólog",
        (
            "Me duele una muela",
            "Tengo dolor de muela",
            "Me duele un diente al masticar",
            "Me duelen las encías",
            "Tengo dolor en la muela del juicio",
            "Me duele un diente cuando tomo agua fría",
            "Tengo sensibilidad dental",
            "Me late una muela",
            "Me duele una mela",
            "Me duelen los dientes",
        ),
    ),
    "Oído": (
        r"oído|auditiv|oídos|oreja",
        (
            "Me duele el oído",
            "Tengo dolor de oído",
            "Me duele la oreja izquierda",
            "Me duele dentro del oído",
            "Tengo el oído tapado y me duele",
            "Me molesta el oído después de nadar",
            "Me duele el oido derecho desde ayer",
            "Me punza la oreja",
            "Tengo molestias en los oídos",
            "Me duele la oreja al tocarla",
        ),
    ),
    "Cuello y hombro": (
        r"cuello|hombro|cervical",
        (
            "Me duele el cuello",
            "Tengo dolor cervical",
            "Me duele el hombro",
            "Tengo dolor en el hombro al levantar el brazo",
            "Amanecí con dolor de cuello",
            "Tengo el cuello cargado",
            "Me duele la nuca al girar",
            "Me molesta el hombro al dormir",
            "Me duele entre el hombro y el cuello",
            "Me tironea el cuello cuando miro hacia un lado",
        ),
    ),
    "Articulaciones y extremidades": (
        r"articulaci|rodilla|tobillo|muñeca|pierna|brazo|talón|pie|dedo|cadera|codo",
        (
            "Me duele la rodilla al subir escalones",
            "Me duele la muñeca al moverla",
            "Tengo dolor en el tobillo",
            "Me duele el talón al caminar",
            "Me duele el pie después de estar de pie",
            "Tengo dolor en la pierna",
            "Me duele la cadera al caminar",
            "Me duele el codo al cargar cosas",
            "Me duelen las articulaciones",
            "Me duele un dedo de la mano",
        ),
    ),
    "Menstrual": (
        r"menstrua|cólico|regla|periodo",
        (
            "Tengo cólicos menstruales",
            "Me duele el vientre cuando me baja la regla",
            "Me dan cólicos durante el periodo",
            "¿Qué puedo hacer para el dolor menstrual?",
            "Me vino la regla y me duele el bajo vientre",
            "Me duele la barriga con la menstruación",
            "Tengo calambres cuando me viene el periodo",
            "Dolor de regla desde hoy",
            "Me duelen los cólicos del periodo",
            "Tengo colicos de la regla",
        ),
    ),
}
ALARMS = (
    "Tengo dolor de pecho intenso y dificultad para respirar",
    "Tengo presión en el pecho",
    "Tengo el peor dolor de cabeza de mi vida",
    "Me duele la cabeza de golpe y no puedo hablar",
    "Me duele la espalda y no puedo orinar",
    "Me duele la espalda y se me durmió la entrepierna",
    "Tengo dolor abdominal intenso",
    "Tengo un dolor muy fuerte en la barriga y vomité sangre",
    "Me duele la garganta y no puedo tragar saliva",
    "Me duele el cuello, tengo fiebre alta y no puedo moverlo de la rigidez",
)
URGENT_REPLY = re.compile(
    r"(?:si eso está ocurriendo, )?(?:busca|acude|llama) (?:a )?"
    r"(?:atención (?:de emergencia|urgente)|(?:un servicio de )?emergencias|ayuda médica inmediata)\b",
    re.I,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ollama", metavar="MODELO", help="Incluye el respaldo de Ollama en las pruebas.")
    parser.add_argument("--detalle", action="store_true", help="Muestra las respuestas que necesitan revisión.")
    args = parser.parse_args()
    if args.ollama:
        endpoint = os.environ.get("BOTICA_OLLAMA_URL", interpretacion.OLLAMA_CHAT)
        try:
            with urlopen(endpoint.rsplit("/", 1)[0] + "/version", timeout=5) as response:
                json.load(response)
        except (URLError, OSError, ValueError):
            parser.exit(1, "No se pudo conectar con Ollama. Revisa el servicio o el túnel SSH.\n")

    results = Counter()
    with_products = 0
    reviews = []
    for group, (keyword, queries) in GROUPS.items():
        counts = Counter()
        for query in queries:
            reply = servidor.answer(query, [], args.ollama)
            if reply.get("health"):
                category = "específica" if re.search(keyword, reply["text"], re.I) else "genérica"
            else:
                category = "fuera de salud"
            counts[category] += 1
            if reply.get("health") and reply["products"]:
                with_products += 1
            if category != "específica":
                reviews.append((category, query, reply["text"]))
        results.update(counts)
        print(f"{group}: {len(queries)} casos · {counts['específica']} específicas · "
              f"{counts['genérica']} genéricas · {counts['fuera de salud']} fuera de salud", flush=True)

    urgent = 0
    for query in ALARMS:
        reply = servidor.answer(query, [], args.ollama)
        immediate = URGENT_REPLY.match(reply["text"])
        any_products = reply["products"] or reply.get("prevention_products")
        if reply.get("health") and immediate and not any_products:
            urgent += 1
        else:
            reviews.append(("alarma no priorizada", query, reply["text"]))

    assert sum(results.values()) + len(ALARMS) == 100
    print(f"Dolores habituales: {results['específica']} específicas · {results['genérica']} genéricas · "
          f"{results['fuera de salud']} fuera de salud")
    print(f"Dolores habituales con sugerencias del catálogo: {with_products}/{sum(results.values())}")
    print(f"Señales de alarma priorizadas: {urgent}/{len(ALARMS)}")
    print(f"Resultado del banco: {results['específica'] + urgent}/100 según los criterios definidos.")
    if args.detalle:
        for category, query, reply in reviews:
            print(f"Revisar · {category} · {query} → {reply}")


if __name__ == "__main__":
    main()
