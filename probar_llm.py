"""Diagnostico: una sola llamada al modelo configurado en .env, mostrando la respuesta completa."""
import json
import os
import urllib.error
import urllib.request

from dotenv import load_dotenv

load_dotenv()
url = os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions"
datos = json.dumps({"model": os.environ["LLM_MODEL"],
                    "messages": [{"role": "user", "content": "Responde solo: ok"}]}).encode()
req = urllib.request.Request(url, data=datos, headers={
    "Authorization": "Bearer " + os.environ["LLM_API_KEY"],
    "Content-Type": "application/json"})
print("Modelo:", os.environ["LLM_MODEL"])
try:
    with urllib.request.urlopen(req, timeout=60) as r:
        print("Estado:", r.status)
        print(r.read().decode()[:1500])
except urllib.error.HTTPError as e:
    print("Estado:", e.code)
    print("Retry-After:", e.headers.get("Retry-After"))
    print(e.read().decode()[:1500])