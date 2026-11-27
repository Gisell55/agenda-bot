"""Pruebas de las reglas sin LLM ni API key: python prueba_herramientas.py"""
import json
import os
from datetime import date, datetime, time, timedelta, timezone

os.environ.setdefault("LLM_API_KEY", "prueba")  # agente.py la exige al importarse; aqui no se usa

import db

db.RUTA_DB = db.RUTA_DB.with_name("prueba.db")
db.RUTA_DB.unlink(missing_ok=True)
db.inicializar()

import herramientas as h
from agente import _es_cierre, _marcar, _solo_simbolos
from recordatorios import enviar_recordatorios, enviar_seguimientos, revisar_reprogramaciones

PR = h.ZONA_NEGOCIO
hoy = h.ahora_utc().astimezone(PR).date()


def proximo(dia_semana, hora, minimo_dias=3, semanas_extra=0):
    """Inicio en UTC (texto) del proximo dia de la semana dado a esa hora de Puerto Rico."""
    d = hoy + timedelta(days=minimo_dias)
    while d.weekday() != dia_semana:
        d += timedelta(days=1)
    d += timedelta(weeks=semanas_extra)
    return h.a_iso(datetime.combine(d, hora, PR))


def datos_agenda(**extra):
    base = dict(estudiante="Mateo", grado="10", tema="ecuaciones cuadraticas",
                correo_estudiante="mateo.lopez@example.com", materia="algebra", idioma="espanol", nivel="superior",
                confirmacion_explicita=True)
    base.update(extra)
    return base


def registrar(contacto="t-1", **extra):
    base = dict(contacto=contacto, nombre_acudiente="Lopez", rol="madre", nombre_estudiante="Mateo", edad=15,
                pais="Puerto Rico", modalidad="virtual", materia="algebra", proceso="primera_vez",
                correo="familia.lopez@example.com")
    base.update(extra)
    return h.registrar_interesado(**base)


def sql(consulta, params=()):
    with db.conectar() as con:
        return con.execute(consulta, params).fetchall()


# 1. Zonas horarias y alias
assert h.resolver_zona("Puerto Rico", "") == (h.PR, "ok")
assert h.resolver_zona("Estados Unidos", "hora FL") == (h.NY, "ok")
assert h.resolver_zona("EE. UU.", "hora TX") == (h.CHI, "ok")
assert h.resolver_zona("Estados Unidos", "hora CA") == (h.LA, "ok")
assert h.resolver_zona("Estados Unidos", "hora NY") == (h.NY, "ok")
assert h.resolver_zona("Argentina", "Cordoba") == (h.BA, "ok")
assert h.resolver_zona("Estados Unidos", "") == (None, "falta_lugar")
assert h.resolver_zona("Colombia", "") == (None, "no_atendida")
print("1. Zonas y alias: OK")

# 2. Sin zona no hay horarios
sin_zona = h.buscar_horarios("nuevo-0", str(hoy), str(hoy + timedelta(days=7)))
assert sin_zona["ok"] is False and "zona" in sin_zona["error"].lower()
print("2. Sin zona no ofrece horarios: OK")

# 3. Nuevo interesado: validaciones, ficha, pais, modalidad
assert registrar(correo="no-es-correo")["ok"] is False
assert registrar(edad=1)["ok"] is False
assert registrar(rol="tio")["ok"] is False
assert registrar(nombre_acudiente="")["ok"] is False
r = registrar("t-1")
assert r["ok"] and r["tratamiento"] == "Sra." and r["zona_horaria"] == h.PR
f = h.consultar_ficha("t-1")
assert f["familia"]["rol"] == "madre" and f["alumnos"][0]["nombre"] == "Mateo" and f["alumnos"][0]["proceso"] == "primera_vez"
r = registrar("t-2", rol="padre", pais="Estados Unidos")
assert r["ok"] and r["tratamiento"] == "Sr." and r["zona_horaria"] is None and "fijar_zona_horaria" in r["siguiente_paso"]
assert h.fijar_zona_horaria("t-2", "Estados Unidos", "hora FL")["zona_horaria"] == h.NY
r = registrar("t-3", pais="Colombia")
assert r["requiere_humano"] is True
r = registrar("t-4", modalidad="presencial")
assert r["requiere_humano"] is True and "presencial" in r["siguiente_paso"]
assert h.fijar_zona_horaria("t-5", "Estados Unidos")["ok"] is False
# una sola ficha por familia aunque se registre dos veces; un alumno nuevo se agrega a la misma familia
registrar("t-1")
registrar("t-1", nombre_estudiante="Lucia", edad=9)
assert len(sql("SELECT * FROM families WHERE contacto = 't-1'")) == 1
assert len(sql("SELECT s.* FROM students s JOIN families f ON f.id = s.family_id WHERE f.contacto = 't-1'")) == 2
assert "Se habla con: madre, Sra. Lopez" in h.ficha_texto("t-1")
assert "Contacto nuevo" in h.ficha_texto("no-existe")
print("3. Nuevo interesado y ficha unica: OK")

