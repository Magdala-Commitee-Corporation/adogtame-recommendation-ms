import os

from recomendacion.arranque import crear_consumidor_desde_entorno

# Consume `CuentaEliminada` del tema de Auth (adog_MS.md §6.5).
handler = crear_consumidor_desde_entorno(os.environ)
