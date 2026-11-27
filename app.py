"""Backend FastAPI: un solo endpoint de mensajes + simulador web de chat."""
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

import agente
from db import conectar, inicializar
from recordatorios import bucle


@asynccontextmanager
async def lifespan(app):
    inicializar()
    threading.Thread(target=bucle, args=(60,), daemon=True).start()  # recordatorios cada minuto
    yield


app = FastAPI(title="Agenda Javier Cruz & Co", lifespan=lifespan)


class Mensaje(BaseModel):
    contacto: str  # en WhatsApp/Twilio seria el numero del remitente
    texto: str


@app.post("/mensajes")
def recibir_mensaje(m: Mensaje):
    return {"respuesta": agente.responder(m.contacto.strip(), m.texto.strip())}


@app.post("/reiniciar/{contacto}")
def reiniciar(contacto: str):
    agente.reiniciar(contacto)
    return {"ok": True}


@app.get("/bandeja/{contacto}")
def bandeja(contacto: str):
    with conectar() as con:
        filas = con.execute("SELECT texto, creado_utc FROM outbox WHERE contacto = ? ORDER BY id",
                            (contacto,)).fetchall()
    return [dict(f) for f in filas]


@app.get("/admin")
def admin():
    with conectar() as con:
        sesiones = con.execute(
            """SELECT s.id, st.nombre AS estudiante, f.contacto, t.nombre AS tutor, s.inicio_utc,
                      s.tipo, s.estado, s.reagendada_veces, s.enlace, s.recordatorio_enviado
               FROM sessions s JOIN students st ON st.id = s.student_id JOIN families f ON f.id = st.family_id
                    JOIN tutors t ON t.id = s.tutor_id
               ORDER BY s.inicio_utc""").fetchall()
        familias = con.execute("SELECT * FROM families ORDER BY id").fetchall()
        alumnos = con.execute("SELECT * FROM students ORDER BY id").fetchall()
        casos = con.execute("SELECT * FROM escalations ORDER BY id").fetchall()
        eventos = con.execute("SELECT * FROM events ORDER BY id DESC LIMIT 50").fetchall()
        contactos = con.execute("SELECT * FROM contactos ORDER BY contacto").fetchall()
        facturas = con.execute("SELECT * FROM invoices ORDER BY id").fetchall()
    return {"familias": [dict(x) for x in familias], "alumnos": [dict(x) for x in alumnos],
            "sesiones": [dict(s) for s in sesiones], "escalamientos": [dict(c) for c in casos],
            "eventos": [dict(e) for e in eventos], "contactos": [dict(x) for x in contactos],
            "facturas": [dict(x) for x in facturas]}

@app.get("/", response_class=HTMLResponse)
def simulador():
    return PAGINA


PAGINA = """«!doctype html»«html lang="es"»«head»«meta charset="utf-8"»
«meta name="viewport" content="width=device-width,initial-scale=1"»«title»Simulador de agenda«/title»
«style»
 body{font-family:system-ui,sans-serif;background:#ece5dd;margin:0;display:flex;justify-content:center}
 .app{width:100%;max-width:520px;height:100vh;display:flex;flex-direction:column;background:#efeae2}
 header{background:#075e54;color:#fff;padding:10px 14px;display:flex;gap:8px;align-items:center}
 header input{flex:1;padding:6px;border-radius:6px;border:0}
 header button{background:#128c7e;color:#fff;border:0;border-radius:6px;padding:6px 10px;cursor:pointer}
 #chat{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:6px}
 .m{max-width:80%;padding:8px 10px;border-radius:8px;white-space:pre-wrap;line-height:1.35}
 .yo{align-self:flex-end;background:#d9fdd3}.bot{align-self:flex-start;background:#fff}
 .rec{align-self:center;background:#fff3c4;font-size:.9em}
 form{display:flex;gap:6px;padding:10px;background:#f0f0f0}
 form input{flex:1;padding:10px;border-radius:20px;border:1px solid #ccc}
 form button{border:0;background:#075e54;color:#fff;border-radius:20px;padding:0 16px}
«/style»«/head»«body»«div class="app"»
«header»«span»Contacto«/span»«input id="contacto" value="787-555-0101"»
«button id="nuevo"»Reiniciar chat«/button»«/header»
«div id="chat"»«/div»
«form id="f"»«input id="t" placeholder="Escribe como si fueras la familia..." autocomplete="off"»
«button»Enviar«/button»«/form»«/div»
«script»
const chat=document.getElementById('chat'),t=document.getElementById('t'),c=document.getElementById('contacto');
let vistos=0;
function add(txt,cls){const d=document.createElement('div');d.className='m '+cls;d.textContent=txt;
 chat.appendChild(d);chat.scrollTop=chat.scrollHeight;}
document.getElementById('f').onsubmit=async e=»{e.preventDefault();const txt=t.value.trim();if(!txt)return;
 add(txt,'yo');t.value='';const r=await fetch('/mensajes',{method:'POST',headers:{'Content-Type':'application/json'},
 body:JSON.stringify({contacto:c.value,texto:txt})});const j=await r.json();if(j.respuesta)add(j.respuesta,'bot');};
document.getElementById('nuevo').onclick=async()=»{await fetch('/reiniciar/'+encodeURIComponent(c.value),{method:'POST'});
 chat.innerHTML='';vistos=0;};
setInterval(async()=»{const r=await fetch('/bandeja/'+encodeURIComponent(c.value));const l=await r.json();
 for(;vistos«l.length;vistos++)add('Recordatorio automatico: '+l[vistos].texto,'rec');},5000);
«/script»«/body»«/html»"""
# Las etiquetas HTML van con « » porque el chat donde te paso el codigo no deja pegarlas; aqui se convierten.
PAGINA = PAGINA.replace("«", "<").replace("»", ">")