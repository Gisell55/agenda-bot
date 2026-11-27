"""Herramientas que el agente puede llamar. Toda la logica de agenda vive aqui."""
import json
import re
import unicodedata
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from db import conectar

# ---------------------------------------------------------------- reglas del negocio
ZONA_NEGOCIO = ZoneInfo("America/Puerto_Rico")
PRECIO_HORA_USD = 55
DURACION = timedelta(minutes=60)  # sesion normal y diagnostica: 60 minutos
AVISO_MINIMO = timedelta(hours=24)  # plazo minimo para agendar, cambiar o cancelar
MAX_DIAS_BUSQUEDA = 14
MAX_REAGENDADOS = 3  # veces que se puede reagendar una sesion
MAX_SEMANAS_RECURRENTES = 8  # SUPUESTO: tope de semanas al agendar tutorias recurrentes
# Maximo de sesiones por tutor al dia. PENDIENTE de confirmar con el equipo:
# mientras sea None no se aplica ningun limite. Ejemplo: MAX_SESIONES_DIA = 5
MAX_SESIONES_DIA = None
# Ventana general del negocio (hora de Puerto Rico): lunes a viernes desde las 3:30 p. m.
# y sabados desde las 8:00 a. m. Recorta la disponibilidad de cada tutor. None la desactiva.
VENTANA_NEGOCIO = {"semana": time(15, 30), "sabado": time(8, 0)}
# Paquetes con vigencia. Vacio = no hay paquetes. Formato de cada paquete:
# {"nombre": "...", "horas": 4, "precio_usd": 0, "vigente_desde": "AAAA-MM-DD", "vigente_hasta": "AAAA-MM-DD"}
PAQUETES = []

PR = "America/Puerto_Rico"
NY = "America/New_York"
CHI = "America/Chicago"
DEN = "America/Denver"
PHX = "America/Phoenix"
LA = "America/Los_Angeles"
ANC = "America/Anchorage"
HNL = "Pacific/Honolulu"
BA = "America/Argentina/Buenos_Aires"
ZONAS_PERMITIDAS = [PR, NY, CHI, DEN, PHX, LA, ANC, HNL, BA]
# Como escriben los clientes ("hora PR", "hora FL", "hora NY", "hora TX", "hora CA") -> zona
ALIAS_ZONAS = {
    "pr": PR, "puerto rico": PR,
    "fl": NY, "florida": NY, "ny": NY, "nueva york": NY, "new york": NY, "eastern": NY,
    "tx": CHI, "texas": CHI, "central": CHI,
    "ca": LA, "california": LA, "pacific": LA, "pacifico": LA,
    "mountain": DEN, "az": PHX, "arizona": PHX, "alaska": ANC, "hawaii": HNL, "hawai": HNL,
}
PAISES_EEUU = {"estados unidos", "eeuu", "ee uu", "usa", "us", "u s a", "u s", "united states"}
ROLES = ["madre", "padre", "alumno", "otro"]
TRATAMIENTO = {"madre": "Sra.", "padre": "Sr."}
MODALIDADES = ["virtual", "presencial"]
PROCESOS = ["primera_vez", "en_proceso"]
IDIOMAS = ["espanol", "ingles"]
NIVELES = ["primaria", "intermedia", "superior", "universitario"]
MOTIVOS = ["exoneracion_cargo", "devolucion", "necesidades_especiales", "queja", "conflicto_tutor",
           "cambio_tutor", "pausa", "enlace_no_funciona", "zona_no_atendida", "modalidad_presencial",
           "fuera_de_reglas", "hablar_con_persona", "reprogramacion_sin_confirmar", "factura_fallida",
           "acceso_no_verificado", "sin_cupo", "otro"]
PLAZO_FACTURA_HORAS = 24  # SUPUESTO: plazo que se le da al cliente si el sistema de facturacion falla
MAX_ENVIOS_ENLACE = 2  # intentos automaticos con el enlace antes de pasar a una persona
HORAS_REPROGRAMACION = 24  # horas sin confirmar una nueva fecha antes de avisar a una persona
COLAS = ["coordinacion", "ventas"]
DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------- utilidades
def ahora_utc():
    return datetime.now(timezone.utc)


def a_iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def de_iso(texto):
    dt = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("La hora debe venir en UTC, como la devuelve buscar_horarios")
    return dt.astimezone(timezone.utc)


def _hora_12(t):
    return f"{t.strftime('%I:%M').lstrip('0')} {'a. m.' if t.hour < 12 else 'p. m.'}"


def formato_local(dt_utc, zona):
    local = dt_utc.astimezone(ZoneInfo(zona))
    return f"{DIAS[local.weekday()]} {local.day} de {MESES[local.month - 1]}, {_hora_12(local)} ({zona})"


def _n(texto):
    """Minusculas y sin tildes, para comparar materias, idiomas, niveles y nombres."""
    sin = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return sin.lower().strip()


def _norm_lugar(texto):
    t = _n(texto).replace(".", "").replace(",", " ").replace("-", " ")
    t = " ".join(t.split())
    for prefijo in ("hora de ", "hora ", "zona "):
        if t.startswith(prefijo):
            t = t[len(prefijo):]
    return t


def resolver_zona(pais, lugar=""):
    """Devuelve (zona_iana, estado). estado: ok, falta_lugar o no_atendida."""
    p, l = _norm_lugar(pais), _norm_lugar(lugar)
    if p == "argentina":
        return BA, "ok"
    for clave in (l, p):
        if clave in ALIAS_ZONAS:
            return ALIAS_ZONAS[clave], "ok"
    if p in PAISES_EEUU:
        return None, "falta_lugar"
    return None, "no_atendida"


def zona_por_telefono(contacto):
    """Zona probable segun el prefijo del telefono (solo prefijos seguros). Siempre se confirma con el cliente."""
    d = re.sub(r"\D", "", contacto or "")
    if d.startswith("1") and len(d) == 11:
        d = d[1:]
    if d[:3] in ("787", "939"):
        return PR
    if d.startswith("54") and len(d) > 10:
        return BA
    return None


def sistema_facturacion_generar(sesion, monto_usd, numero):
    """Punto de conexion con el sistema de facturacion. En el simulador devuelve una factura ficticia.
    Para produccion, aqui se llamaria al sistema real; si falla debe lanzar una excepcion."""
    return {"enlace": f"https://facturas.example.com/{numero}"}


def _tutor_cumple(tutor, materia=None, idioma=None, nivel=None):
    """El tutor debe cumplir materia, idioma y nivel (los que se pidan)."""
    for pedido, campo in ((materia, tutor["materias"]), (idioma, tutor["idiomas"]),
                          (nivel, tutor["niveles"])):
        if pedido and _n(pedido) not in _n(campo):
            return False
    return True


def ocupado_en_calendario_externo(tutor_id, inicio_utc, fin_utc):
    """Punto de conexion con el Google Calendar de cada tutor.

    En el simulador no hay calendario externo, asi que siempre devuelve False (libre).
    Para produccion, aqui se consultaria el calendario del tutor y se devolveria True
    si ya tiene un evento que se cruza con el horario pedido.
    """
    return False


