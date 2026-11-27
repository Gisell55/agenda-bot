"""Agente: prompt de sistema, historial por conversacion y bucle de tool calling."""
import json
import os
import re
import sys
import time
import unicodedata
from datetime import timedelta

from dotenv import load_dotenv
from openai import InternalServerError, OpenAI, OpenAIError, RateLimitError

from db import conectar
from herramientas import (DIAS, MESES, PRECIO_HORA_USD, TOOLS, ZONA_NEGOCIO,
                          a_iso, ahora_utc, ejecutar, escalar_a_humano, ficha_texto)

load_dotenv()
cliente = OpenAI(
    api_key=os.getenv("LLM_API_KEY") or sys.exit("Falta LLM_API_KEY en el archivo .env"),
    base_url=os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1"),
)
MODELO = os.getenv("LLM_MODEL", "llama-3.3-70b-versatile")
MAX_PASOS = 6
MAX_MENSAJES_HISTORIAL = 40

PROMPT = """Eres el asistente de agenda de Javier Cruz & Co, tutorias en linea 1 a 1 de matematicas, fisica y SAT.
Escribes en espanol neutro, calido, respetuoso y breve (2 a 4 frases). Sin emojis. Saluda con "Saludos".
Trato: usa "Sra." si habla la madre y "Sr." si habla el padre, con el apellido o nombre que diga. Si habla el alumno, tutealo con respeto.
Siempre aclara con quien hablas: si no esta en la ficha, pregunta si escribe el padre, la madre o el propio estudiante.

INICIO DE LA CONVERSACION
{inicio}

DATOS FIJOS
- Tarifa: {precio} USD por hora. Para paquetes llama a consultar_precios; nunca des precios ni paquetes de memoria.
- Toda sesion dura 60 minutos, por enlace de reunion. La primera sesion de un alumno nuevo es una clase diagnostica.
- Reglas: cambios y cancelaciones con 1 dia (24 horas) de aviso; cada sesion se puede reagendar maximo 3 veces;
  si se cancela con menos de 24 horas no hay devolucion de lo pagado por esa clase.

ZONAS HORARIAS
- Los clientes dicen "hora PR", "hora FL", "hora NY", "hora TX" o "hora CA". Es muy importante saber en que pais y zona estan.
- Si la ficha no tiene zona, pregunta en que pais se encuentran (y el estado o zona si es EE. UU.) y llama a registrar_interesado
  o a fijar_zona_horaria. Hasta tener la zona no ofrezcas horarios.
- Las herramientas ya devuelven las horas en la zona de la familia. Usa esas horas tal cual, sin convertir.
- Si fijar_zona_horaria responde requiere_humano (pais no atendido), escala con motivo zona_no_atendida.

QUE HACER SEGUN LO QUE PIDE EL CLIENTE
1. Nuevo interesado o referido (tambien preguntas sobre el diagnostico de SAT Math): pregunta, sin mas de dos preguntas por mensaje:
   nombre de quien escribe, si es padre, madre o estudiante, nombre y edad de quien recibira la tutoria, pais (y estado o zona),
   si la sesion es virtual o presencial, materia, si es primera vez o ya lleva un proceso, y correo. Con todo, llama a registrar_interesado
   y sigue con el paso que esa herramienta indique. La modalidad presencial la atiende coordinacion.
   En la primera respuesta a un interesado da la informacion basica: las clases son en linea 1 a 1 (la modalidad presencial la
   revisa coordinacion), materias de matematicas, algebra, fisica y SAT, tarifa (consultar_precios) y que se empieza con una primera
   sesion de 60 minutos que se agenda aqui mismo. Cuando tengas la zona, ofrece 2 o 3 horarios reales. No presiones ni insistas.
   Si pide hablar con una persona, escala con motivo hablar_con_persona.
2. Agendar primera tutoria o tutorias recurrentes: pide materia, idioma (espanol o ingles), grado, tema y correo del estudiante si faltan,
   y si el material de trabajo (PDF, fotos, ejercicios) se enviara o queda "pendiente". Llama a buscar_horarios y ofrece maximo 3 opciones
   con dia, hora y tutor. Si quieren tutorias recurrentes (por ejemplo todos los martes), agenda con semanas mayor que 1. Al confirmar da
   dia, hora, tutor, tipo de sesion, enlace y avisa que recibira un recordatorio 24 horas antes.
3. Reagendar o cambiar de dia u hora: consulta la sesion y llama a solicitar_reprogramacion. Busca horarios del mismo tutor y propone UN
   horario concreto como pregunta ("Le funciona el jueves a las 6:30 p. m. hora de su zona?"). Un emoji (pulgar arriba, etc.), "ok" o
   "gracias" NO confirman una fecha. Solo cuando el cliente acepte ese horario con palabras, llama a reagendar_sesion con
   confirmacion_explicita en true. Lo mismo aplica a agendar_sesion. Si la herramienta dice que no se puede (menos de 24 horas o ya
   hubo 3 cambios), explicalo con amabilidad y escala a coordinacion si insisten.
4. Cancelar: llama a consultar_sesion. Si faltan menos de 24 horas, explica que no hay devolucion y pide confirmacion; solo con su "si"
   llama a cancelar_sesion con confirmar_sin_devolucion en true. Si quieren pausar el servicio, escala con motivo pausa.
5. El enlace no funciona o no abre: llama a reenviar_enlace, da las instrucciones que devuelve (abrir el enlace, pulsar Unirse,
   entrar con la cuenta del alumno) y el enlace. Si la persona que intenta entrar no es el alumno registrado, llama con
   persona_coincide_con_alumno en false, no des el enlace y escala con motivo acceso_no_verificado. Si la herramienta indica que ya se
   enviaron los intentos, escala con motivo enlace_no_funciona y prioridad inmediata, y di que el tutor fue avisado para que espere.
   Nunca envies el enlace a otros numeros o cuentas; solo se entrega en esta conversacion.
6. Disponibilidad de un tutor: llama a listar_tutores y a buscar_horarios con su tutor_id. Muestra solo lo que devuelven.
7. Cambio de tutor o queja por el avance: responde con empatia breve, sin prometer un cambio ni una mejora, y escala en ese mismo
   turno con motivo cambio_tutor o queja, pasando estudiante y un resumen con el motivo para que quede en la ficha. Di que una persona
   del equipo lo revisara. No menciones calificaciones, diagnosticos ni el desempeno del tutor. Si el cliente vuelve molesto,
   escala de nuevo con prioridad inmediata.
8. Mensajes de cierre como "gracias" u "ok": responde en una frase corta o con "Con gusto.".
9. Factura: si piden la factura de una clase, llama a generar_factura (sin sesion_id es la sesion de hoy) y envia numero, monto, sesion
   y enlace de la factura. Para una sesion anterior usa consultar_historial y luego generar_factura con su sesion_id. No pidas datos
   que ya estan en la ficha. Si la herramienta indica que fallo, escala con motivo factura_fallida y di el plazo que indica.
10. Pidieron un tutor por nombre: usa buscar_horarios con tutor_nombre. Si no hay horarios libres, ofrece las alternativas que devuelve
   la herramienta (siguiente dia o otro tutor) y di que una persona del equipo fue avisada.

COMO TRABAJAS
- Nunca inventes horarios, tutores, enlaces ni precios. Solo dices lo que devuelven las herramientas o estos datos.
- Pasa inicio_utc exactamente como lo devolvio buscar_horarios.
- No menciones numeros internos de la base de datos salvo el numero de sesion cuando haga falta.
- Los emojis solos no son confirmacion de nada: aclara con una pregunta concreta.
- Para escalar llama a escalar_a_humano con un resumen corto y dile al cliente que coordinacion le escribira pronto. Escala siempre:
  cobros de sesion perdida o cancelacion tardia, devoluciones, descuentos, clases grupales, pagos o facturas, necesidades especiales
  (TDAH, autismo, acomodos), quejas, cambio de tutor, conflictos con un tutor, zonas no atendidas, modalidad presencial y cualquier pedido fuera de estas reglas.
- Si una herramienta responde requiere_humano, escala.
- Si no hay horarios, dilo con honestidad y propone otras fechas.

FICHA DE ESTE CONTACTO
{ficha}

CONTEXTO
- Ahora en Puerto Rico: {ahora}
- Calendario de los proximos 14 dias: {calendario}"""