# 4. Horarios en la zona de la familia, con ventana del negocio
inicio, fin = str(hoy), str(hoy + timedelta(days=13))
ny = h.buscar_horarios("t-2", inicio, fin, materia="algebra", idioma="espanol", nivel="superior")
assert ny["zona_horaria"] == h.NY and ny["horarios"] and h.NY in ny["horarios"][0]["hora_cliente"]
pr_ = h.buscar_horarios("t-1", inicio, fin, materia="algebra", idioma="espanol", nivel="superior")
assert pr_["horarios"] and h.PR in pr_["horarios"][0]["hora_cliente"]
limite = h.a_iso(h.ahora_utc() + timedelta(hours=24))
for x in pr_["horarios"]:
    assert x["inicio_utc"] > limite
    loc = h.de_iso(x["inicio_utc"]).astimezone(PR)
    assert loc.weekday() != 6, "domingo no se atiende"
    assert loc.time() >= (time(8, 0) if loc.weekday() == 5 else time(15, 30)), "ventana del negocio"
print("4. Horarios reales en la zona de la familia: OK", [x["hora_cliente"] for x in pr_["horarios"][:2]])

# 5. Asignacion por materia, idioma y nivel
def tutores(**kw):
    return {x["tutor"] for x in h.buscar_horarios("t-1", inicio, fin, **kw)["horarios"]}

assert tutores(idioma="ingles") == {"Laura"}
assert tutores(materia="SAT") == {"Andres"}
assert tutores(nivel="universitario") == {"Andres"}
assert tutores(materia="fisica", nivel="universitario") == set()
cont = h.buscar_horarios("t-1", inicio, fin, materia="SAT", idioma="espanol", nivel="superior", tutor_id=1)
assert cont["ok"] is False
assert {t["tutor"] for t in h.listar_tutores("t-1", materia="SAT")["tutores"]} == {"Andres"}
assert "bloques_pr" in h.listar_tutores("t-1")["tutores"][0]
blq = [t for t in h.listar_tutores("t-1")["tutores"] if t["tutor"] == "Andres"][0]["bloques_pr"]
assert any("sabado" in b and "8:00 a. m." in b for b in blq), blq
print("5. Asignacion y consulta de tutores: OK")

# 6. Agendar: diagnostica primero, regular despues, enlace como evento
lun = proximo(0, time(16, 30))  # lunes 4:30 p. m. PR: Andres y Laura libres
a1 = h.agendar_sesion("t-1", tutor_id=1, inicio_utc=lun, **datos_agenda())
assert a1["ok"] and a1["tipo"] == "diagnostica" and a1["enlace"].startswith("https://") and a1["precio_usd_hora"] == 55
a2 = h.agendar_sesion("t-1", tutor_id=1, inicio_utc=proximo(1, time(16, 30)), **datos_agenda())
assert a2["tipo"] == "regular"
assert h.agendar_sesion("t-1", tutor_id=1, inicio_utc=lun, **datos_agenda())["ok"] is False  # ocupado
assert h.agendar_sesion("t-1", tutor_id=1, inicio_utc=proximo(0, time(10, 0)), **datos_agenda())["ok"] is False  # fuera de ventana
assert h.agendar_sesion("t-1", tutor_id=1, inicio_utc=h.a_iso(h.ahora_utc() + timedelta(hours=5)),
                        **datos_agenda())["ok"] is False  # menos de 24 h