def _evento(con, contacto, tipo, detalle="", session_id=None):
    con.execute("INSERT INTO events (contacto, tipo, session_id, detalle, creado_utc) VALUES (?, ?, ?, ?, ?)",
                (contacto, tipo, session_id, detalle, a_iso(ahora_utc())))


def _familia(con, contacto):
    return con.execute("SELECT * FROM families WHERE contacto = ?", (contacto,)).fetchone()


def _alumno_por_nombre(con, family_id, nombre):
    for st in con.execute("SELECT * FROM students WHERE family_id = ?", (family_id,)):
        if _n(st["nombre"]) == _n(nombre):
            return st
    return None


def _falta_ficha(fam):
    if fam is None or not (fam["acudiente"] and fam["correo"]):
        return {"ok": False, "error": "Falta registrar a la familia. Pide nombre, rol (madre, padre o alumno), "
                                      "pais y lugar, correo y los datos del alumno, y llama a registrar_interesado."}
    if not fam["zona_horaria"]:
        return {"ok": False, "error": "Falta la zona horaria de la familia. Pregunta el pais y el estado o la zona "
                                      "y llama a fijar_zona_horaria."}
    return None


def _tutor_libre(con, tutor_id, inicio, fin, excluir_id=None):
    filas = con.execute(
        "SELECT id, inicio_utc, fin_utc FROM sessions WHERE tutor_id = ? AND estado = 'agendada'",
        (tutor_id,)).fetchall()
    for f in filas:
        if f["id"] == excluir_id:
            continue
        if de_iso(f["inicio_utc"]) < fin and inicio < de_iso(f["fin_utc"]):
            return False
    return True


def _sesiones_del_dia(con, tutor_id, inicio_utc, excluir_id=None):
    dia = inicio_utc.astimezone(ZONA_NEGOCIO).date()
    filas = con.execute("SELECT id, inicio_utc FROM sessions WHERE tutor_id = ? AND estado = 'agendada'",
                        (tutor_id,)).fetchall()
    return sum(1 for f in filas if f["id"] != excluir_id
               and de_iso(f["inicio_utc"]).astimezone(ZONA_NEGOCIO).date() == dia)


def _bloque_efectivo(dia, b):
    """Bloque del tutor en un dia concreto, recortado por la ventana del negocio (hora PR)."""
    ini = datetime.combine(dia, time.fromisoformat(b["hora_inicio"]), ZONA_NEGOCIO)
    fin = datetime.combine(dia, time.fromisoformat(b["hora_fin"]), ZONA_NEGOCIO)
    if VENTANA_NEGOCIO is not None:
        if dia.weekday() == 6:
            return None
        piso = VENTANA_NEGOCIO["semana"] if dia.weekday() < 5 else VENTANA_NEGOCIO["sabado"]
        ini = max(ini, datetime.combine(dia, piso, ZONA_NEGOCIO))
    return (ini, fin) if ini + DURACION <= fin else None


def _en_disponibilidad(con, tutor_id, inicio_utc):
    """True si el inicio cae en un bloque de disponibilidad del tutor y respeta las reglas."""
    local = inicio_utc.astimezone(ZONA_NEGOCIO)
    for b in con.execute("SELECT * FROM availability WHERE tutor_id = ? AND dia_semana = ?",
                         (tutor_id, local.weekday())):
        efectivo = _bloque_efectivo(local.date(), b)
        if efectivo is None:
            continue
        ini, fin = efectivo
        paso = (local - ini) / DURACION
        if ini <= local and local + DURACION <= fin and paso == int(paso):
            return True
    return False


def _validar_hora(con, tutor_id, inicio, excluir_id=None):
    if inicio - ahora_utc() < AVISO_MINIMO:
        return "Las sesiones se agendan con al menos 24 horas de antelacion."
    if not _en_disponibilidad(con, tutor_id, inicio):
        return "Esa hora no esta en la disponibilidad del tutor. Usa buscar_horarios."
    if not _tutor_libre(con, tutor_id, inicio, inicio + DURACION, excluir_id):
        return "Ese horario ya fue tomado. Usa buscar_horarios para ver otros."
    if ocupado_en_calendario_externo(tutor_id, inicio, inicio + DURACION):
        return "Ese horario no esta libre en el calendario del tutor."
    if MAX_SESIONES_DIA is not None and _sesiones_del_dia(con, tutor_id, inicio, excluir_id) >= MAX_SESIONES_DIA:
        return "El tutor ya alcanzo su maximo de sesiones ese dia. Usa buscar_horarios para ver otros dias."
    return None


_SQL_SESION = """SELECT s.*, t.nombre AS tutor, st.nombre AS estudiante, f.zona_horaria
                 FROM sessions s JOIN tutors t ON t.id = s.tutor_id
                 JOIN students st ON st.id = s.student_id
                 JOIN families f ON f.id = st.family_id """


def _sesion_de(con, contacto, sesion_id):
    return con.execute(_SQL_SESION + "WHERE s.id = ? AND f.contacto = ?", (sesion_id, contacto)).fetchone()


def _resumen_sesion(s):
    inicio = de_iso(s["inicio_utc"])
    zona = s["zona_horaria"] or PR
    return {
        "sesion_id": s["id"], "estudiante": s["estudiante"], "tutor": s["tutor"],
        "tipo": s["tipo"], "estado": s["estado"], "inicio_utc": s["inicio_utc"],
        "hora_cliente": formato_local(inicio, zona),
        "hora_pr": formato_local(inicio, PR),
        "tema": s["tema"], "material": s["material"], "enlace": s["enlace"],
        "reprogramacion_pendiente": bool(s["pendiente_reprogramar"]),
    }


def _aviso_cambio_hora(zona, inicios):
    """Avisa si el horario de verano cambia la hora local de la familia dentro de una serie."""
    z = ZoneInfo(zona)
    base = inicios[0].astimezone(z).utcoffset()
    for i in inicios[1:]:
        loc = i.astimezone(z)
        if loc.utcoffset() != base:
            return (f"Desde el {loc.day} de {MESES[loc.month - 1]} la hora local de la familia cambia por el "
                    f"cambio de horario ({zona}); la sesion sigue a la misma hora de Puerto Rico.")
    return None


# ---------------------------------------------------------------- ficha del caso
def _ficha(con, contacto):
    fam = _familia(con, contacto)
    if fam is None:
        return {"familia": None, "alumnos": [], "sesiones_proximas": [], "casos_abiertos": 0}
    alumnos = []
    for st in con.execute("SELECT st.*, t.nombre AS tutor FROM students st LEFT JOIN tutors t ON t.id = st.tutor_id "
                          "WHERE st.family_id = ?", (fam["id"],)):
        alumnos.append({"nombre": st["nombre"], "edad": st["edad"], "grado": st["grado"],
                        "materia": st["materia"], "idioma": st["idioma"], "nivel": st["nivel"],
                        "proceso": st["proceso"], "tutor_asignado": st["tutor"],
                        "tutor_id": st["tutor_id"]})
    proximas = con.execute(_SQL_SESION + "WHERE f.contacto = ? AND s.estado = 'agendada' AND s.inicio_utc >= ? "
                           "ORDER BY s.inicio_utc", (contacto, a_iso(ahora_utc()))).fetchall()
    abiertos = con.execute("SELECT COUNT(*) FROM escalations WHERE contacto = ? AND estado = 'abierto'",
                           (contacto,)).fetchone()[0]
    return {"familia": {"acudiente": fam["acudiente"], "rol": fam["rol"], "tratamiento": fam["tratamiento"],
                        "pais": fam["pais"], "zona_horaria": fam["zona_horaria"] or None,
                        "modalidad": fam["modalidad"], "etapa": fam["etapa"],
                        "pagos_pendientes_usd": fam["pagos_pendientes_usd"]},
            "alumnos": alumnos, "sesiones_proximas": [_resumen_sesion(s) for s in proximas],
            "casos_abiertos": abiertos}


