# Botica Lab

Proyecto local en español para consultar precios, presentaciones y stock. El catálogo incluye 3.822 productos importados de `ListaProductos_2026-12-09.xlsx`. Usa Python 3.8 o superior.

## Ejecutarlo

1. Abre una terminal dentro de la carpeta actualizada `botica-lab`.
2. Ejecuta `python3 servidor.py` (en Windows, `py servidor.py`).
3. Abre [http://127.0.0.1:8000](http://127.0.0.1:8000). Si el puerto ya está ocupado, ejecuta `python3 servidor.py --port 8001` y abre el puerto 8001.

El servidor importa `catalogo.csv` a `inventario.db` al iniciar. Las existencias editadas se conservan. Puedes detener el servidor con Ctrl+C.

El CSV contiene los códigos, nombres, unidades, precios de venta y cantidades reportadas del Excel. El panel muestra los precios en soles. Los 20 precios con valor cero aparecen como «Precio por confirmar». Cuando el saldo del Excel es negativo, el panel conserva el saldo reportado y muestra cero disponible hasta que se corrija el inventario. Las cantidades positivas pueden tener decimales. Los ocho productos de práctica quedan en la base y se ocultan del catálogo importado.

## Activar IA en internet con Groq

1. Crea una clave en [Groq Cloud](https://console.groq.com/keys).
2. Abre una terminal en la carpeta `botica-lab` y ejecuta el siguiente comando. Cuando el servidor te pida la clave, pégala y pulsa Enter. La terminal ocultará lo que pegues.

   ```bash
   python3 servidor.py --groq
   ```

3. Abre [http://127.0.0.1:8000](http://127.0.0.1:8000) y pregunta «¿Hay Omega 3?». Las consultas que el servidor resuelve localmente usan SQLite. Cuando Groq interpreta una consulta, la respuesta indica el modelo `openai/gpt-oss-20b`. Si la API falla o se agota la cuota, el chat responde con las reglas de respaldo.

Groq recibe el mensaje y, cuando hace falta, hasta 20 productos que coincidan con la consulta o el contexto. El servidor usa SQLite para consultar los precios y las existencias. Para iniciar sin una terminal interactiva, configura la variable de entorno `GROQ_API_KEY`.

El modo Groq usa `curl` para llamar a su API. Comprueba que esté disponible con `curl --version`.

Para guardar la clave y reutilizarla en esta computadora, ejecuta `python3 servidor.py --guardar-clave-groq` y pégala en el aviso de la terminal. Después inicia con `python3 servidor.py --groq`. En Linux se guarda en `~/.config/botica-lab/groq.key` (o bajo `XDG_CONFIG_HOME`) con permisos de lectura y escritura para tu usuario. Puedes ejecutar el primer comando de nuevo para reemplazarla. Si defines `GROQ_API_KEY`, el servidor usa ese valor primero.

## Activar Gemini

Crea una clave en [Google AI Studio](https://aistudio.google.com/apikey) y ejecuta:

```bash
python3 servidor.py --gemini
```

Pega la clave cuando la terminal la pida. En un servicio sin terminal, configura `GEMINI_API_KEY` como secreto de entorno. El servidor usa `gemini-3.5-flash-lite` por HTTPS con la biblioteca estándar de Python.

Cuando una consulta requiere el modelo, Gemini recibe el mensaje actual y hasta 20 productos candidatos. Python valida la respuesta, consulta SQLite y aplica las reglas de salud. Si Gemini falla, se usan las reglas locales.

Ejecuta `python3 servidor.py --verificar-gemini` para probar la API con una pregunta de ejemplo sin iniciar el servidor. Si falla, la terminal indica el código HTTP o el tipo de error sin imprimir la clave.

## Activar IA gratuita con Ollama

1. Instala [Ollama](https://ollama.com/download) y déjalo abierto. En Linux, si el servicio no está iniciado, ejecuta `ollama serve` en otra terminal.
2. Descarga Qwen3 4B Instruct con `ollama pull qwen3:4b-instruct`. El modelo ocupa aproximadamente 2,5 GB en disco.
3. Inicia el proyecto con `python3 servidor.py --modelo qwen3:4b-instruct` (en Windows, `py servidor.py --modelo qwen3:4b-instruct`).
4. Abre [http://127.0.0.1:8000](http://127.0.0.1:8000) y pregunta «Tengo 30 soles, ¿qué productos me alcanzan?». La respuesta indica si interpretó la pregunta el modelo o si se usaron reglas de respaldo.

Qwen3 corre en tu computadora y no requiere una clave de API. El modelo interpreta la pregunta y devuelve un JSON con los códigos y filtros. Python valida esos filtros y construye la respuesta con las cantidades, precios y presentaciones leídos de SQLite. Si Ollama no responde en 30 segundos, devuelve un error o produce un JSON inválido, el servidor vuelve a interpretar el mensaje por reglas.

Si Ollama corre en otra máquina, deja abierto un túnel SSH desde la computadora que sirve la web:

```bash
ssh -NT -o ExitOnForwardFailure=yes -L 127.0.0.1:11435:127.0.0.1:11434 usuario@servidor
```

En otra terminal, configura la dirección del túnel e inicia la web o corre las 100 pruebas:

```bash
export BOTICA_OLLAMA_URL=http://127.0.0.1:11435/api/chat
python3 servidor.py --modelo qwen3:4b-instruct
```

```bash
BOTICA_OLLAMA_URL=http://127.0.0.1:11435/api/chat python3 medir_reconocimiento.py --ollama qwen3:4b-instruct
```

## Prueba el flujo

1. En **Catálogo e inventario**, busca **P0719** o **gasas estériles**.
2. Abre **Uso del producto** para ver la orientación y su fuente. Los productos sin una indicación comprobada muestran una referencia para consultarla.
3. En el chat, prueba **«Me hice un corte leve, ¿qué tienen?»** y **«¿Para qué sirve P0719?»**.
4. Prueba **«Productos por menos de S/ 30»**. El chat muestra hasta 20 coincidencias. El buscador del catálogo permite recorrer todas las páginas.

## Ampliar el catálogo y las sugerencias

1. En `servidor.py`, añade una fila a `PRODUCTS` con un SKU único, nombre, categoría, presentación, precio en céntimos, stock y alias. Esta fila es un ejemplo ficticio de un paquete de apósitos a S/ 9.90 con 12 unidades:

   ```python
   ("CR02", "Apósitos adhesivos impermeables", "Botiquín", "10 unidades", 990, 12, "apositos impermeables|curitas impermeables"),
   ```

2. Para que se sugiera con cortes superficiales, añade `"CR02"` a los `skus` de la regla `herida_leve` en `reglas_catalogo.py`. El SKU identifica el producto aunque cambies su nombre. La lista `nombres` permite reconocer productos por su nombre exacto, ignorando mayúsculas y tildes.
3. Reinicia el servidor y pregunta «Me hice un corte leve, ¿qué tienen?». El servidor incorpora los SKU nuevos a SQLite al iniciar y conserva las existencias de los productos que ya estaban registrados. Las sugerencias solo muestran productos con stock.

Para añadir un síntoma nuevo, define en `health_response` las frases que lo identifican, la orientación y qué regla de productos aplica. Verifica la indicación de cada producto y conserva la prioridad de las señales de alarma.

## Cómo funciona

El chat ofrece orientación general para dolor de cabeza, molestias respiratorias, diarrea y heridas leves, además de prevención e higiene dental. Da prioridad a las señales de alarma que reconoce. El Excel no aporta fichas clínicas ni condición de venta. Las sugerencias automáticas se limitan a los SKU vinculados a una regla con fuente o a nombres completos definidos para esa regla. Para ampliar esta cobertura, revisa la presentación y su ficha antes de añadir el SKU en `reglas_catalogo.py`.

El árbol para consultas respiratorias revisa primero si hay señales que requieren atención médica. Luego distingue el dolor de garganta y la congestión nasal. Para el dolor leve puede mostrar el paracetamol del catálogo como opción para consultar con un farmacéutico si la persona es adulta. La solución salina nasal aparece cuando se menciona congestión. [Dolor de garganta, MedlinePlus](https://medlineplus.gov/spanish/ency/article/000655.htm) · [Manejo del resfriado, CDC](https://www.cdc.gov/common-cold/es/treatment/manejo-del-resfriado-comun.html)

Prueba «¿Cómo prevenir la gripe?» o «¿Cómo evito quemarme al sol?». Cuando hay existencias, aparecen jabones para el lavado de manos y protectores solares del catálogo, respectivamente. En una consulta por gripe, el jabón figura como apoyo para reducir el contagio. [Prevención de la influenza, CDC](https://www.cdc.gov/flu/es/prevention/habitos-saludables-para-prevenir-la-influenza.html) · [Protección solar, FDA](https://www.fda.gov/drugs/understanding-over-counter-medicines/protectores-solares-como-ayudar-proteger-su-piel-del-sol)

El chat también reconoce «tengo una erupción», «me salió un sarpullido» y «me salieron ronchas». Ofrece cuidados generales y señala cuándo buscar atención. [Erupción cutánea, MedlinePlus](https://medlineplus.gov/spanish/ency/article/003220.htm) · [Señales de alarma, Academia Estadounidense de Dermatología](https://www.aad.org/public/everyday-care/itchy-skin/rash/rash-101)

Fuentes de orientación. [Dolor de cabeza, MedlinePlus](https://medlineplus.gov/spanish/ency/article/003024.htm), [paracetamol, NHS](https://www.nhs.uk/medicines/paracetamol-for-adults/), [resfriado, CDC](https://www.cdc.gov/common-cold/es/treatment/manejo-del-resfriado-comun.html), [influenza, CDC](https://www.cdc.gov/flu/es/signs-symptoms/signos-y-sintomas-de-la-influenza.html), [diarrea, NIDDK](https://www.niddk.nih.gov/health-information/informacion-de-la-salud/enfermedades-digestivas/diarrea/tratamiento), [heridas, MedlinePlus](https://medlineplus.gov/spanish/ency/article/000043.htm) y [fiebre con síntomas compatibles con dengue, Minsa](https://www.gob.pe/63165-recibir-atencion-por-sospecha-de-dengue).

El navegador envía el mensaje y los códigos de los últimos productos mencionados a `POST /api/chat`. La función `answer` en `servidor.py` interpreta nombres, alias, categorías, disponibilidad y presupuestos mediante reglas en español. Lee SQLite al procesar la consulta y forma la respuesta con los resultados. El panel carga el catálogo con `GET /api/inventario` y guarda cantidades con `POST /api/stock`.

Si inicias el demo sin `--modelo`, `--groq` o `--gemini`, usa reglas y plantillas sin dependencias externas. Para experimentar con otras frases, revisa `answer`, `BUDGET` y la lista de alias. Los precios se guardan en céntimos enteros para aplicar los límites de presupuesto con exactitud.

El servidor escucha en tu propia computadora. El panel de stock está abierto para la práctica local.

## Desplegar FarmaChasqui en Ubuntu

El repositorio arranca con productos de demostración. Para usar el catálogo real, copia `catalogo.csv` directamente al servidor y reinicia la aplicación. El CSV y la base de datos son archivos locales y se excluyen de Git.

En el Ubuntu donde corre Ollama, clona el repositorio y levanta la aplicación. Conserva Ollama y Python en la interfaz local del servidor.

```bash
git clone https://github.com/aqppaulet/BOTIFARMA.git ~/BOTIFARMA
cd ~/BOTIFARMA
ollama pull qwen3:4b-instruct
BOTICA_OLLAMA_URL=http://127.0.0.1:11434/api/chat \
  python3 servidor.py --modelo qwen3:4b-instruct --solo-lectura
```

En otra terminal del servidor, comprueba ambas conexiones.

```bash
curl --fail http://127.0.0.1:8000/api/config
curl --fail http://127.0.0.1:11434/api/tags
```

Para mantener la aplicación activa, configura un servicio systemd con el usuario que clonó el repositorio. Sustituye `jp` y su carpeta si corresponde.

```ini
# /etc/systemd/system/farmachasqui.service
[Unit]
Description=FarmaChasqui
After=network.target ollama.service

[Service]
User=jp
WorkingDirectory=/home/jp/BOTIFARMA
Environment=BOTICA_OLLAMA_URL=http://127.0.0.1:11434/api/chat
ExecStart=/usr/bin/python3 servidor.py --modelo qwen3:4b-instruct --solo-lectura
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Detén la instancia iniciada manualmente antes de habilitar el servicio con `sudo systemctl daemon-reload` y `sudo systemctl enable --now farmachasqui`.

Para publicar la web, configura un proxy HTTPS o un túnel en Ubuntu con destino `http://127.0.0.1:8000`. Si ya tienes un dominio y un Caddy accesible desde Internet, añade una entrada de este tipo a su configuración.

```caddyfile
farmachasqui.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

El navegador consulta el mismo dominio para cargar la web y llamar a `/api/chat`. La conexión a Ollama queda dentro del servidor.
