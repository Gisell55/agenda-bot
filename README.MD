# Simulador de agenda para Javier Cruz & Co

Chatbot tipo WhatsApp para tutorías en línea 1 a 1. Responde la consulta inicial, ofrece horarios reales, agenda (incluso tutorías recurrentes), envía el enlace, recuerda 24 horas antes y maneja cambios, cancelaciones, envia enlaces (ficticios). Todo lo delicado pasa a una persona. Los datos son ficticios.

## 1. Requisitos

- Windows con VS Code y Python 3.11 o superior.
- Una clave de un LLM con API compatible con OpenAI y soporte de herramientas (tool calling): Groq, Gemini u OpenRouter.

## 2. Instalación

1. Abre la carpeta `agenda-bot` en VS Code y una terminal nueva (Terminal, Nueva terminal).
2. Crea y activa el entorno virtual (solo la primera vez se crea):
   ```
   python -m venv .venv
   .venv\Scripts\activate
   ```
   La línea de la terminal debe empezar con `(.venv)`. Actívalo en cada terminal nueva.
3. Crea `requirements.txt` con este contenido e instálalo:
   ```
   fastapi==0.165.0
   uvicorn==0.54.0
   openai==3.59.0
   python-dotenv==1.2.4
   tzdata==2026.6
   ```
   ```
   python -m pip install -r requirements.txt
   ```
   `tzdata` es necesario en Windows para las zonas horarias.
4. Crea el archivo `.env` (nunca lo subas a un repositorio ni pegues la clave en un chat):
   ```
   LLM_API_KEY=tu_clave
   LLM_BASE_URL=https://openrouter.ai/api/v1
   LLM_MODEL=nombre-del-modelo
   ```
   Otros proveedores:
   - Groq: `https://api.groq.com/openai/v1`
   - Gemini: `https://generativelanguage.googleapis.com/v1beta/openai/`
5. Si cambió el esquema de la base de datos (cada vez que se actualiza `db.py`), borra `agenda.db` y `prueba.db`. Se vuelven a crear solos.

## 3. Cómo se ejecuta

| Qué | Comando | Usa el LLM |
|---|---|---|
| Pruebas de todas las reglas | `python prueba_herramientas.py` | No |
| Simulador de chat | `uvicorn app:app --reload` y abrir http://127.0.0.1:8000 | Sí |
| Los 6 casos de prueba con el LLM | `python escenarios.py` | Sí |
| Seguimientos y recordatorios simulados | `python recordatorios.py --simular-horas 25` (y luego `73`) | No |
| Probar el modelo y la clave | `python probar_llm.py` | Sí |
| Listar modelos gratuitos con herramientas | `python listar_gratis.py` | No |

Orden recomendado: primero las pruebas sin LLM, luego el simulador.

En la página del simulador: el campo de arriba es el número de contacto (cada número es una familia distinta), "Reiniciar chat" borra la conversación y el seguimiento de ese contacto. El contacto `787-555-0101` es la familia de ejemplo (Sra. Rivera); para probar un cliente nuevo usa otro número.

Panel de revisión: http://127.0.0.1:8000/admin muestra familias, alumnos, sesiones, escalamientos, eventos, seguimiento de contactos y facturas.

## 4. Archivos

| Archivo | Qué contiene |
|---|---|
| `db.py` | Esquema SQLite y datos de ejemplo (2 tutores, 1 familia). |
| `herramientas.py` | Toda la lógica de negocio: reglas, validaciones y las 15 herramientas que puede llamar el modelo. |
| `agente.py` | Prompt del sistema, historial por conversación, bucle de tool calling, reintentos, seguimiento de cada contacto y filtros (cierres y emojis). |
| `recordatorios.py` | Proceso programado: recordatorios 24 h antes, seguimiento de leads y alerta de reprogramaciones sin confirmar. |
| `app.py` | Servidor FastAPI: `/mensajes`, `/reiniciar`, `/bandeja`, `/admin` y la página de chat. |
| `prueba_herramientas.py` | 21 grupos de pruebas de las reglas, sin LLM. |
| `escenarios.py` | Conversaciones tipo de los chats reales para probar el LLM. |
| `probar_llm.py`, `listar_gratis.py` | Utilidades para verificar la clave y elegir modelo. |
| `.env` | Clave y modelo. Privado. |

## 5. Lógica de diseño