def ficha_texto(contacto):
    """Resumen de la ficha para el prompt del modelo (sin correos ni notas internas)."""
    with conectar() as con:
        f = _ficha(con, contacto)
    if f["familia"] is None:
        probable = zona_por_telefono(contacto)
        extra = f" Zona probable por el prefijo del telefono: {probable} (confirmala con el cliente)." if probable else ""
        return "Contacto nuevo, sin ficha todavia. No se sabe pais, zona horaria ni con quien se habla." + extra
    fam = f["familia"]
    lineas = [f"Se habla con: {fam['rol'] or 'sin confirmar'}"
              + (f", {fam['tratamiento']} {fam['acudiente']}" if fam["tratamiento"] else
                 (f", {fam['acudiente']}" if fam["acudiente"] else "")),
              f"Pais: {fam['pais'] or 'sin confirmar'}. Zona horaria: {fam['zona_horaria'] or 'sin confirmar'}. "
              f"Modalidad: {fam['modalidad']}. Etapa: {fam['etapa']}.",
              f"Pagos pendientes: {fam['pagos_pendientes_usd']} USD. Casos abiertos con coordinacion: {f['casos_abiertos']}."]
    for a in f["alumnos"]:
        lineas.append(f"Alumno: {a['nombre']}, edad {a['edad']}, grado {a['grado'] or '?'}, materia {a['materia'] or '?'}, "
                      f"idioma {a['idioma'] or '?'}, nivel {a['nivel'] or '?'}, proceso {a['proceso'] or '?'}, "
                      f"tutor asignado {a['tutor_asignado'] or 'ninguno'} (tutor_id {a['tutor_id']}).")
    for s in f["sesiones_proximas"]:
        marca = " (reprogramacion pendiente: falta fecha confirmada)" if s["reprogramacion_pendiente"] else ""
        lineas.append(f"Sesion {s['sesion_id']}: {s['estudiante']} con {s['tutor']}, {s['hora_cliente']}, {s['tipo']}.{marca}")
    if not f["sesiones_proximas"]:
        lineas.append("Sin sesiones proximas.")
    return "\n".join("- " + x for x in lineas)


def consultar_ficha(contacto):
    with conectar() as con:
        return {"ok": True, **_ficha(con, contacto)}
    