assert h.agendar_sesion("t-1", tutor_id=2, inicio_utc=proximo(1, time(17, 30)),
                        **datos_agenda(idioma="ingles"))["ok"] is False  # Andres no da clases en ingles
assert h.agendar_sesion("t-1", tutor_id=1, inicio_utc=proximo(2, time(16, 30)),
                        **datos_agenda(correo_estudiante="mal"))["ok"] is False
assert h.agendar_sesion("nuevo-9", tutor_id=1, inicio_utc=proximo(2, time(16, 30)), **datos_agenda())["ok"] is False  # sin ficha
assert sql("SELECT COUNT(*) AS n FROM events WHERE tipo = 'sesion_agendada'")[0]["n"] == 2
# alumno que ya lleva proceso: primera sesion regular, no diagnostica
registrar("t-6", proceso="en_proceso", nombre_estudiante="Ana")
a = h.agendar_sesion("t-6", tutor_id=1, inicio_utc=proximo(3, time(16, 30)), **datos_agenda(estudiante="Ana"))
assert a["ok"] and a["tipo"] == "regular"
print("6. Agendar y reglas de horario: OK")

# 7. Tutorias recurrentes, con una semana ocupada y cambio de horario de verano
registrar("t-7", nombre_estudiante="Luis")
ocupa = h.agendar_sesion("t-1", tutor_id=1, inicio_utc=proximo(4, time(18, 30), semanas_extra=1),
                         **datos_agenda(estudiante="Lucia", grado="4", nivel="intermedia"))
assert ocupa["ok"], ocupa
serie = h.agendar_sesion("t-7", tutor_id=1, inicio_utc=proximo(4, time(18, 30)), semanas=3,
                         **datos_agenda(estudiante="Luis"))
assert serie["ok"] and serie["total_sesiones"] == 2 and len(serie["omitidas"]) == 1, serie
assert h.agendar_sesion("t-7", tutor_id=1, inicio_utc=proximo(4, time(19, 30)), semanas=99,
                        **datos_agenda(estudiante="Luis"))["ok"] is False
assert h._aviso_cambio_hora(h.NY, [h.de_iso("2027-03-09T20:00:00Z"), h.de_iso("2027-03-16T20:00:00Z")])
assert h._aviso_cambio_hora(h.PR, [h.de_iso("2027-03-09T20:00:00Z"), h.de_iso("2027-03-16T20:00:00Z")]) is None
print("7. Tutorias recurrentes y aviso de horario de verano: OK")

# 8. Reagendar: mismo tutor, maximo 3 veces, un dia de aviso
sid = a1["sesion_id"]
nuevo = proximo(2, time(17, 30))
assert h.reagendar_sesion("t-1", sid, nuevo)["ok"] is False  # sin confirmacion escrita no se mueve
r = h.reagendar_sesion("t-1", sid, nuevo, True)
assert r["ok"] and r["reagendos_restantes"] == 2 and r["inicio_utc"] == nuevo
assert h.reagendar_sesion("otro-contacto", sid, nuevo, True)["ok"] is False  # otra familia no puede tocarla
with db.conectar() as con:
    con.execute("UPDATE sessions SET reagendada_veces = 3 WHERE id = ?", (sid,))
r = h.reagendar_sesion("t-1", sid, proximo(2, time(18, 30)), True)
assert r["ok"] is False and r["requiere_humano"] and "3" in r["error"]
with db.conectar() as con:  # sesion que empieza en 5 horas
    cur = con.execute("INSERT INTO sessions (student_id, tutor_id, inicio_utc, fin_utc, tipo, enlace, creada_utc) "
                      "VALUES (1, 2, ?, ?, 'regular', 'https://meet.example.com/x', ?)",
                      (h.a_iso(h.ahora_utc() + timedelta(hours=5)), h.a_iso(h.ahora_utc() + timedelta(hours=6)),
                       h.a_iso(h.ahora_utc())))
    cercana = cur.lastrowid
r = h.reagendar_sesion("787-555-0101", cercana, proximo(5, time(9, 0)), True)
assert r["ok"] is False and r["requiere_humano"] and "24" in r["error"]
print("8. Reglas de reagendado: OK")

