# Ciclo automatico autor / jueces

Un agente **autor** con todo el contexto del proyecto escribe una version del
manuscrito. Un panel de **jueces independientes**, cada uno en un modelo de un
laboratorio distinto y sin ningun contexto previo, la evalua por separado. El
autor atiende todos los informes, produce la siguiente version y una carta de
respuesta. El ciclo se repite **hasta que todos los jueces aprueban**, o hasta
agotar el tope de rondas. Al final queda `FINAL.md` para que lo revises tu.

Todo corre contra los despliegues de Microsoft Foundry del proyecto
`mf-mz-mindtrack`, asi que el gasto cae en la suscripcion **Academia -
Mindtrack (S.807)** y se concilia desde Cost Management.

---

## Puesta en marcha: dos comandos

Abre una terminal en la carpeta del repositorio y corre esto:

```bash
cd /media/mahdi/EEAA1F77AA1F3B91/Github/Mindtrack
python3 revision_manuscrito/configurar.py
```

Te va a pedir la llave de la API. Esta en la pagina de inicio del proyecto en
Foundry, campo *API key*, con su boton de copiar. **No se vera nada mientras la
pegas**: es a proposito. Presiona Enter y el script la guarda en `.env` y
enseguida llama a cada despliegue para confirmar que responde.

Si todo sale en `ok`, ya esta. Ese paso se hace una sola vez.

Luego, cada corrida:

```bash
python3 revision_manuscrito/ciclo_revision.py --manuscrito TU_BORRADOR.md
```

No hace falta instalar nada, ni activar un entorno, ni tener `pip`. Los scripts
usan solo la biblioteca estandar de Python 3, asi que corren igual desde Linux
y desde Windows sobre la misma carpeta.

---

## Que modelos cubre el credito

Foundry separa los modelos en dos grupos y eso decide quien paga:

- **Direct from Azure**: se facturan con el resto del consumo de Azure, o sea
  con el credito del convenio. Aqui estan OpenAI, Microsoft, xAI, Moonshot AI,
  DeepSeek, Mistral AI, Cohere y Black Forest Labs.
- **Partners and Community**: Anthropic. Su ficha dice literalmente que *"Azure
  credits cannot be applied to Claude models"*. No sirven para ejercer el
  credito.

**Google no esta.** Busque "gemini" en todo el catalogo, con los filtros
abiertos, y da cero resultados: Google no publica en Foundry, asi que Gemini no
es una opcion por esta via.

**Mistral si esta, pero es un escalon abajo.** Los cinco modelos de Mistral
(`Mistral-Large-3`, `mistral-large-4-latest`, `mistral-medium-3-5` y dos de
OCR) estan topados en 128k de contexto y **4,096 tokens de salida**, y ninguno
aparece en el leaderboard de Foundry. Para un informe de revision largo ese
tope de salida aprieta.

Lo que si vale la pena, por indice de calidad del leaderboard de Foundry:

| Modelo | Laboratorio | Calidad | Contexto / salida | Estado |
|---|---|---|---|---|
| `gpt-6.2-astra` | OpenAI | **0.87** | 1.05M / 128k | GA, desplegado |
| `gpt-6-astra` | OpenAI | 0.86 | 1.1M / 128k | GA |
| `gpt-6.2-sol` | OpenAI | 0.85 | 1.1M / 128k | GA |
| `Kimi-K3.1-Pro` | Moonshot AI | ~0.83 | 1M / 262k | GA, desplegado |
| `DeepSeek-V4.1-Flash` | DeepSeek | 0.82 | 1M / 128k | Preview |
| `grok-4.3` | xAI | 0.81 | 200k / 8.2k | Preview |

Para comparar: el mejor Claude del catalogo marca 0.89 y el mejor OpenAI 0.87,
asi que renunciar a Anthropic cuesta poco en calidad y resuelve el problema de
facturacion. `grok-4.7` y `grok-4.6` aparecen en el catalogo pero sin region
asignada ("Hosted on: Not available"), asi que no se pueden desplegar aqui.

### El panel

Por defecto son dos jueces, `gpt-6.2-astra` y `Kimi-K3.1-Pro`. Dos
laboratorios distintos a proposito: dos jueces del mismo modelo comparten los
mismos puntos ciegos, asi que el segundo informe confirma al primero en vez de
contrastarlo.

Para agregar un tercero de otro laboratorio, primero despliegalo en Foundry
(Build > Models > Deployments > Deploy a base model, buscalo por nombre,
opciones por defecto) y luego:

```bash
python3 revision_manuscrito/ciclo_revision.py --manuscrito borrador.md \
    --jueces gpt-6.2-astra Kimi-K3.1-Pro grok-4.3
```

Un despliegue no cuesta nada mientras no se use: se paga por token, no por
tenerlo creado.

---

## Quien escribe

Dos opciones, y la diferencia es quien paga el trabajo de autor.

**Autor en Azure (`gpt-6.2-astra`, por defecto).** Todo el ciclo corre solo, sin
que nadie intervenga. Un comando y se acabo.

**Autor en Claude.** Claude escribe las versiones y el panel de Azure las
juzga. La escritura no toca el credito del convenio, solo lo hacen los jueces.
Para eso esta el modo panel suelto:

```bash
python3 revision_manuscrito/ciclo_revision.py --manuscrito v1.md --solo-jueces
```