# ---------------------------------------------------------------- herramientas
def registrar_interesado(contacto, nombre_acudiente, rol, nombre_estudiante, edad, pais, modalidad,
                         materia, proceso, correo, lugar=""):
    campos = {"nombre_acudiente": nombre_acudiente, "rol": rol, "nombre_estudiante": nombre_estudiante,
              "edad": edad, "pais": pais, "modalidad": modalidad, "materia": materia, "proceso": proceso,
              "correo": correo}
    faltan = [k for k, v in campos.items() if not str(v if v is not None else "").strip()]
    if faltan:
        return {"ok": False, "error": f"Faltan datos: {', '.join(faltan)}. Pideselos a la familia."}
    if rol not in ROLES or modalidad not in MODALIDADES or proceso not in PROCESOS:
        return {"ok": False, "error": f"Valores validos: rol {ROLES}, modalidad {MODALIDADES}, proceso {PROCESOS}."}
    if not CORREO.match(str(correo).strip()):
        return {"ok": False, "error": "El correo no parece valido. Pide que lo confirmen."}
    try:
        edad = int(edad)
    except (TypeError, ValueError):
        return {"ok": False, "error": "La edad debe ser un numero."}
    if not 3 <= edad <= 99:
        return {"ok": False, "error": "La edad no parece valida. Pide que la confirmen."}
    zona, estado_zona = resolver_zona(pais, lugar)
    with conectar() as con:
        fam = _familia(con, contacto)
        valores = (str(nombre_acudiente).strip(), rol, TRATAMIENTO.get(rol, ""), str(pais).strip(),
                   str(correo).strip(), modalidad)
        if fam is None:
            con.execute("""INSERT INTO families (acudiente, rol, tratamiento, pais, correo, modalidad, contacto, creada_utc)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", valores + (contacto, a_iso(ahora_utc())))
            fam = _familia(con, contacto)
        else:
            con.execute("""UPDATE families SET acudiente = ?, rol = ?, tratamiento = ?, pais = ?, correo = ?,
                           modalidad = ? WHERE id = ?""", valores + (fam["id"],))
        if zona:
            con.execute("UPDATE families SET zona_horaria = ? WHERE id = ?", (zona, fam["id"]))
        st = _alumno_por_nombre(con, fam["id"], nombre_estudiante)
        if st is None:
            con.execute("INSERT INTO students (family_id, nombre, edad, materia, proceso) VALUES (?, ?, ?, ?, ?)",
                        (fam["id"], str(nombre_estudiante).strip(), edad, str(materia).strip(), proceso))
        else:
            con.execute("UPDATE students SET edad = ?, materia = ?, proceso = ? WHERE id = ?",
                        (edad, str(materia).strip(), proceso, st["id"]))
        _evento(con, contacto, "interesado_registrado", f"{nombre_estudiante}, {materia}, {pais}")
    res = {"ok": True, "tratamiento": TRATAMIENTO.get(rol, ""), "acudiente": str(nombre_acudiente).strip(),
           "zona_horaria": zona}
    pasos = []
    if estado_zona == "falta_lugar":
        pasos.append("Pregunta el estado o la zona (Eastern, Central, Mountain, Pacific) y llama a fijar_zona_horaria.")
    elif estado_zona == "no_atendida":
        res["requiere_humano"] = True
        pasos.append("Solo se atienden EE. UU., Puerto Rico y Argentina. Escala con motivo zona_no_atendida.")
    if modalidad == "presencial":
        res["requiere_humano"] = True
        pasos.append("Solo se ofrecen tutorias virtuales. Explicalo y escala con motivo modalidad_presencial.")
    res["siguiente_paso"] = " ".join(pasos) or "Ficha lista. Ofrece horarios con buscar_horarios."
    return res


def fijar_zona_horaria(contacto, pais, lugar=""):
    zona, estado = resolver_zona(pais, lugar)
    if estado == "falta_lugar":
        return {"ok": False, "error": "Falta el estado o la zona. Pregunta si es Eastern, Central, Mountain, "
                                      "Pacific, Arizona, Alaska o Hawaii, o el estado donde vive."}
    if estado == "no_atendida":
        return {"ok": False, "requiere_humano": True,
                "error": "Solo se atienden EE. UU., Puerto Rico y Argentina. Escala con motivo zona_no_atendida."}
    with conectar() as con:
        fam = _familia(con, contacto)
        if fam is None:
            con.execute("INSERT INTO families (contacto, pais, zona_horaria, creada_utc) VALUES (?, ?, ?, ?)",
                        (contacto, str(pais).strip(), zona, a_iso(ahora_utc())))
        else:
            con.execute("UPDATE families SET pais = ?, zona_horaria = ? WHERE id = ?",
                        (str(pais).strip(), zona, fam["id"]))
        _evento(con, contacto, "zona_fijada", zona)
    return {"ok": True, "zona_horaria": zona}


def listar_tutores(contacto, materia=None, idioma=None, nivel=None):
    resultado = []
    with conectar() as con:
        for t in con.execute("SELECT * FROM tutors ORDER BY id"):
            if not _tutor_cumple(t, materia, idioma, nivel):
                continue
            bloques = []
            for b in con.execute("SELECT * FROM availability WHERE tutor_id = ? ORDER BY dia_semana", (t["id"],)):
                ref = date(2026, 1, 5) + timedelta(days=b["dia_semana"])  # una fecha cualquiera de ese dia
                efectivo = _bloque_efectivo(ref, b)
                if efectivo:
                    bloques.append(f"{DIAS[b['dia_semana']]} de {_hora_12(efectivo[0])} a {_hora_12(efectivo[1])}")
            resultado.append({"tutor_id": t["id"], "tutor": t["nombre"], "materias": t["materias"],
                              "idiomas": t["idiomas"], "niveles": t["niveles"], "bloques_pr": bloques})
    return {"tutores": resultado,
            "nota": "Los bloques estan en hora de Puerto Rico. Para dar horarios en la zona de la familia usa "
                    "buscar_horarios con el tutor_id."}


def _horarios_libres(con, d0, d1, zona, tutores, materia, idioma, nivel, solo_tutor=None, excluir_tutor=None):
    resultados = []
    bloques = con.execute("SELECT * FROM availability ORDER BY tutor_id").fetchall()
    dia = d0
    while dia <= d1:
        for b in bloques:
            if b["dia_semana"] != dia.weekday():
                continue
            t = tutores[b["tutor_id"]]
            if solo_tutor is not None and t["id"] != solo_tutor:
                continue
            if excluir_tutor is not None and t["id"] == excluir_tutor:
                continue
            if not _tutor_cumple(t, materia, idioma, nivel):
                continue
            efectivo = _bloque_efectivo(dia, b)
            if efectivo is None:
                continue
            inicio, fin_bloque = efectivo
            while inicio + DURACION <= fin_bloque:
                i_utc = inicio.astimezone(timezone.utc)
                if _validar_hora(con, t["id"], i_utc) is None:
                    resultados.append({
                        "tutor_id": t["id"], "tutor": t["nombre"], "materias": t["materias"],
                        "idiomas": t["idiomas"], "niveles": t["niveles"],
                        "inicio_utc": a_iso(i_utc), "hora_cliente": formato_local(i_utc, zona)})
                inicio += DURACION
        dia += timedelta(days=1)
    resultados.sort(key=lambda r: r["inicio_utc"])
    return resultados


def buscar_horarios(contacto, fecha_inicio, fecha_fin, materia=None, idioma=None, nivel=None, tutor_id=None,
                    tutor_nombre=None):
    d0, d1 = date.fromisoformat(fecha_inicio), date.fromisoformat(fecha_fin)
    if d1 < d0:
        d0, d1 = d1, d0
    d1 = min(d1, d0 + timedelta(days=MAX_DIAS_BUSQUEDA))
    with conectar() as con:
        fam = _familia(con, contacto)
        if fam is None or not fam["zona_horaria"]:
            return {"ok": False, "error": "Falta la zona horaria de la familia. Pregunta el pais y el estado o la "
                                          "zona y llama a registrar_interesado o fijar_zona_horaria."}
        zona = fam["zona_horaria"]
        tutores = {t["id"]: t for t in con.execute("SELECT * FROM tutors")}
        if tutor_id is None and tutor_nombre:
            coinc = [t["id"] for t in tutores.values() if _n(t["nombre"]) == _n(tutor_nombre)]
            if not coinc:
                return {"ok": False, "error": f"No hay un tutor llamado {tutor_nombre}. Usa listar_tutores y ofrece los que existen."}
            tutor_id = coinc[0]
        if tutor_id is not None:  # continuidad: el tutor pedido debe cumplir las tres condiciones
            tutor_id = int(tutor_id)
            t = tutores.get(tutor_id)
            if t is None:
                return {"ok": False, "error": "Ese tutor no existe."}
            if not _tutor_cumple(t, materia, idioma, nivel):
                return {"ok": False,
                        "error": f"{t['nombre']} no cumple la materia, el idioma y el nivel pedidos. "
                                 "Explicalo y ofrece otros tutores buscando sin tutor_id."}
        resultados = _horarios_libres(con, d0, d1, zona, tutores, materia, idioma, nivel, solo_tutor=tutor_id)
        res = {"zona_horaria": zona, "horarios": resultados[:12], "total_encontrados": len(resultados),
               "nota": "Ofrece solo estos horarios, ya convertidos a la zona de la familia. Si la lista esta vacia, "
                       "dilo (puede que ningun tutor cumpla materia, idioma y nivel, o que no haya cupos) y propone otras fechas."}
        if tutor_id is not None and not resultados:
            alt = _horarios_libres(con, d0, d1, zona, tutores, materia, idioma, nivel, excluir_tutor=tutor_id)
            res["sin_horarios_con_ese_tutor"] = True
            res["alternativas_otros_tutores"] = alt[:6]
            # siguiente dia disponible con el mismo tutor, mas alla del rango pedido
            futuros = _horarios_libres(con, d1 + timedelta(days=1), d1 + timedelta(days=MAX_DIAS_BUSQUEDA), zona,
                                       tutores, materia, idioma, nivel, solo_tutor=tutor_id)
            res["siguiente_disponible_mismo_tutor"] = futuros[:3]
            abierto = con.execute("SELECT 1 FROM escalations WHERE contacto = ? AND motivo = 'sin_cupo' AND estado = 'abierto'",
                                  (contacto,)).fetchone()
            if not abierto:
                con.execute("INSERT INTO escalations (contacto, motivo, resumen, cola, prioridad, creada_utc) "
                            "VALUES (?, 'sin_cupo', ?, 'coordinacion', 'normal', ?)",
                            (contacto, f"Sin horarios libres con {tutores[tutor_id]['nombre']} entre {d0} y {d1}.",
                             a_iso(ahora_utc())))
                _evento(con, contacto, "escalamiento", f"sin_cupo: {tutores[tutor_id]['nombre']}")
            res["nota"] += (" No hay horarios con ese tutor: ofrece el siguiente dia disponible o un tutor alternativo "
                            "de las listas, y di que una persona del equipo fue avisada.")
    return res


def agendar_sesion(contacto, estudiante, grado, tema, correo_estudiante, materia, idioma, nivel,
                   tutor_id, inicio_utc, confirmacion_explicita=False, semanas=1, material=""):
    if confirmacion_explicita is not True:
        return {"ok": False, "error": "No hay confirmacion explicita por escrito. Propone el horario concreto y "
                                      "espera un si claro en palabras. Un emoji, un 'ok' suelto o un 'tal vez' no cuentan."}
    campos = {"estudiante": estudiante, "grado": grado, "tema": tema, "correo_estudiante": correo_estudiante,
              "materia": materia, "idioma": idioma, "nivel": nivel}
    faltan = [k for k, v in campos.items() if not str(v or "").strip()]
    if faltan:
        return {"ok": False, "error": f"Faltan datos para agendar: {', '.join(faltan)}. Pideselos a la familia."}
    if not CORREO.match(correo_estudiante.strip()):
        return {"ok": False, "error": "correo_estudiante no parece un correo valido. Pide que lo confirmen."}
    try:
        semanas = int(semanas)
    except (TypeError, ValueError):
        return {"ok": False, "error": "semanas debe ser un numero."}
    if not 1 <= semanas <= MAX_SEMANAS_RECURRENTES:
        return {"ok": False, "error": f"Las tutorias recurrentes van de 1 a {MAX_SEMANAS_RECURRENTES} semanas."}
    inicio0 = de_iso(inicio_utc)
    with conectar() as con:
        fam = _familia(con, contacto)
        error = _falta_ficha(fam)
        if error:
            return error
        zona = fam["zona_horaria"]
        tutor = con.execute("SELECT * FROM tutors WHERE id = ?", (int(tutor_id),)).fetchone()
        if tutor is None:
            return {"ok": False, "error": "Ese tutor no existe."}
        if not _tutor_cumple(tutor, materia, idioma, nivel):
            return {"ok": False, "error": f"{tutor['nombre']} no cumple la materia, el idioma y el nivel pedidos."}
        error = _validar_hora(con, int(tutor_id), inicio0)
        if error:
            return {"ok": False, "error": error}
        datos = (str(grado).strip(), correo_estudiante.strip(), str(materia).strip(), idioma, nivel)
        st = _alumno_por_nombre(con, fam["id"], estudiante)
        if st is None:
            cur = con.execute("""INSERT INTO students (grado, correo_estudiante, materia, idioma, nivel, family_id, nombre)
                                 VALUES (?, ?, ?, ?, ?, ?, ?)""", datos + (fam["id"], estudiante.strip()))
            student_id, proceso = cur.lastrowid, ""
        else:
            student_id, proceso = st["id"], st["proceso"]
            con.execute("""UPDATE students SET grado = ?, correo_estudiante = ?, materia = ?, idioma = ?, nivel = ?
                           WHERE id = ?""", datos + (student_id,))
        if st is None or st["tutor_id"] is None:
            con.execute("UPDATE students SET tutor_id = ? WHERE id = ?", (int(tutor_id), student_id))
        previas = con.execute("SELECT COUNT(*) FROM sessions WHERE student_id = ? AND estado = 'agendada'",
                              (student_id,)).fetchone()[0]
        # La primera sesion es diagnostica, salvo que el alumno ya lleve un proceso con la empresa.
        primera = "diagnostica" if previas == 0 and proceso != "en_proceso" else "regular"
        sesiones, omitidas, inicios = [], [], []
        for k in range(semanas):
            ini = inicio0 + timedelta(days=7 * k)
            if k > 0:
                motivo = _validar_hora(con, int(tutor_id), ini)
                if motivo:
                    omitidas.append({"inicio_utc": a_iso(ini), "hora_cliente": formato_local(ini, zona),
                                     "motivo": motivo})
                    continue
            cur = con.execute(
                """INSERT INTO sessions (student_id, tutor_id, inicio_utc, fin_utc, tipo, enlace, tema, material, creada_utc)
                   VALUES (?, ?, ?, ?, ?, '', ?, ?, ?)""",
                (student_id, int(tutor_id), a_iso(ini), a_iso(ini + DURACION),
                 primera if k == 0 else "regular", str(tema).strip(), str(material or "").strip(),
                 a_iso(ahora_utc())))
            sid = cur.lastrowid
            enlace = f"https://meet.example.com/jcc-{sid:05d}"  # enlace de ejemplo
            con.execute("UPDATE sessions SET enlace = ? WHERE id = ?", (enlace, sid))
            _evento(con, contacto, "sesion_agendada", f"{enlace} | {a_iso(ini)}", sid)
            sesiones.append(_resumen_sesion(_sesion_de(con, contacto, sid)))
            inicios.append(ini)
        con.execute("UPDATE families SET etapa = 'activo' WHERE id = ?", (fam["id"],))
    res = {"ok": True, "precio_usd_hora": PRECIO_HORA_USD, "duracion_minutos": 60, **sesiones[0]}
    if semanas > 1:
        res["total_sesiones"] = len(sesiones)
        res["sesiones"] = [{"sesion_id": s["sesion_id"], "hora_cliente": s["hora_cliente"], "tipo": s["tipo"]}
                           for s in sesiones]
        res["omitidas"] = omitidas
        aviso = _aviso_cambio_hora(zona, inicios)
        if aviso:
            res["aviso_cambio_de_hora"] = aviso
    return res


def reagendar_sesion(contacto, sesion_id, nuevo_inicio_utc, confirmacion_explicita=False):
    if confirmacion_explicita is not True:
        return {"ok": False, "error": "No hay confirmacion explicita por escrito de una fecha y hora concretas. "
                                      "Pregunta por un horario concreto (por ejemplo: 'Le funciona el jueves a las 6:30 p. m.?') "
                                      "y espera un si en palabras. Un emoji no es una confirmacion."}
    nuevo = de_iso(nuevo_inicio_utc)
    with conectar() as con:
        s = _sesion_de(con, contacto, int(sesion_id))
        if s is None or s["estado"] != "agendada":
            return {"ok": False, "error": "No encontre una sesion agendada con ese numero para este contacto."}
        if de_iso(s["inicio_utc"]) - ahora_utc() < AVISO_MINIMO:
            return {"ok": False, "requiere_humano": True,
                    "error": "Faltan menos de 24 horas: el plazo minimo para cambiar una sesion es un dia antes. "
                             "Explica la regla; si insiste, debe decidirlo una persona."}
        if s["reagendada_veces"] >= MAX_REAGENDADOS:
            return {"ok": False, "requiere_humano": True,
                    "error": f"Esta sesion ya se reagendo {MAX_REAGENDADOS} veces, que es el maximo. "
                             "Explica la regla y pasa el caso a coordinacion."}
        error = _validar_hora(con, s["tutor_id"], nuevo, excluir_id=s["id"])
        if error:
            return {"ok": False, "error": error}
        con.execute("""UPDATE sessions SET inicio_utc = ?, fin_utc = ?, recordatorio_enviado = 0,
                       pendiente_reprogramar = 0, reprogramar_desde = '',
                       reagendada_veces = reagendada_veces + 1 WHERE id = ?""",
                    (a_iso(nuevo), a_iso(nuevo + DURACION), s["id"]))
        _evento(con, contacto, "sesion_reagendada", f"{s['inicio_utc']} -> {a_iso(nuevo)}", s["id"])
        s = _sesion_de(con, contacto, s["id"])
    return {"ok": True, "reagendos_restantes": MAX_REAGENDADOS - s["reagendada_veces"], **_resumen_sesion(s)}


def cancelar_sesion(contacto, sesion_id, confirmar_sin_devolucion=False):
    with conectar() as con:
        s = _sesion_de(con, contacto, int(sesion_id))
        if s is None or s["estado"] != "agendada":
            return {"ok": False, "error": "No encontre una sesion agendada con ese numero para este contacto."}
        tarde = de_iso(s["inicio_utc"]) - ahora_utc() < AVISO_MINIMO
        if tarde and not confirmar_sin_devolucion:
            return {"ok": False, "requiere_confirmacion": True,
                    "error": "Faltan menos de 24 horas: cancelar ahora no tiene devolucion de lo pagado por la "
                             "clase. Explicalo y pregunta si desea cancelar de todos modos. Si confirma, repite "
                             "con confirmar_sin_devolucion=true. Si pide devolucion o una excepcion, escala."}
        estado = "cancelada_tarde" if tarde else "cancelada"
        con.execute("UPDATE sessions SET estado = ? WHERE id = ?", (estado, s["id"]))
        _evento(con, contacto, "sesion_cancelada", estado, s["id"])
        s = _sesion_de(con, contacto, s["id"])
    return {"ok": True, "sin_devolucion": tarde, **_resumen_sesion(s)}


def consultar_sesion(contacto, estudiante=None):
    with conectar() as con:
        sesiones = _ficha(con, contacto)["sesiones_proximas"]
    return {"sesiones": [s for s in sesiones if not estudiante or _n(estudiante) in _n(s["estudiante"])]}


def solicitar_reprogramacion(contacto, sesion_id):
    """El cliente pide cambiar una sesion pero aun no hay fecha confirmada: queda pendiente y vigilada."""
    with conectar() as con:
        s = _sesion_de(con, contacto, int(sesion_id))
        if s is None or s["estado"] != "agendada":
            return {"ok": False, "error": "No encontre una sesion agendada con ese numero para este contacto."}
        if not s["pendiente_reprogramar"]:
            con.execute("UPDATE sessions SET pendiente_reprogramar = 1, reprogramar_desde = ? WHERE id = ?",
                        (a_iso(ahora_utc()), s["id"]))
            _evento(con, contacto, "reprogramacion_solicitada", "", s["id"])
    return {"ok": True, "sesion_id": int(sesion_id),
            "siguiente_paso": "Todavia NO se cambia nada. Busca horarios del mismo tutor y propone UNO concreto con una "
                              "pregunta. Solo con un si escrito en palabras llama a reagendar_sesion con "
                              "confirmacion_explicita=true. Si pasan 24 horas sin confirmacion una persona recibira un aviso."}


def reenviar_enlace(contacto, sesion_id, persona_coincide_con_alumno=True):
    with conectar() as con:
        s = _sesion_de(con, contacto, int(sesion_id))
        if s is None or s["estado"] != "agendada":
            return {"ok": False, "error": "No encontre una sesion agendada con ese numero para este contacto."}
        zona = ZoneInfo(s["zona_horaria"] or PR)
        inicio, fin = de_iso(s["inicio_utc"]), de_iso(s["fin_utc"])
        hora = _resumen_sesion(s)["hora_cliente"]
        if persona_coincide_con_alumno is not True:
            _evento(con, contacto, "acceso_no_verificado", s["enlace"], s["id"])
            return {"ok": False, "acceso_denegado": True, "requiere_humano": True,
                    "error": "La persona que intenta entrar no coincide con el alumno registrado. No des el enlace. "
                             "Explica con amabilidad que por seguridad una persona del equipo lo revisara y escala con "
                             "motivo acceso_no_verificado."}
        if ahora_utc() >= fin:
            return {"ok": False, "error": f"Esa sesion ya termino ({hora}). Ofrece reagendar o escala si hubo un problema."}
        if inicio.astimezone(zona).date() != ahora_utc().astimezone(zona).date():
            return {"ok": False, "no_es_hoy": True,
                    "error": f"Esa sesion no es hoy, es {hora}. No reenvies el enlace todavia; confirma que se refiere a esa sesion."}
        previos = con.execute("SELECT COUNT(*) FROM events WHERE tipo = 'enlace_reenviado' AND session_id = ?",
                              (s["id"],)).fetchone()[0]
        if previos >= MAX_ENVIOS_ENLACE:
            tutor = con.execute("SELECT * FROM tutors WHERE id = ?", (s["tutor_id"],)).fetchone()
            if tutor and tutor["contacto"]:
                con.execute("INSERT INTO outbox (contacto, texto, creado_utc) VALUES (?, ?, ?)",
                            (tutor["contacto"], f"Aviso: el alumno {s['estudiante']} no logra entrar a la sesion de {hora}. "
                             "Espere unos minutos, coordinacion lo esta resolviendo.", a_iso(ahora_utc())))
                _evento(con, contacto, "aviso_tutor", f"retraso sesion {s['id']}", s["id"])
            return {"ok": False, "requiere_humano": True, "tutor_avisado": True,
                    "error": f"Ya se envio el enlace {MAX_ENVIOS_ENLACE} veces y el problema sigue. No lo envies de nuevo: "
                             "escala con motivo enlace_no_funciona, prioridad inmediata, y di que el tutor ya fue avisado "
                             "para que espere."}
        _evento(con, contacto, "enlace_reenviado", s["enlace"], s["id"])
    return {"ok": True, "enlace": s["enlace"], "hora_cliente": hora, "intento": previos + 1,
            "instrucciones": ["Abrir el enlace desde el dispositivo del alumno.", "Pulsar el boton Unirse.",
                              "Entrar con la cuenta del alumno, no la de otro familiar."],
            "nota": "El enlace se envia solo a esta conversacion. Nunca lo mandes a otros numeros o cuentas."}


def consultar_historial(contacto, estudiante=None, limite=10):
    """Sesiones pasadas y proximas (mas recientes primero) con su estado y si ya tienen factura."""
    with conectar() as con:
        filas = con.execute(_SQL_SESION + "WHERE f.contacto = ? ORDER BY s.inicio_utc DESC", (contacto,)).fetchall()
        facturadas = {r["session_id"]: r["numero"] for r in
                      con.execute("SELECT session_id, numero FROM invoices WHERE contacto = ?", (contacto,))}
    out = []
    for s in filas:
        if estudiante and _n(estudiante) not in _n(s["estudiante"]):
            continue
        r = _resumen_sesion(s)
        r["factura"] = facturadas.get(s["id"])
        out.append(r)
    return {"sesiones": out[:int(limite)]}


def generar_factura(contacto, sesion_id=None, estudiante=None):
    """Una factura por sesion. Sin sesion_id usa la sesion de hoy; si hay varias, pide elegir."""
    with conectar() as con:
        fam = _familia(con, contacto)
        if fam is None:
            return {"ok": False, "error": "No hay ficha para este contacto."}
        zona = ZoneInfo(fam["zona_horaria"] or PR)
        if sesion_id is None:
            hoy = ahora_utc().astimezone(zona).date()
            candidatas = [s for s in con.execute(_SQL_SESION + "WHERE f.contacto = ? AND s.estado IN "
                                                 "('agendada', 'cancelada_tarde')", (contacto,))
                          if de_iso(s["inicio_utc"]).astimezone(zona).date() == hoy
                          and (not estudiante or _n(estudiante) in _n(s["estudiante"]))]
            if not candidatas:
                return {"ok": False, "error": "No hay sesiones hoy. Pregunta de que sesion es la factura y usa "
                                              "consultar_historial para encontrarla."}
            if len(candidatas) > 1:
                return {"ok": False, "error": "Hay varias sesiones hoy: " + "; ".join(
                    f"sesion {s['id']} de {s['estudiante']}" for s in candidatas) + ". Pregunta cual."}
            s = candidatas[0]
        else:
            s = _sesion_de(con, contacto, int(sesion_id))
            if s is None or s["estado"] == "cancelada":
                return {"ok": False, "error": "No encontre esa sesion cobrable para este contacto."}
        previa = con.execute("SELECT * FROM invoices WHERE session_id = ?", (s["id"],)).fetchone()
        if previa:
            return {"ok": True, "reenvio": True, "numero": previa["numero"], "monto_usd": previa["monto_usd"],
                    "enlace_factura": previa["enlace"], "sesion": _resumen_sesion(s)["hora_cliente"],
                    "estudiante": s["estudiante"]}
        numero = f"F-{s['id']:05d}"
        try:
            res = sistema_facturacion_generar(s, PRECIO_HORA_USD, numero)
        except Exception as e:
            _evento(con, contacto, "factura_fallida", f"sesion {s['id']}: {type(e).__name__}", s["id"])
            return {"ok": False, "requiere_humano": True,
                    "error": f"El sistema de facturacion fallo. Escala con motivo factura_fallida y dile al cliente que "
                             f"la factura se le enviara en un maximo de {PLAZO_FACTURA_HORAS} horas."}
        con.execute("INSERT INTO invoices (session_id, contacto, numero, monto_usd, enlace, creada_utc) "
                    "VALUES (?, ?, ?, ?, ?, ?)", (s["id"], contacto, numero, PRECIO_HORA_USD, res["enlace"],
                                                 a_iso(ahora_utc())))
        con.execute("UPDATE families SET pagos_pendientes_usd = pagos_pendientes_usd + ? WHERE id = ?",
                    (PRECIO_HORA_USD, fam["id"]))
        _evento(con, contacto, "factura_generada", numero, s["id"])
    return {"ok": True, "reenvio": False, "numero": numero, "monto_usd": PRECIO_HORA_USD, "enlace_factura": res["enlace"],
            "sesion": _resumen_sesion(s)["hora_cliente"], "estudiante": s["estudiante"]}


def consultar_precios(contacto):
    hoy = ahora_utc().astimezone(ZONA_NEGOCIO).date()
    vigentes = [p for p in PAQUETES
                if date.fromisoformat(p["vigente_desde"]) <= hoy <= date.fromisoformat(p["vigente_hasta"])]
    nota = ("Hay paquetes vigentes: informa solo estos." if vigentes else
            "No hay paquetes vigentes. No inventes paquetes ni descuentos; si preguntan, escala con motivo fuera_de_reglas.")
    return {"tarifa_usd_hora": PRECIO_HORA_USD, "duracion_minutos": 60, "paquetes_vigentes": vigentes, "nota": nota}


def escalar_a_humano(contacto, motivo, resumen, estudiante=None, prioridad="normal"):
    """Pasa el caso a una persona. Las solicitudes de hablar con alguien de una familia que aun no es cliente
    van a la cola de ventas. Si se indica estudiante, el motivo queda anotado en su ficha."""
    prioridad = "inmediata" if prioridad == "inmediata" else "normal"
    with conectar() as con:
        fam = _familia(con, contacto)
        cola = "ventas" if motivo == "hablar_con_persona" and (fam is None or fam["etapa"] != "activo") else "coordinacion"
        cur = con.execute(
            "INSERT INTO escalations (contacto, motivo, resumen, cola, prioridad, creada_utc) VALUES (?, ?, ?, ?, ?, ?)",
            (contacto, motivo, resumen, cola, prioridad, a_iso(ahora_utc())))
        if fam is not None:
            alumno = _alumno_por_nombre(con, fam["id"], estudiante) if estudiante else None
            if alumno is None and motivo in ("queja", "cambio_tutor", "conflicto_tutor"):
                filas = con.execute("SELECT * FROM students WHERE family_id = ?", (fam["id"],)).fetchall()
                alumno = filas[0] if len(filas) == 1 else None
            if alumno is not None:
                nota = f"[{a_iso(ahora_utc())}] {motivo}: {resumen}"
                con.execute("UPDATE students SET notas = ? WHERE id = ?",
                            ((alumno["notas"] + "\n" + nota).strip(), alumno["id"]))
        _evento(con, contacto, "escalamiento", f"{motivo} ({cola}, {prioridad}): {resumen}")
    print(f"\n[ESCALAMIENTO #{cur.lastrowid}] {contacto} | {motivo} | cola {cola} | {prioridad} | {resumen}\n")
    return {"ok": True, "caso": cur.lastrowid, "cola": cola,
            "mensaje": "Caso enviado a una persona del equipo. Le escribira pronto; no prometas resultados."}


# ---------------------------------------------------------------- registro para el LLM
FUNCIONES = {f.__name__: f for f in (
    registrar_interesado, fijar_zona_horaria, consultar_ficha, listar_tutores, buscar_horarios,
    agendar_sesion, solicitar_reprogramacion, reagendar_sesion, cancelar_sesion, consultar_sesion,
    consultar_historial, reenviar_enlace, generar_factura, consultar_precios, escalar_a_humano)}


def _tool(nombre, descripcion, propiedades, requeridos):
    return {"type": "function", "function": {
        "name": nombre, "description": descripcion,
        "parameters": {"type": "object", "properties": propiedades, "required": requeridos}}}


S = {"type": "string"}
MATERIA = {"type": "string", "description": "Materia, ej. Algebra, Matematicas, Fisica, SAT"}
IDIOMA = {"type": "string", "enum": IDIOMAS, "description": "Idioma de la clase"}
NIVEL = {"type": "string", "enum": NIVELES,
         "description": "Nivel segun el grado: 1 a 5 primaria, 6 a 8 intermedia, 9 a 12 superior, universidad universitario"}
SESION_ID = {"type": "integer", "description": "Numero de sesion (consultar_sesion o la ficha)"}
TOOLS = [
    _tool("registrar_interesado",
          "Registra o actualiza la ficha de una familia nueva o referida con sus datos y fija su zona horaria "
          "si el pais y lugar bastan. Llamala cuando tengas todos los datos.",
          {"nombre_acudiente": {"type": "string", "description": "Nombre de quien escribe"},
           "rol": {"type": "string", "enum": ROLES, "description": "Con quien se habla: madre, padre, alumno u otro"},
           "nombre_estudiante": S, "edad": {"type": "integer", "description": "Edad del estudiante"},
           "pais": {"type": "string", "description": "Pais donde esta la familia"},
           "lugar": {"type": "string", "description": "Estado, zona o 'hora PR/FL/NY/TX/CA' si es EE. UU."},
           "modalidad": {"type": "string", "enum": MODALIDADES},
           "materia": MATERIA,
           "proceso": {"type": "string", "enum": PROCESOS, "description": "primera_vez o en_proceso (ya lleva un proceso)"},
           "correo": {"type": "string", "description": "Correo de la familia"}},
          ["nombre_acudiente", "rol", "nombre_estudiante", "edad", "pais", "modalidad", "materia", "proceso", "correo"]),
    _tool("fijar_zona_horaria",
          "Guarda la zona horaria de la familia a partir del pais y del estado o zona que digan.",
          {"pais": S, "lugar": {"type": "string", "description": "Estado, zona o 'hora PR/FL/NY/TX/CA'"}},
          ["pais"]),
    _tool("consultar_ficha", "Devuelve la ficha de la familia: alumnos, tutor asignado, sesiones, pagos y casos abiertos.",
          {}, []),
    _tool("listar_tutores",
          "Lista los tutores que cumplen materia, idioma y nivel, con sus bloques semanales (hora de Puerto Rico).",
          {"materia": MATERIA, "idioma": IDIOMA, "nivel": NIVEL}, []),
    _tool("buscar_horarios",
          "Devuelve horarios libres reales (60 minutos) entre dos fechas, maximo 14 dias, en la zona de la familia. "
          "Solo incluye tutores que cumplen materia, idioma y nivel. Para un tutor concreto pasa su tutor_id.",
          {"fecha_inicio": {"type": "string", "description": "YYYY-MM-DD"},
           "fecha_fin": {"type": "string", "description": "YYYY-MM-DD"},
           "materia": MATERIA, "idioma": IDIOMA, "nivel": NIVEL,
           "tutor_id": {"type": "integer", "description": "Opcional: horarios de un tutor o continuidad"},
           "tutor_nombre": {"type": "string", "description": "Opcional: nombre del tutor si el cliente lo menciona"}},
          ["fecha_inicio", "fecha_fin"]),
    _tool("agendar_sesion",
          "Agenda una sesion de 60 minutos en un horario devuelto por buscar_horarios. Con semanas mayor que 1 "
          "agenda tutorias recurrentes, una por semana a la misma hora. Exige todos los datos.",
          {"estudiante": {"type": "string", "description": "Nombre del estudiante"},
           "grado": {"type": "string", "description": "Grado del estudiante, ej. 10"},
           "tema": {"type": "string", "description": "Tema o contenido a trabajar"},
           "correo_estudiante": S, "materia": MATERIA, "idioma": IDIOMA, "nivel": NIVEL,
           "tutor_id": {"type": "integer"},
           "inicio_utc": {"type": "string", "description": "Copia exacta de inicio_utc de buscar_horarios"},
           "confirmacion_explicita": {"type": "boolean",
                                      "description": "true solo si el cliente confirmo ESE horario con palabras escritas. Un emoji no cuenta"},
           "semanas": {"type": "integer", "description": f"Semanas seguidas (1 a {MAX_SEMANAS_RECURRENTES}); 1 si no es recurrente"},
           "material": {"type": "string",
                        "description": "Material de trabajo que enviara la familia (PDF, fotos, ejercicios) o 'pendiente'"}},
          ["estudiante", "grado", "tema", "correo_estudiante", "materia", "idioma", "nivel", "tutor_id", "inicio_utc",
           "confirmacion_explicita"]),
    _tool("solicitar_reprogramacion",
          "Registra que el cliente quiere cambiar una sesion y aun no hay nueva fecha. No mueve nada. Llamala apenas lo pidan.",
          {"sesion_id": SESION_ID}, ["sesion_id"]),
    _tool("reagendar_sesion",
          "Mueve una sesion existente a otro horario libre del mismo tutor. Maximo 3 reagendados por sesion y un dia de aviso.",
          {"sesion_id": SESION_ID,
           "nuevo_inicio_utc": {"type": "string", "description": "Copia exacta de inicio_utc de buscar_horarios"},
           "confirmacion_explicita": {"type": "boolean",
                                      "description": "true solo si el cliente acepto ESE horario con palabras escritas. Un emoji no cuenta"}},
          ["sesion_id", "nuevo_inicio_utc", "confirmacion_explicita"]),
    _tool("cancelar_sesion",
          "Cancela una sesion. Con menos de 24 horas no hay devolucion: primero informa y pide confirmacion.",
          {"sesion_id": SESION_ID,
           "confirmar_sin_devolucion": {"type": "boolean",
                                        "description": "true solo si la familia confirmo que acepta cancelar sin devolucion"}},
          ["sesion_id"]),
    _tool("consultar_sesion", "Lista las proximas sesiones agendadas de este contacto.",
          {"estudiante": {"type": "string", "description": "Opcional, filtra por nombre"}}, []),
    _tool("consultar_historial", "Lista sesiones pasadas y proximas con su estado y numero de factura.",
          {"estudiante": {"type": "string", "description": "Opcional, filtra por nombre"},
           "limite": {"type": "integer", "description": "Maximo de sesiones, por defecto 10"}}, []),
    _tool("reenviar_enlace",
          "Verifica que la sesion sea de hoy y este activa, y reenvia el enlace con instrucciones. Maximo 2 envios por sesion.",
          {"sesion_id": SESION_ID,
           "persona_coincide_con_alumno": {"type": "boolean",
                                           "description": "false si quien intenta entrar no es el alumno registrado"}},
          ["sesion_id"]),
    _tool("generar_factura",
          "Genera la factura de una sesion (una por sesion) o reenvia la que ya existe. Sin sesion_id usa la sesion de hoy.",
          {"sesion_id": SESION_ID, "estudiante": {"type": "string", "description": "Opcional, si hay varios alumnos"}}, []),
    _tool("consultar_precios", "Devuelve la tarifa por hora y los paquetes vigentes. Nunca des precios de memoria.",
          {}, []),
    _tool("escalar_a_humano", "Pasa la conversacion a una persona con un resumen corto.",
          {"motivo": {"type": "string", "enum": MOTIVOS},
           "resumen": {"type": "string", "description": "Una o dos frases con lo que pide la familia o la queja"},
           "estudiante": {"type": "string", "description": "Opcional: alumno afectado; el motivo queda anotado en su ficha"},
           "prioridad": {"type": "string", "enum": ["normal", "inmediata"],
                         "description": "inmediata si el cliente esta molesto o el problema es en vivo"}},
          ["motivo", "resumen"]),
]


def ejecutar(nombre, argumentos_json, contacto):
    """Ejecuta una herramienta. El contacto lo pone el servidor, nunca el modelo."""
    try:
        args = json.loads(argumentos_json or "{}")
        args.pop("contacto", None)
        resultado = FUNCIONES[nombre](contacto=contacto, **args)
    except Exception as e:  # el modelo recibe el error y puede corregirse
        resultado = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    return json.dumps(resultado, ensure_ascii=False)