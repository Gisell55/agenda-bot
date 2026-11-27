"""Proceso programado: recordatorios 24 h antes, seguimiento de leads y reprogramaciones sin confirmar."""
import argparse
import time
from datetime import timedelta

from db import conectar, inicializar
from herramientas import (HORAS_REPROGRAMACION, a_iso, ahora_utc, de_iso, escalar_a_humano,
                          formato_local)


def enviar_recordatorios(desplazamiento_horas=0):
    """Busca sesiones que empiezan en las proximas 24 h sin recordatorio y lo 'envia' (outbox)."""
    ahora = ahora_utc() + timedelta(hours=desplazamiento_horas)
    enviados = []
    with conectar() as con:
        filas = con.execute(
            """SELECT s.*, t.nombre AS tutor, st.nombre AS estudiante, f.contacto, f.zona_horaria
               FROM sessions s JOIN tutors t ON t.id = s.tutor_id JOIN students st ON st.id = s.student_id
                    JOIN families f ON f.id = st.family_id
               WHERE s.estado = 'agendada' AND s.recordatorio_enviado = 0
                 AND s.inicio_utc > ? AND s.inicio_utc <= ?""",
            (a_iso(ahora), a_iso(ahora + timedelta(hours=24)))).fetchall()
        for s in filas:
            zona = s["zona_horaria"] or "America/Puerto_Rico"
            texto = (f"Saludos. Le recordamos la tutoria de {s['estudiante']} con {s['tutor']} el "
                     f"{formato_local(de_iso(s['inicio_utc']), zona)}. "
                     f"Enlace: {s['enlace']}. Si necesita cambiarla, responda a este mensaje.")
            con.execute("INSERT INTO outbox (contacto, texto, creado_utc) VALUES (?, ?, ?)",
                        (s["contacto"], texto, a_iso(ahora_utc())))
            con.execute("UPDATE sessions SET recordatorio_enviado = 1 WHERE id = ?", (s["id"],))
            con.execute("INSERT INTO events (contacto, tipo, session_id, detalle, creado_utc) VALUES (?, ?, ?, ?, ?)",
                        (s["contacto"], "recordatorio_enviado", s["id"], "", a_iso(ahora_utc())))
            enviados.append((s["contacto"], texto))
            print(f"[RECORDATORIO] {s['contacto']}: {texto}")
    return enviados


def enviar_seguimientos(desplazamiento_horas=0):
    """Lead que no responde: un solo seguimiento a las 24 h y, a las 72 h, se marca lead frio sin mas mensajes."""
    ahora = ahora_utc() + timedelta(hours=desplazamiento_horas)
    hechos = []
    with conectar() as con:
        filas = con.execute("SELECT * FROM contactos WHERE estado = 'abierto' AND ultimo_bot_utc != '' "
                            "AND ultimo_bot_utc >= ultimo_cliente_utc").fetchall()
        for c in filas:
            contacto = c["contacto"]
            # solo leads: sin sesiones agendadas y sin un caso abierto con una persona
            agendadas = con.execute(
                """SELECT COUNT(*) FROM sessions s JOIN students st ON st.id = s.student_id
                   JOIN families f ON f.id = st.family_id WHERE f.contacto = ? AND s.estado = 'agendada'""",
                (contacto,)).fetchone()[0]
            abiertos = con.execute("SELECT COUNT(*) FROM escalations WHERE contacto = ? AND estado = 'abierto'",
                                   (contacto,)).fetchone()[0]
            if agendadas or abiertos:
                continue
            espera = ahora - de_iso(c["ultimo_bot_utc"])
            if c["seguimiento_enviado"] == 0 and espera >= timedelta(hours=24):
                texto = ("Saludos. Le escribo para saber si pudo revisar la informacion sobre las tutorias. "
                         "Si desea, le comparto horarios para la primera sesion.")
                con.execute("INSERT INTO outbox (contacto, texto, creado_utc) VALUES (?, ?, ?)",
                            (contacto, texto, a_iso(ahora_utc())))
                con.execute("UPDATE contactos SET seguimiento_enviado = 1 WHERE contacto = ?", (contacto,))
                con.execute("INSERT INTO events (contacto, tipo, detalle, creado_utc) VALUES (?, 'seguimiento_enviado', '', ?)",
                            (contacto, a_iso(ahora_utc())))
                hechos.append((contacto, "seguimiento"))
                print(f"[SEGUIMIENTO] {contacto}: {texto}")
            elif c["seguimiento_enviado"] == 1 and espera >= timedelta(hours=72):
                con.execute("UPDATE contactos SET estado = 'lead_frio' WHERE contacto = ?", (contacto,))
                con.execute("UPDATE families SET etapa = 'lead_frio' WHERE contacto = ? AND etapa = 'interesado'",
                            (contacto,))
                con.execute("INSERT INTO events (contacto, tipo, detalle, creado_utc) VALUES (?, 'lead_frio', '', ?)",
                            (contacto, a_iso(ahora_utc())))
                hechos.append((contacto, "lead_frio"))
                print(f"[LEAD FRIO] {contacto}: conversacion cerrada sin mas mensajes")
    return hechos


def revisar_reprogramaciones(desplazamiento_horas=0):
    """Reprogramacion sin fecha confirmada tras 24 h: queda pendiente de reprogramar y se avisa a una persona."""
    ahora = ahora_utc() + timedelta(hours=desplazamiento_horas)
    with conectar() as con:
        filas = con.execute(
            """SELECT s.id, s.reprogramar_desde, f.contacto, st.nombre AS estudiante FROM sessions s
               JOIN students st ON st.id = s.student_id JOIN families f ON f.id = st.family_id
               WHERE s.pendiente_reprogramar = 1 AND s.estado = 'agendada'""").fetchall()
        vencidas = [r for r in filas
                    if ahora - de_iso(r["reprogramar_desde"]) >= timedelta(hours=HORAS_REPROGRAMACION)]
        for r in vencidas:
            con.execute("UPDATE sessions SET pendiente_reprogramar = 2 WHERE id = ?", (r["id"],))
    for r in vencidas:  # fuera del bloque anterior para no bloquear la base
        escalar_a_humano(r["contacto"], "reprogramacion_sin_confirmar",
                         f"Sesion {r['id']} de {r['estudiante']}: pendiente de reprogramar, sin fecha confirmada en 24 h.",
                         prioridad="normal")
    return [r["id"] for r in vencidas]


def ejecutar_todo(desplazamiento_horas=0):
    enviar_recordatorios(desplazamiento_horas)
    enviar_seguimientos(desplazamiento_horas)
    revisar_reprogramaciones(desplazamiento_horas)


def bucle(intervalo_seg=60):
    while True:
        ejecutar_todo()
        time.sleep(intervalo_seg)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--simular-horas", type=float, default=0,
                   help="Adelanta el reloj N horas para probar sin esperar")
    inicializar()
    horas = p.parse_args().simular_horas
    ejecutar_todo(horas)
    print("Proceso terminado.")