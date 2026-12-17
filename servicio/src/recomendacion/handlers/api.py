import os

from mangum import Mangum
from sst import Resource

from recomendacion.arranque import crear_app_desde_entorno

# Clave vacía: sin IA, siempre el respaldo con plantillas.
_api_key = Resource.GeminiApiKey.value.strip()

# API Gateway HTTP API (payload 2.0): Mangum entrega el evento y el contexto de Lambda en el `scope` ASGI.
handler = Mangum(crear_app_desde_entorno(os.environ, _api_key), lifespan="off")