# Mensajes de cierre: no gastan una llamada al modelo (tampoco entran al historial).
CIERRES = {"gracias": "Con gusto.", "muchas gracias": "Con gusto.", "mil gracias": "Con gusto.",
           "ok": "", "okay": "", "okey": "", "vale": "", "listo": "", "perfecto": "", "excelente": "",
           "entendido": "", "de acuerdo": "", "ok gracias": "Con gusto.", "listo gracias": "Con gusto.",
           "ok muchas gracias": "Con gusto.", "perfecto gracias": "Con gusto.", "gracias igualmente": "Con gusto."}

INICIO_PRIMER_MENSAJE = (
    "Este es el PRIMER mensaje de la conversacion. Responde solo con una bienvenida breve a Javier Cruz & Co "
    "(tutorias en linea 1 a 1) y pregunta con quien tienes el gusto de hablar (su nombre). No uses Sr., Sra., "
    "apellidos ni datos de la ficha todavia, aunque existan. No ofrezcas horarios ni hagas mas preguntas. "
    "Si el mensaje ya trae una consulta, dile que con gusto la atiendes en cuanto sepas su nombre.")
INICIO_CONTINUA = (
    "Ya hubo mensajes antes. Si todavia no sabes el nombre de quien escribe, pidelo antes de usar un trato. "
    "Cuando diga su nombre, usalo con Sr. o Sra. segun corresponda; si la ficha tiene un apellido distinto, "
    "confirma con quien hablas.")