1. **Las reglas viven en el código, no en el prompt.** El modelo solo conversa y decide qué herramienta llamar. Si no puede hacer algo, la herramienta devuelve un error y el modelo lo explica. Así el bot no inventa horarios, precios ni enlaces.
2. **Todo en UTC.** Las sesiones se guardan en UTC y se muestran en la zona de cada familia. La disponibilidad de los tutores está en hora de Puerto Rico, que no cambia por horario de verano.
3. **El contacto lo pone el servidor.** El modelo nunca elige de quién es la sesión; así una familia no puede ver ni tocar datos de otra.
4. **Una ficha por familia y por alumno.** Guarda rol (madre, padre, alumno), trato (Sra., Sr.), país, zona horaria, modalidad, tutor asignado, sesiones, pagos pendientes, casos abiertos y notas internas.
5. **Confirmación explícita.** Agendar o mover una sesión exige que el cliente haya aceptado ese horario con palabras. Un emoji, un "ok" o un "gracias" nunca cuentan.
6. **Escalamiento a personas.** Cobros, devoluciones, necesidades especiales, quejas, cambio de tutor, modalidad presencial, zonas no atendidas y cualquier pedido fuera de las reglas se registran con motivo, cola y prioridad.
7. **Filtros antes del LLM.** Los mensajes "gracias" y "ok" se responden sin llamar al modelo (ahorra peticiones). Un mensaje con solo emojis se marca para que el modelo pida aclarar. El primer mensaje de una conversación recibe bienvenida y se pregunta el nombre antes de usar Sr. o Sra.

## 6. Reglas del negocio implementadas

- **Tarifa:** 55 USD por hora. Sesión de 60 minutos, también la diagnóstica. La primera sesión de un alumno que es primera vez es diagnóstica.
- **Tutor:** se asigna por materia, idioma (español o inglés) y nivel (primaria 1 a 5, intermedia 6 a 8, superior 9 a 12, universitario). Si piden un tutor concreto y no cumple, se explica y se ofrecen otros.
- **Disponibilidad:** bloques semanales por tutor y por día, recortados por la ventana general del negocio (lunes a viernes desde las 3:30 p. m. y sábados desde las 8:00 a. m., hora de Puerto Rico; domingo no se atiende).
- **Zonas horarias:** se reconocen "hora PR", FL, NY, TX, CA, Eastern, Central, Mountain, Pacific, Arizona, Alaska, Hawaii y Argentina. Cualquier otro país se escala. Sin zona guardada no se ofrecen horarios. Por prefijo telefónico solo se sugiere Puerto Rico (787, 939) y Argentina (+54), siempre con confirmación.
- **Plazos:** agendar, cambiar o cancelar con al menos 24 horas de aviso.
- **Reagendar:** máximo 3 veces por sesión. Al pedir el cambio la sesión queda "pendiente de reprogramar"; si pasan 24 horas sin nueva fecha confirmada se avisa a una persona (una sola vez).
- **Cancelar:** con menos de 24 horas no hay devolución; el bot lo informa y pide confirmación. La sesión queda como `cancelada_tarde`.
- **Recurrentes:** hasta 8 semanas por solicitud. Si una semana está ocupada se omite y se avisa cuál. Se avisa si el cambio de horario de verano mueve la hora local de la familia.
- **Datos para agendar:** nombre, grado, tema, correo de la familia y del estudiante, materia, idioma y nivel. El material de trabajo se registra o queda "pendiente".
- **Paquetes:** `PAQUETES` está vacío; mientras lo esté, el bot dice que no hay paquetes y no inventa descuentos.
- **Facturas:** una por sesión, de 55 USD; si se pide de nuevo se reenvía la misma. Si el sistema falla se escala y se promete un plazo de 24 horas.
- **Enlace:** solo se reenvía el día de la sesión y mientras no haya terminado; se envía únicamente en la conversación de la familia dueña. Máximo 2 intentos automáticos; al tercero se escala con prioridad inmediata y se avisa al tutor. Si quien entra no es el alumno, no se da el enlace y se escala.
- **Seguimiento de leads:** si un interesado no responde, un solo seguimiento a las 24 horas y, a las 72, la conversación queda como "lead frío" sin más mensajes. Si vuelve a escribir, se reabre. No aplica a quien ya tiene sesiones o un caso abierto.
- **Cola de ventas:** si un interesado pide hablar con alguien, el caso va a la cola de ventas; el resto, a coordinación.

## 7. Herramientas del modelo

