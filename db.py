"""Base de datos SQLite: esquema y datos de ejemplo (ficticios)."""
import sqlite3
from pathlib import Path

RUTA_DB = Path(__file__).with_name("agenda.db")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS tutors (
    id        INTEGER PRIMARY KEY,
    nombre    TEXT NOT NULL,
    materias  TEXT NOT NULL,
    idiomas   TEXT NOT NULL DEFAULT 'espanol',
    niveles   TEXT NOT NULL DEFAULT 'superior',
    contacto  TEXT NOT NULL DEFAULT ''   -- donde se avisa al tutor (ficticio en el simulador)
);
-- Bloques semanales de cada tutor, en hora de Puerto Rico (UTC-4 todo el ano).
-- dia_semana: 0 = lunes ... 6 = domingo
CREATE TABLE IF NOT EXISTS availability (
    id          INTEGER PRIMARY KEY,
    tutor_id    INTEGER NOT NULL REFERENCES tutors(id),
    dia_semana  INTEGER NOT NULL,
    hora_inicio TEXT NOT NULL,
    hora_fin    TEXT NOT NULL,
    zona        TEXT NOT NULL DEFAULT 'America/Puerto_Rico'
);
-- Una ficha por familia (un contacto = una familia). Guarda la zona horaria de la conversacion.
CREATE TABLE IF NOT EXISTS families (
    id                    INTEGER PRIMARY KEY,
    contacto              TEXT NOT NULL UNIQUE,
    acudiente             TEXT NOT NULL DEFAULT '',
    rol                   TEXT NOT NULL DEFAULT '',
    tratamiento           TEXT NOT NULL DEFAULT '',
    pais                  TEXT NOT NULL DEFAULT '',
    zona_horaria          TEXT NOT NULL DEFAULT '',
    correo                TEXT NOT NULL DEFAULT '',
    modalidad             TEXT NOT NULL DEFAULT 'virtual',
    etapa                 TEXT NOT NULL DEFAULT 'interesado',
    pagos_pendientes_usd  REAL NOT NULL DEFAULT 0,
    creada_utc            TEXT NOT NULL
);
-- Una ficha por alumno; una familia puede tener varios alumnos.
CREATE TABLE IF NOT EXISTS students (
    id                INTEGER PRIMARY KEY,
    family_id         INTEGER NOT NULL REFERENCES families(id),
    nombre            TEXT NOT NULL,
    edad              INTEGER,
    grado             TEXT NOT NULL DEFAULT '',
    correo_estudiante TEXT NOT NULL DEFAULT '',
    materia           TEXT NOT NULL DEFAULT '',
    idioma            TEXT NOT NULL DEFAULT '',
    nivel             TEXT NOT NULL DEFAULT '',
    proceso           TEXT NOT NULL DEFAULT '',
    tutor_id          INTEGER REFERENCES tutors(id),
    notas             TEXT NOT NULL DEFAULT ''   -- quejas y observaciones para el equipo
);
-- estado: agendada, cancelada o cancelada_tarde (cancelada con menos de 24 h, sin devolucion)
CREATE TABLE IF NOT EXISTS sessions (
    id                   INTEGER PRIMARY KEY,
    student_id           INTEGER NOT NULL REFERENCES students(id),
    tutor_id             INTEGER NOT NULL REFERENCES tutors(id),
    inicio_utc           TEXT NOT NULL,
    fin_utc              TEXT NOT NULL,
    tipo                 TEXT NOT NULL,
    estado               TEXT NOT NULL DEFAULT 'agendada',
    enlace               TEXT NOT NULL,
    tema                 TEXT NOT NULL DEFAULT '',
    material             TEXT NOT NULL DEFAULT '',
    reagendada_veces     INTEGER NOT NULL DEFAULT 0,
    pendiente_reprogramar INTEGER NOT NULL DEFAULT 0,  -- 0 no, 1 esperando fecha del cliente, 2 alerta enviada
    reprogramar_desde    TEXT NOT NULL DEFAULT '',
    recordatorio_enviado INTEGER NOT NULL DEFAULT 0,
    creada_utc           TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS escalations (
    id         INTEGER PRIMARY KEY,
    contacto   TEXT NOT NULL,
    motivo     TEXT NOT NULL,
    resumen    TEXT NOT NULL,
    estado     TEXT NOT NULL DEFAULT 'abierto',
    cola       TEXT NOT NULL DEFAULT 'coordinacion',  -- coordinacion o ventas
    prioridad  TEXT NOT NULL DEFAULT 'normal',        -- normal o inmediata
    creada_utc TEXT NOT NULL
);
-- Seguimiento de cada conversacion: sirve para el seguimiento de 24 h y el cierre como lead frio a las 72 h.
CREATE TABLE IF NOT EXISTS contactos (
    contacto             TEXT PRIMARY KEY,
    ultimo_cliente_utc   TEXT NOT NULL DEFAULT '',
    ultimo_bot_utc       TEXT NOT NULL DEFAULT '',
    seguimiento_enviado  INTEGER NOT NULL DEFAULT 0,
    estado               TEXT NOT NULL DEFAULT 'abierto'  -- abierto o lead_frio
);
-- Facturas (ficticias en el simulador): una por sesion.
CREATE TABLE IF NOT EXISTS invoices (
    id         INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL UNIQUE REFERENCES sessions(id),
    contacto   TEXT NOT NULL,
    numero     TEXT NOT NULL,
    monto_usd  REAL NOT NULL,
    enlace     TEXT NOT NULL,
    creada_utc TEXT NOT NULL
);
-- Eventos del sistema (enlaces, agendamientos, cambios): no son texto de la conversacion.
CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY,
    contacto   TEXT NOT NULL,
    tipo       TEXT NOT NULL,
    session_id INTEGER,
    detalle    TEXT NOT NULL DEFAULT '',
    creado_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
    id         INTEGER PRIMARY KEY,
    contacto   TEXT NOT NULL,
    texto      TEXT NOT NULL,
    creado_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS conversations (
    contacto  TEXT PRIMARY KEY,
    historial TEXT NOT NULL
);
"""


def conectar():
    con = sqlite3.connect(RUTA_DB)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def inicializar():
    with conectar() as con:
        con.executescript(ESQUEMA)
        if con.execute("SELECT COUNT(*) FROM tutors").fetchone()[0]:
            return
        # Datos ficticios. Ningun nombre, correo ni telefono es real.
        # niveles: primaria (1 a 5), intermedia (6 a 8), superior (9 a 12), universitario
        con.executemany("INSERT INTO tutors (id, nombre, materias, idiomas, niveles, contacto) VALUES (?, ?, ?, ?, ?, ?)", [
            (1, "Laura", "Matematicas, Algebra, Fisica", "espanol, ingles", "intermedia, superior", "tutor-laura"),
            (2, "Andres", "Matematicas, Algebra, SAT", "espanol", "superior, universitario", "tutor-andres"),
        ])
        disp = []
        for dia in range(5):  # Laura: entre semana de 9 a. m. a 11 p. m.
            disp.append((1, dia, "09:00", "23:00"))
        for dia in (0, 2, 4):  # Andres: lunes, miercoles y viernes por la tarde
            disp.append((2, dia, "15:30", "19:30"))
        disp.append((2, 5, "08:00", "17:00"))  # Andres: sabados de 8 a. m. a 5 p. m.
        con.executemany(
            "INSERT INTO availability (tutor_id, dia_semana, hora_inicio, hora_fin) VALUES (?, ?, ?, ?)", disp)
        con.execute(
            """INSERT INTO families (id, contacto, acudiente, rol, tratamiento, pais, zona_horaria, correo,
                                     modalidad, etapa, creada_utc)
               VALUES (1, '787-555-0101', 'Rivera', 'madre', 'Sra.', 'Puerto Rico', 'America/Puerto_Rico',
                       'familia.rivera@example.com', 'virtual', 'activo', '2026-01-01T00:00:00Z')""")
        con.execute(
            """INSERT INTO students (family_id, nombre, edad, grado, correo_estudiante, materia, idioma, nivel,
                                     proceso, tutor_id)
               VALUES (1, 'Sofia', 15, '10', 'sofia.rivera@example.com', 'algebra', 'espanol', 'superior',
                       'en_proceso', 2)""")


if __name__ == "__main__":
    inicializar()
    print(f"Base lista en {RUTA_DB}")