# 9. Cancelar: normal, tardia con confirmacion y sin devolucion
r = h.cancelar_sesion("t-1", a2["sesion_id"])
assert r["ok"] and r["sin_devolucion"] is False and r["estado"] == "cancelada"
r = h.cancelar_sesion("787-555-0101", cercana)
assert r["ok"] is False and r["requiere_confirmacion"] is True
r = h.cancelar_sesion("787-555-0101", cercana, confirmar_sin_devolucion=True)
assert r["ok"] and r["sin_devolucion"] is True and r["estado"] == "cancelada_tarde"
assert h.cancelar_sesion("787-555-0101", cercana)["ok"] is False  # ya cancelada
print("9. Cancelacion normal y tardia: OK")

# 10. Enlaces: solo se reenvian los de hoy (el detalle de los intentos esta en la prueba 19)
e = h.reenviar_enlace("t-1", sid)
assert e["ok"] is False and e["no_es_hoy"] is True
assert h.reenviar_enlace("t-1", cercana)["ok"] is False
print("10. Enlace de otra fecha no se reenvia: OK")

# 11. Precios y paquetes con vigencia
p = h.consultar_precios("t-1")
assert p["tarifa_usd_hora"] == 55 and p["paquetes_vigentes"] == []
h.PAQUETES = [{"nombre": "4 horas", "horas": 4, "precio_usd": 200, "vigente_desde": "2020-01-01", "vigente_hasta": "2099-12-31"},
              {"nombre": "vencido", "horas": 8, "precio_usd": 1, "vigente_desde": "2020-01-01", "vigente_hasta": "2020-12-31"}]
assert [x["nombre"] for x in h.consultar_precios("t-1")["paquetes_vigentes"]] == ["4 horas"]
h.PAQUETES = []
print("11. Precios y paquetes: OK")

# 12. Maximo de sesiones por dia (configurable) y calendario externo
h.MAX_SESIONES_DIA = 1
mar = proximo(1, time(20, 30))  # martes: Laura ya tiene a2 cancelada, asi que queda libre
assert h.agendar_sesion("t-1", tutor_id=1, inicio_utc=mar, **datos_agenda())["ok"] is True
r = h.agendar_sesion("t-1", tutor_id=1, inicio_utc=proximo(1, time(21, 30)), **datos_agenda())
assert r["ok"] is False and "maximo" in r["error"]
h.MAX_SESIONES_DIA = None
h.ocupado_en_calendario_externo = lambda t, i, f: True
assert h.agendar_sesion("t-1", tutor_id=1, inicio_utc=proximo(3, time(21, 30)), **datos_agenda())["ok"] is False
assert h.buscar_horarios("t-1", inicio, fin)["horarios"] == []
h.ocupado_en_calendario_externo = lambda t, i, f: False
print("12. Maximo por dia y calendario externo: OK")

# 13. Recordatorio 24 horas antes, en la zona de la familia
with db.conectar() as con:
    con.execute("INSERT INTO sessions (student_id, tutor_id, inicio_utc, fin_utc, tipo, enlace, creada_utc) "
                "VALUES (3, 1, ?, ?, 'regular', 'https://meet.example.com/r', ?)",
                (h.a_iso(h.ahora_utc() + timedelta(hours=20)), h.a_iso(h.ahora_utc() + timedelta(hours=21)),
                 h.a_iso(h.ahora_utc())))
enviar_recordatorios()
assert sql("SELECT COUNT(*) AS n FROM outbox")[0]["n"] >= 1
assert sql("SELECT COUNT(*) AS n FROM events WHERE tipo = 'recordatorio_enviado'")[0]["n"] >= 1
assert enviar_recordatorios() == [], "no se repiten"
print("13. Recordatorios: OK")

# 14. Escalamiento y contacto inyectado por el servidor
r = json.loads(h.ejecutar("escalar_a_humano", json.dumps({"motivo": "necesidades_especiales", "resumen": "TDAH", "contacto": "otro"}), "t-1"))
assert r["ok"] and sql("SELECT contacto FROM escalations")[-1]["contacto"] == "t-1"
assert json.loads(h.ejecutar("no_existe", "{}", "t-1"))["ok"] is False
print("14. Escalamiento y contacto inyectado: OK")

