"""Asociaciones de uso del catálogo por presentación identificada."""

PRODUCTOS_POR_REGLA = {
    "migrana": {
        "skus": ("7759765002417", "7751207001767", "7750831017458", "P1428"),
        "uso": "Consulta al farmacéutico por los ingredientes y la condición de venta de esta presentación.",
        "fuente": "https://www.digemid.minsa.gob.pe/FichasTecnicas/",
    },
    "acidez": {
        "skus": ("P0797",),
        "uso": "Antiácido para consultar con un farmacéutico sobre la acidez ocasional.",
        "fuente": "https://www.medlineplus.gov/spanish/ency/patientinstructions/000198.htm",
    },
    "estrenimiento": {
        "skus": ("7896070607620",),
        "uso": "Laxante de uso a corto plazo. Consulta a un farmacéutico antes de usarlo.",
        "fuente": "https://medlineplus.gov/spanish/druginfo/meds/a601027-es.html",
    },
    "alergia_nasal": {
        "skus": ("7750304005593",),
        "uso": "Antihistamínico para consultar con un farmacéutico por estornudos y secreción nasal de origen alérgico.",
        "fuente": "https://medlineplus.gov/spanish/druginfo/meds/a697038-es.html",
    },
    "calor_espalda": {
        "skus": ("P0250",),
        "uso": "Calor suave para aliviar rigidez o espasmos. Envuelve la bolsa en una toalla antes de usarla.",
        "fuente": "https://www.nhs.uk/conditions/back-pain/",
    },
    "herida_leve": {
        "skus": ("CR01", "GA01", "P0139", "P0140", "P0719", "P0720", "P0721", "7751204001166"),
        "nombres": ("curitas", "gasas estériles"),
        "uso": "Cubrir cortes pequeños y raspaduras después de limpiarlos.",
        "fuente": "https://medlineplus.gov/spanish/ency/article/000043.htm",
    },
    "dolor_leve_adultos": {
        "skus": ("7702605151660", "7451079003486"),
        "nombres": ("paracetamol", "acetaminofén"),
        "uso": "Opción para consultar con un farmacéutico sobre el alivio del dolor leve en adultos.",
        "fuente": "https://www.digemid.minsa.gob.pe/Archivos/PortalWeb/Informativo/RegistroSanitario/ProductosFarmaceuticos/SinReceta/PARACETAMOL500_Tableta.pdf",
    },
    "dolor_menstrual": {
        "skus": ("7702605151196-7750215496909",),
        "uso": "Consulta al farmacéutico si esta presentación de ibuprofeno es adecuada para el dolor menstrual.",
        "fuente": "https://medlineplus.gov/spanish/druginfo/meds/a682159-es.html",
    },
    "congestion_nasal": {
        "skus": ("7750831017922",),
        "nombres": ("solución salina nasal", "suero fisiológico nasal", "aerosol nasal salino"),
        "uso": "Alivio temporal de la congestión nasal con solución salina.",
        "fuente": "https://www.cdc.gov/common-cold/es/treatment/manejo-del-resfriado-comun.html",
    },
    "diarrea_leve": {
        "skus": ("7753803000816", "P1317", "7501033961199/7501033961182", "7501033961168"),
        "nombres": ("sales de rehidratación oral", "solución de rehidratación oral", "suero oral"),
        "uso": "Reponer líquidos y electrolitos perdidos con la diarrea.",
        "fuente": "https://www.niddk.nih.gov/health-information/informacion-de-la-salud/enfermedades-digestivas/diarrea/tratamiento",
    },
    "higiene_de_manos": {
        "skus": ("JS01", "P8938932", "P0868", "P0870", "P0871", "P0872", "P0874", "P0885", "P0886"),
        "nombres": ("jabón suave", "jabón de manos", "jabón para manos"),
        "uso": "Lavado de manos con agua y jabón para ayudar a reducir el contagio.",
        "fuente": "https://www.cdc.gov/clean-hands/es/about/acerca-del-lavado-de-las-manos.html",
    },
    "proteccion_solar": {
        "skus": ("PS50", "7800004507979", "P0476", "P0248"),
        "nombres": ("protector solar FPS 50",),
        "uso": "Apoyo para prevenir quemaduras solares. Comprueba el amplio espectro y las instrucciones del envase.",
        "fuente": "https://www.fda.gov/drugs/understanding-over-counter-medicines/protectores-solares-como-ayudar-proteger-su-piel-del-sol",
    },
    "higiene_dental": {
        "skus": (
            "7750045135917", "7750045135931", "P783023", "8427426044739/8427426013131",
            "7891024183120", "7891024183021", "7891010038908-7891010038892", "7800005082222",
        ),
        "uso": "El hilo dental ayuda a limpiar entre los dientes como parte de la higiene diaria.",
        "fuente": "https://medlineplus.gov/spanish/ency/article/001957.htm",
    },
}

REGLA_POR_SKU = {
    sku: rule
    for rule, criteria in PRODUCTOS_POR_REGLA.items()
    for sku in criteria.get("skus", ())
}