Eso escribe los informes y los veredictos, Claude los atiende y produce la
siguiente version, y se repite. Mismo resultado, mejor prosa, y el credito solo
se gasta en juzgar.

---

## Uso

Pon en `revision_manuscrito/contexto/` lo que el autor deba conocer y los
jueces no: el protocolo, la revista objetivo, los criterios del comite, notas de
coautores. Admite `.md`, `.txt`, `.csv` y `.json`.

```bash
python3 revision_manuscrito/ciclo_revision.py \
    --manuscrito borrador.md \
    --contexto revision_manuscrito/contexto \
    --max-rondas 3
```

| Opcion | Para que |
|---|---|
| `--max-rondas N` | Tope de rondas. El ciclo para antes si todos aprueban. |
| `--jueces A B C` | Que despliegues forman el panel. |
| `--solo-jueces` | Correr el panel una vez y escribir los informes. |
| `--usar-borrador-tal-cual` | Que la ronda 1 juzgue tu texto sin que el autor lo reescriba antes. |
| `--modelo-autor` | Cambiar el modelo del autor. |
| `--probar` | Verificar que los despliegues responden. |

Sin `--manuscrito`, el autor redacta desde cero con el contexto.

### Cuando para el ciclo

Cada juez abre su informe con una linea `Recomendacion: aceptar | revision
menor | revision mayor | rechazar`. El ciclo se detiene en cuanto **todos**
dicen *aceptar* o *revision menor*; cualquier otra cosa manda otra ronda. Si un
juez no respeta el formato, su veredicto cuenta como indeterminado y el ciclo
sigue, que es el lado seguro del error.

Si se agotan las rondas sin acuerdo, el resultado igual queda en `FINAL.md` y
`resumen.json` dice `"aprobado_por_unanimidad": false`.

---

## Que queda al terminar

Cada corrida crea `corridas/AAAAMMDD_HHMMSS/` con todo el rastro:

```
00_contexto_del_autor.md       lo que recibio el autor
v1.md                          version que fue a la ronda 1
ronda1_juez_A_gpt-6.2-astra.md
ronda1_juez_B_Kimi-K3.1-Pro.md
ronda1_carta_de_respuesta.md   punto por punto, que cambio y que no
v2.md
ronda2_...                     lo mismo para las rondas siguientes
ronda2_veredictos.md           el acta de aprobacion, si la hubo
FINAL.md                       lo que revisas tu
resumen.json                   modelos, veredictos, tokens y tiempos por paso
```

Cada archivo se escribe en cuanto se produce: si la corrida se corta, lo
anterior no se pierde.

---

## Independencia de los jueces

No es una forma de hablar. Cada evaluacion es una llamada nueva cuyo contenido
completo es la consigna de juez mas el texto del manuscrito. El juez no recibe:

- el contexto del proyecto que si tiene el autor,
- las versiones anteriores,
- el informe de otro juez,
- su propio informe de la ronda anterior,
- la carta de respuesta del autor.

`prueba_offline.py` comprueba esas cinco condiciones, mas el paro automatico al
aprobar y la lectura de veredictos mal formateados, sin tocar la red ni gastar
un token:

```bash
python3 revision_manuscrito/prueba_offline.py
```

---

## Cuanto tarda y cuanto gasta

Con dos jueces, cada ronda son tres llamadas, mas una para la version inicial.
Para un manuscrito de unas 8,000 palabras, una corrida de dos rondas suele
quedar en el orden de **10 a 25 minutos** y unos **100,000 tokens de entrada y
50,000 de salida**. Minutos, no horas.

`resumen.json` trae los tokens reales de cada paso. Las tarifas estan en la
ficha de cada modelo en Foundry (*View pricing*) y el gasto agregado en Cost
Management con alcance a `rg-mf-mz-mindtrack`.

---

## Limites que conviene tener presentes

- **Esto no sustituye la revision por pares.** Son modelos leyendo un texto, no
  expertos del campo con responsabilidad sobre el dictamen. Sirve para llegar a
  la revision real con menos defectos evidentes.
- **La aprobacion unanime no quiere decir que el trabajo este bien.** Quiere
  decir que ningun juez encontro mas objeciones mayores. Es un piso, no un
  techo, y despues de dos o tres rondas los jueces tienden a aprobar de todos
  modos.
- **Busca `[PENDIENTE: ...]` en `FINAL.md`** antes de hacer nada con el texto:
  ahi marca el autor lo que solo tu puedes aportar.
- **Compara `v1.md` con `FINAL.md`.** En varias rondas el texto cambia bastante
  y conviene ver que no se perdio nada tuyo.
- **Gobernanza de datos.** Los despliegues son Global Standard: la peticion
  puede procesarse fuera de la geografia de Azure del recurso, aunque el
  almacenamiento se queda en ella. Para un manuscrito propio no hay problema;
  para texto del corpus clinico aplica la nota de gobernanza del proyecto y
  habria que usar un despliegue Data Zone.
- Las corridas quedan fuera del control de versiones: contienen el manuscrito
  completo.

---

## Archivos

| Archivo | Que hace |
|---|---|
| `configurar.py` | Guarda la llave y comprueba los despliegues. Se corre una vez. |
| `ciclo_revision.py` | El ciclo y las consignas de autor y juez. |
| `foundry.py` | Cliente HTTP minimo con reintentos y conteo de tokens. |
| `prueba_offline.py` | Prueba el ciclo sin red ni gasto. |