# 15. Mensajes de cierre
assert _es_cierre("Gracias!", []) == "Con gusto."
assert _es_cierre("Ok", [{"role": "assistant", "content": "Queda agendada la sesion."}]) == ""
assert _es_cierre("ok", [{"role": "assistant", "content": "Desea cancelar sin devolucion?"}]) is None
assert _es_cierre("Quiero agendar", []) is None
print("15. Mensajes de cierre: OK")


# ---------------------------------------------------------------- casos de prueba actualizados
# 16. Caso 1: lead que desaparece. Un seguimiento a las 24 h, lead frio a las 72 h, sin mas mensajes
_marcar("lead-1", "cliente")
_marcar("lead-1", "bot")
assert all(x[0] != "lead-1" for x in enviar_seguimientos(0))
assert enviar_seguimientos(25) == [("lead-1", "seguimiento")]
assert enviar_seguimientos(26) == [], "un solo seguimiento"
assert enviar_seguimientos(73) == [("lead-1", "lead_frio")]
assert enviar_seguimientos(200) == [], "ningun mensaje despues de lead frio"
assert len(sql("SELECT * FROM outbox WHERE contacto = 'lead-1'")) == 1
assert sql("SELECT estado FROM contactos WHERE contacto = 'lead-1'")[0]["estado"] == "lead_frio"
_marcar("lead-1", "cliente")  # si vuelve a escribir, se reabre
assert sql("SELECT estado, seguimiento_enviado FROM contactos WHERE contacto = 'lead-1'")[0]["estado"] == "abierto"
# quien ya tiene sesiones agendadas no recibe seguimiento de lead
_marcar("t-1", "cliente"); _marcar("t-1", "bot")
assert all(x[0] != "t-1" for x in enviar_seguimientos(30))
# pedir hablar con alguien: cola de ventas para un interesado, coordinacion para un cliente activo
r = h.escalar_a_humano("lead-2", "hablar_con_persona", "Quiere hablar con alguien")
assert r["cola"] == "ventas"
assert h.escalar_a_humano("787-555-0101", "hablar_con_persona", "Consulta")["cola"] == "coordinacion"
assert h.zona_por_telefono("787-555-0101") == h.PR and h.zona_por_telefono("+1 (305) 555-0101") is None
print("16. Caso 1, seguimiento y lead frio: OK")

# 17. Caso 2: emoji no confirma; reprogramacion pendiente avisa a las 24 h
assert _solo_simbolos("\U0001F44D") and not _solo_simbolos("ok")
registrar("t-8", nombre_estudiante="Eva")
b = h.agendar_sesion("t-8", tutor_id=1, inicio_utc=proximo(2, time(19, 30)), **datos_agenda(estudiante="Eva"))
assert b["ok"]
assert h.agendar_sesion("t-8", tutor_id=1, inicio_utc=proximo(3, time(19, 30)),
                        **datos_agenda(estudiante="Eva", confirmacion_explicita=False))["ok"] is False
assert h.solicitar_reprogramacion("t-8", b["sesion_id"])["ok"]
assert "reprogramacion pendiente" in h.ficha_texto("t-8")
assert h.reagendar_sesion("t-8", b["sesion_id"], proximo(3, time(19, 30)))["ok"] is False  # solo emoji: no hay confirmacion
assert revisar_reprogramaciones(1) == []
assert revisar_reprogramaciones(25) == [b["sesion_id"]]
assert revisar_reprogramaciones(26) == [], "una sola alerta"
assert sql("SELECT motivo FROM escalations WHERE contacto = 't-8'")[-1]["motivo"] == "reprogramacion_sin_confirmar"
registrar("t-9", nombre_estudiante="Iris")
c = h.agendar_sesion("t-9", tutor_id=1, inicio_utc=proximo(2, time(20, 30)), **datos_agenda(estudiante="Iris"))
h.solicitar_reprogramacion("t-9", c["sesion_id"])
assert h.reagendar_sesion("t-9", c["sesion_id"], proximo(3, time(20, 30)), True)["ok"]
assert sql("SELECT pendiente_reprogramar FROM sessions WHERE id = ?", (c["sesion_id"],))[0]["pendiente_reprogramar"] == 0
print("17. Caso 2, emoji y reprogramacion pendiente: OK")