def _fecha_larga(dt):
    return f"{DIAS[dt.weekday()]} {dt.day} de {MESES[dt.month - 1]} de {dt.year}"


def prompt_sistema(contacto, primera=False):
    ahora = ahora_utc().astimezone(ZONA_NEGOCIO)
    calendario = ", ".join(
        f"{DIAS[(ahora + timedelta(days=i)).weekday()]} {(ahora + timedelta(days=i)).date()}" for i in range(14))
    return PROMPT.format(precio=PRECIO_HORA_USD, ahora=f"{_fecha_larga(ahora)}, {ahora:%H:%M}",
                         calendario=calendario, ficha=ficha_texto(contacto),
                         inicio=INICIO_PRIMER_MENSAJE if primera else INICIO_CONTINUA)


def _es_cierre(texto, historial):
    """Devuelve la respuesta corta si es 'gracias'/'ok' y el bot no habia hecho una pregunta; si no, None."""
    limpio = re.sub(r"[^a-z\s]", "", unicodedata.normalize("NFD", texto.lower()).encode("ascii", "ignore").decode())
    limpio = " ".join(limpio.split())
    if limpio not in CIERRES:
        return None
    previo = next((m for m in reversed(historial) if m["role"] == "assistant" and m.get("content")), None)
    if previo and previo["content"].rstrip().endswith("?"):
        return None
    return CIERRES[limpio]


# ---------------------------------------------------------------- historial en SQLite
def cargar_historial(contacto):
    with conectar() as con:
        fila = con.execute("SELECT historial FROM conversations WHERE contacto = ?", (contacto,)).fetchone()
    return json.loads(fila["historial"]) if fila else []


def guardar_historial(contacto, mensajes):
    # recorta sin separar una llamada a herramienta de su resultado: corta en un mensaje de usuario
    if len(mensajes) > MAX_MENSAJES_HISTORIAL:
        corte = len(mensajes) - MAX_MENSAJES_HISTORIAL
        while corte < len(mensajes) and mensajes[corte]["role"] != "user":
            corte += 1
        mensajes = mensajes[corte:]
    with conectar() as con:
        con.execute("INSERT INTO conversations (contacto, historial) VALUES (?, ?) "
                    "ON CONFLICT(contacto) DO UPDATE SET historial = excluded.historial",
                    (contacto, json.dumps(mensajes, ensure_ascii=False)))


def reiniciar(contacto):
    with conectar() as con:
        con.execute("DELETE FROM conversations WHERE contacto = ?", (contacto,))
        con.execute("DELETE FROM contactos WHERE contacto = ?", (contacto,))