`registrar_interesado`, `fijar_zona_horaria`, `consultar_ficha`, `listar_tutores`, `buscar_horarios`, `agendar_sesion`, `solicitar_reprogramacion`, `reagendar_sesion`, `cancelar_sesion`, `consultar_sesion`, `consultar_historial`, `reenviar_enlace`, `generar_factura`, `consultar_precios`, `escalar_a_humano`.

## 8. Qué se ajusta en `herramientas.py`

| Constante o función | Para qué |
|---|---|
| `PRECIO_HORA_USD` | Tarifa por hora. |
| `MAX_REAGENDADOS`, `AVISO_MINIMO` | 3 reagendados y 24 horas. |
| `MAX_SESIONES_DIA` | Máximo por tutor al día. `None` = sin límite (pendiente de confirmar con el equipo). |
| `VENTANA_NEGOCIO` | Horario general. `None` la desactiva y se usan solo los bloques de cada tutor. |
| `MAX_SEMANAS_RECURRENTES` | Tope de semanas en tutorías recurrentes. |
| `PAQUETES` | Paquetes con vigencia (formato documentado en el archivo). |
| `PLAZO_FACTURA_HORAS`, `MAX_ENVIOS_ENLACE`, `HORAS_REPROGRAMACION` | Plazos de los casos de factura, enlace y reprogramación. |
| `ALIAS_ZONAS` | Cómo escriben la zona los clientes. |
| `ocupado_en_calendario_externo` | Punto de conexión con Google Calendar de cada tutor (hoy siempre "libre"). |
| `sistema_facturacion_generar` | Punto de conexión con el sistema de facturación real (hoy ficticio). |

Los tutores y sus bloques se cambian en `db.py` (se aplican con una base nueva).

## 9. Casos de prueba cubiertos

| Caso | Dónde se prueba |
|---|---|
| 1. Referido que desaparece (seguimiento 24 h, lead frío 72 h, cola de ventas) | Prueba 16 |
| 2. Reprogramación con emoji sin fecha | Prueba 17 |
| 3. Factura después de cada clase | Prueba 18 |
| 4. Enlace que no deja entrar | Prueba 19 |
| 5. Dos clientes en zonas distintas con el mismo tutor | Prueba 20 |
| 6. Cambio de tutor o queja por el avance | Prueba 21 |

Las pruebas 1 a 15 cubren zonas, ficha, horarios reales, asignación de tutor, agendado, recurrentes, reagendado, cancelación, precios, máximo diario, recordatorios, escalamiento y cierres.

## 10. Problemas frecuentes

- **`No module named 'tzdata'` o `ZoneInfoNotFoundError`:** el entorno virtual no está activo o no instalaste los requisitos. Activa `.venv` y corre `python -m pip install -r requirements.txt`.
- **Error de columnas o "no such table":** la base quedó con el esquema viejo. Borra `agenda.db` y `prueba.db`.
- **`Error code: 429`:** límite del proveedor, no del código. Gemini gratis permite unas 20 peticiones diarias por modelo; OpenRouter gratis, 50 al día (1000 con 10 USD de crédito). Cambia de modelo, espera el reinicio diario o usa otro proveedor. Las pruebas sin LLM siguen funcionando.
- **`503` o `timeout`:** modelo saturado. El agente reintenta 3 veces; si persiste, cambia de modelo.
- **El modelo no llama herramientas o responde raro:** los modelos gratuitos muy pequeños fallan más con 15 herramientas. Prueba otro de `listar_gratis.py`.
- **El cambio de `.env` no se aplica:** detén uvicorn con Ctrl+C y vuelve a iniciarlo.
- **La página muestra el chat viejo:** pulsa "Reiniciar chat".

## 11. Limitaciones y pendientes

- No hay conexión real con Google Calendar, WhatsApp ni facturación; los enlaces, facturas y avisos a tutores son ficticios.
- Pendientes del equipo: máximo de sesiones por tutor al día, frecuencia de actualización del calendario, paquetes con su vigencia, plazo real para facturas y contactos reales de los tutores.
- Supuestos a confirmar: ventana de atención desde las 3:30 p. m. para todos los tutores, la primera sesión como primer contacto (no hay llamada aparte), límite de 3 reagendados por sesión y diagnóstico solo para quien es primera vez.
- Para producción: pasar de SQLite a Postgres, sustituir el simulador por el canal real, guardar la clave en variables seguras y registrar quién ve los datos de menores.