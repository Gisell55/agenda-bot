"""Reproduce conversaciones tipicas (anonimizadas) de los chats reales y verifica la base.
Necesita el LLM configurado en .env. Cada escenario es (contacto, mensajes del cliente)."""
import sys
from datetime import timedelta

from agente import reiniciar, responder
from app import admin
from db import conectar, inicializar
from herramientas import a_iso, ahora_utc

sys.stdout.reconfigure(encoding="utf-8")  # para poder imprimir emojis en la terminal de Windows

ESCENARIOS = {
    "1. Referido que pide informacion (luego desaparece)": ("787-555-0301", [
        "Hola, estoy interesada en tutorías de matemáticas para mi hijo de 12 años. Me recomendaron buscar alguien que le ayude paso a paso, está bastante atrasado.",
        "Estamos en Puerto Rico, soy la mamá y me llamo Carmen Lopez. Mi hijo se llama Mateo, es virtual, matematicas, primera vez. Mi correo es familia.lopez@example.com",
    ]),
    "1b. Pide hablar con alguien (cola de ventas)": ("787-555-0302", [
        "Buenas, quisiera saber de las clases, pero prefiero hablar con una persona por favor.",
    ]),
    "2. Reprogramacion con emoji": ("787-555-0101", [
        "Necesito cambiar la clase de esta semana, no puedo ese día.",
        "\U0001F44D",
        "Si, ese horario me funciona",
    ]),
    "3. Factura despues de la clase": ("787-555-0101", [
        "Me puede enviar la factura para realizar el pago de la clase de hoy?",
    ]),
    "4. Enlace que no deja entrar": ("787-555-0101", [
        "Hola, le envié el enlace a mi hijo pero no lo deja entrar. Está con su abuelo y no lo entiende bien.",
        "Sigue sin abrir",
        "Sigue igual",
    ]),
    "5. Tutor por nombre en otra zona": ("305-555-0303", [
        "Saludos, soy el papá de Valeria, estamos en Florida, hora FL. Soy Luis Perez, correo familia.perez@example.com. Ella tiene 16 años, virtual, fisica, primera vez, 11 grado, correo valeria.perez@example.com.",
        "Quiero tutorías con Laura los martes a las 5 pm, en inglés, tema cinemática.",
    ]),
    "6. Queja por el avance": ("787-555-0101", [
        "Sinceramente no siento que mi hija esté avanzando con este tutor. ¿Podemos cambiarlo?",
        "Es que ya llevo semanas así y nadie me responde, estoy muy molesta",
    ]),
}


def preparar():
    """Crea dos sesiones de ejemplo para la familia Rivera: una dentro de 3 dias y otra que empieza ahora."""
    with conectar() as con:
        if con.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]:
            return
        for inicio in (ahora_utc() + timedelta(days=3), ahora_utc()):
            cur = con.execute(
                "INSERT INTO sessions (student_id, tutor_id, inicio_utc, fin_utc, tipo, enlace, tema, creada_utc) "
                "VALUES (1, 2, ?, ?, 'regular', '', 'funciones', ?)",
                (a_iso(inicio), a_iso(inicio + timedelta(hours=1)), a_iso(ahora_utc())))
            con.execute("UPDATE sessions SET enlace = ? WHERE id = ?",
                        (f"https://meet.example.com/jcc-{cur.lastrowid:05d}", cur.lastrowid))


if __name__ == "__main__":
    inicializar()
    preparar()
    for nombre, (contacto, turnos) in ESCENARIOS.items():
        reiniciar(contacto)
        print(f"\n===== {nombre} ({contacto}) =====")
        for texto in turnos:
            print(f"CLIENTE: {texto}")
            print(f"BOT:     {responder(contacto, texto) or '(sin respuesta)'}\n")
    datos = admin()
    print("\n===== VERIFICACION EN LA BASE =====")
    for s in datos["sesiones"]:
        print(f"Sesion {s['id']}: {s['estudiante']} con {s['tutor']} {s['inicio_utc']} "
              f"{s['tipo']} {s['estado']} reagendada {s['reagendada_veces']} veces")
    for c in datos["escalamientos"]:
        print(f"Escalamiento {c['id']}: {c['contacto']} {c['motivo']} cola {c['cola']} {c['prioridad']} | {c['resumen']}")
    for f in datos["facturas"]:
        print(f"Factura {f['numero']}: sesion {f['session_id']} {f['monto_usd']} USD")
    for a in datos["alumnos"]:
        if a["notas"]:
            print(f"Notas de {a['nombre']}: {a['notas']}")
    for e in datos["eventos"][:15]:
        print(f"Evento {e['tipo']}: {e['contacto']} {e['detalle']}")