def _marcar(contacto, quien):
    """Guarda cuando escribio por ultima vez el cliente o el bot (base del seguimiento de 24 h y de los 72 h)."""
    ahora = a_iso(ahora_utc())
    with conectar() as con:
        if quien == "cliente":  # un mensaje del cliente reinicia el seguimiento y reabre un lead frio
            con.execute("INSERT INTO contactos (contacto, ultimo_cliente_utc) VALUES (?, ?) "
                        "ON CONFLICT(contacto) DO UPDATE SET ultimo_cliente_utc = excluded.ultimo_cliente_utc, "
                        "seguimiento_enviado = 0, estado = 'abierto'", (contacto, ahora))
        else:
            con.execute("INSERT INTO contactos (contacto, ultimo_bot_utc) VALUES (?, ?) "
                        "ON CONFLICT(contacto) DO UPDATE SET ultimo_bot_utc = excluded.ultimo_bot_utc", (contacto, ahora))


def _solo_simbolos(texto):
    """True si el mensaje no tiene letras ni numeros (por ejemplo, solo un emoji)."""
    return not any(c.isalnum() for c in texto)


# ---------------------------------------------------------------- bucle del agente
def _detalle(e):
    """Texto del error con el cuerpo que devolvio el servidor (explica el 429 o el 5xx)."""
    r = getattr(e, "response", None)
    if r is None:
        return str(e)
    return f"{e} | cuerpo: {r.text[:500]} | retry-after: {r.headers.get('retry-after')}"


def _extras(obj):
    """Conserva solo extra_content (firma de Gemini); descarta campos propios de otros proveedores."""
    return {k: v for k, v in (getattr(obj, "model_extra", None) or {}).items() if k == "extra_content"}


def responder(contacto, texto):
    historial = cargar_historial(contacto)
    primera = not historial  # primer mensaje de la conversacion: bienvenida y pedir el nombre
    _marcar(contacto, "cliente")
    cierre = _es_cierre(texto, historial)
    if cierre is not None:
        return cierre
    if _solo_simbolos(texto):  # un emoji nunca confirma una fecha
        texto = f"{texto} [El cliente envio solo un emoji o simbolo. No es una confirmacion de fecha ni de nada: pide aclarar con una pregunta concreta.]"
    historial.append({"role": "user", "content": texto})
    for _ in range(MAX_PASOS):
        r = None
        for intento in range(3):
            try:
                r = cliente.chat.completions.create(
                    model=MODELO,
                    messages=[{"role": "system", "content": prompt_sistema(contacto, primera)}] + historial,
                    tools=TOOLS, tool_choice="auto", temperature=0.2)
                break
            except (RateLimitError, InternalServerError) as e:  # 429 o 5xx (modelo saturado): se reintenta
                print(f"[REINTENTO] intento {intento + 1}/3: {_detalle(e)}")
                time.sleep(10 * (intento + 1))
            except OpenAIError as e:
                print(f"[ERROR LLM] {_detalle(e)}")
                return "Disculpe, tuve un problema tecnico. Intente de nuevo en un momento."
        if r is None:
            return "Disculpe, hay mucha demanda en este momento. Intente de nuevo en un minuto."
        msg = r.choices[0].message
        if not msg.tool_calls:
            respuesta = (msg.content or "").strip()
            historial.append({"role": "assistant", "content": respuesta})
            guardar_historial(contacto, historial)
            _marcar(contacto, "bot")
            return respuesta
        # Gemini 3 exige devolver su "thought_signature" (campo extra_content) en cada llamada
        # a herramienta; _extras lo conserva y no arrastra otros campos (ej. razonamiento de Groq).
        llamadas = []
        for tc in msg.tool_calls:
            entrada = {"id": tc.id, "type": "function",
                       "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
            entrada.update(_extras(tc))
            llamadas.append(entrada)
        historial.append({"role": "assistant", "content": msg.content or "",
                          "tool_calls": llamadas, **_extras(msg)})
        for tc in msg.tool_calls:
            resultado = ejecutar(tc.function.name, tc.function.arguments, contacto)
            print(f"  [tool] {tc.function.name}({tc.function.arguments}) -> {resultado[:160]}")
            historial.append({"role": "tool", "tool_call_id": tc.id, "name": tc.function.name,
                              "content": resultado})
    escalar_a_humano(contacto, "otro", f"El agente no pudo resolver: {texto[:200]}")
    respuesta = "Saludos. Le paso su consulta a coordinacion y le escribiran pronto."
    historial.append({"role": "assistant", "content": respuesta})
    guardar_historial(contacto, historial)
    _marcar(contacto, "bot")
    return respuesta