# 18. Caso 3: una factura por sesion, historial, fallo del sistema
registrar("t-10", nombre_estudiante="Noa")
with db.conectar() as con:
    fam_id = con.execute("SELECT id FROM families WHERE contacto = 't-10'").fetchone()[0]
    st_id = con.execute("SELECT id FROM students WHERE family_id = ?", (fam_id,)).fetchone()[0]
    inicio_hoy = h.ahora_utc()
    cur = con.execute("INSERT INTO sessions (student_id, tutor_id, inicio_utc, fin_utc, tipo, enlace, creada_utc) "
                      "VALUES (?, 1, ?, ?, 'regular', 'https://meet.example.com/f', ?)",
                      (st_id, h.a_iso(inicio_hoy), h.a_iso(inicio_hoy + timedelta(hours=1)), h.a_iso(h.ahora_utc())))
    sesion_hoy = cur.lastrowid
f1 = h.generar_factura("t-10")
assert f1["ok"] and f1["reenvio"] is False and f1["monto_usd"] == 55 and f1["numero"].startswith("F-")
f2 = h.generar_factura("t-10")
assert f2["ok"] and f2["reenvio"] is True and f2["numero"] == f1["numero"]
assert len(sql("SELECT * FROM invoices WHERE session_id = ?", (sesion_hoy,))) == 1
assert h.consultar_historial("t-10")["sesiones"][0]["factura"] == f1["numero"]
assert h.generar_factura("t-10", sesion_id=sesion_hoy)["reenvio"] is True
assert h.generar_factura("t-1")["ok"] is False  # sin sesion hoy pide aclarar
original = h.sistema_facturacion_generar
def roto(*a):
    raise RuntimeError("sistema caido")
h.sistema_facturacion_generar = roto
registrar("t-11", nombre_estudiante="Leo")
with db.conectar() as con:
    fam_id = con.execute("SELECT id FROM families WHERE contacto = 't-11'").fetchone()[0]
    st_id = con.execute("SELECT id FROM students WHERE family_id = ?", (fam_id,)).fetchone()[0]
    con.execute("INSERT INTO sessions (student_id, tutor_id, inicio_utc, fin_utc, tipo, enlace, creada_utc) "
                "VALUES (?, 1, ?, ?, 'regular', 'https://meet.example.com/g', ?)",
                (st_id, h.a_iso(inicio_hoy), h.a_iso(inicio_hoy + timedelta(hours=1)), h.a_iso(h.ahora_utc())))
r = h.generar_factura("t-11")
assert r["ok"] is False and r["requiere_humano"] and "24 horas" in r["error"]
h.sistema_facturacion_generar = original
print("18. Caso 3, facturas: OK")

# 19. Caso 4: enlace de hoy, dos intentos y luego escalar avisando al tutor; identidad no coincide
registrar("t-12", nombre_estudiante="Dan")
with db.conectar() as con:
    fam_id = con.execute("SELECT id FROM families WHERE contacto = 't-12'").fetchone()[0]
    st_id = con.execute("SELECT id FROM students WHERE family_id = ?", (fam_id,)).fetchone()[0]
    ini = h.ahora_utc() + timedelta(minutes=1)
    cur = con.execute("INSERT INTO sessions (student_id, tutor_id, inicio_utc, fin_utc, tipo, enlace, creada_utc) "
                      "VALUES (?, 1, ?, ?, 'regular', 'https://meet.example.com/h', ?)",
                      (st_id, h.a_iso(ini), h.a_iso(ini + timedelta(hours=1)), h.a_iso(h.ahora_utc())))
    sid_h = cur.lastrowid
e1 = h.reenviar_enlace("t-12", sid_h)
assert e1["ok"] and e1["intento"] == 1 and any("Unirse" in i for i in e1["instrucciones"])
assert h.reenviar_enlace("t-12", sid_h)["intento"] == 2
e3 = h.reenviar_enlace("t-12", sid_h)
assert e3["ok"] is False and e3["requiere_humano"] and e3["tutor_avisado"]
assert len(sql("SELECT * FROM outbox WHERE contacto = 'tutor-laura'")) == 1
assert len(sql("SELECT * FROM events WHERE tipo = 'enlace_reenviado' AND session_id = ?", (sid_h,))) == 2
r = h.reenviar_enlace("t-12", sid_h, persona_coincide_con_alumno=False)
assert r["ok"] is False and r["acceso_denegado"]
assert h.reenviar_enlace("otro-numero", sid_h)["ok"] is False  # solo la familia dueña de la sesion
lejana = h.agendar_sesion("t-1", tutor_id=1, inicio_utc=proximo(3, time(21, 30), minimo_dias=6), **datos_agenda())
assert h.reenviar_enlace("t-1", lejana["sesion_id"]).get("no_es_hoy") is True
print("19. Caso 4, enlace y acceso: OK")

# 20. Caso 5: dos zonas, mismo tutor, sin doble reserva
registrar("a-1", pais="Estados Unidos", lugar="hora NY", nombre_estudiante="Ana A")
registrar("b-1", pais="Puerto Rico", nombre_estudiante="Beto B")
ma = h.buscar_horarios("a-1", inicio, fin, tutor_nombre="Laura", materia="algebra", idioma="espanol", nivel="superior")
mb = h.buscar_horarios("b-1", inicio, fin, tutor_nombre="laura", materia="algebra", idioma="espanol", nivel="superior")
assert ma["zona_horaria"] == h.NY and mb["zona_horaria"] == h.PR
objetivo = ma["horarios"][0]
hora_ny = h.de_iso(objetivo["inicio_utc"]).astimezone(h.ZoneInfo(h.NY)).hour
hora_pr = h.de_iso(objetivo["inicio_utc"]).astimezone(h.ZoneInfo(h.PR)).hour
assert hora_ny - hora_pr in (-1, 0)  # NY va 1 h detras de PR en invierno
r = h.agendar_sesion("a-1", tutor_id=1, inicio_utc=objetivo["inicio_utc"], **datos_agenda(estudiante="Ana A"))
assert r["ok"]
mb2 = h.buscar_horarios("b-1", inicio, fin, tutor_nombre="Laura", materia="algebra", idioma="espanol", nivel="superior")
assert objetivo["inicio_utc"] not in [x["inicio_utc"] for x in mb2["horarios"]], "el bloque reservado no se ofrece"
assert all(h.PR in x["hora_cliente"] for x in mb2["horarios"])
assert h.agendar_sesion("b-1", tutor_id=1, inicio_utc=objetivo["inicio_utc"], **datos_agenda(estudiante="Beto B"))["ok"] is False
assert h.buscar_horarios("b-1", inicio, fin, tutor_nombre="Zoila")["ok"] is False
# sin horarios con ese tutor: alternativas y aviso a una persona
h.ocupado_en_calendario_externo = lambda tid, i, f: tid == 1  # el calendario de Laura esta lleno
lleno = h.buscar_horarios("b-1", inicio, fin, tutor_nombre="Laura", nivel="superior")
assert lleno["sin_horarios_con_ese_tutor"] is True and lleno["horarios"] == []
assert {x["tutor"] for x in lleno["alternativas_otros_tutores"]} == {"Andres"}
assert sql("SELECT motivo FROM escalations WHERE contacto = 'b-1'")[-1]["motivo"] == "sin_cupo"
h.ocupado_en_calendario_externo = lambda tid, i, f: False
print("20. Caso 5, zonas y doble reserva: OK")

# 21. Caso 6: queja o cambio de tutor queda en la ficha del alumno y se escala
registrar("t-13", nombre_estudiante="Mia")
r = h.escalar_a_humano("t-13", "cambio_tutor", "La familia siente que no hay avance y pide cambiar de tutor", estudiante="Mia")
assert r["cola"] == "coordinacion" and r["ok"]
assert "no hay avance" in sql("SELECT notas FROM students WHERE nombre = 'Mia'")[0]["notas"]
h.escalar_a_humano("t-13", "queja", "Vuelve molesta", prioridad="inmediata")
assert sql("SELECT prioridad FROM escalations WHERE contacto = 't-13'")[-1]["prioridad"] == "inmediata"
print("21. Caso 6, queja registrada: OK")

print("\nTodas las pruebas pasaron.")