# adogtame-recommendation-ms

Microservicio `Recommendation` de Adogtame. Funciones AWS Lambda en Python 3.13 (FastAPI + Mangum) detrás de su propia API HTTP de API Gateway, desplegada con SST v4.

Documentación del servicio: [`adog_MS.md`](https://github.com/Magdala-Commitee-Corporation/adogtame-docs/blob/main/agent/instruments/adog_MS.md).

## Ambientes

| Stage | API directa | Por CloudFront |
|---|---|---|
| `dev` | https://recommendation-api.dev.adogtame.vieerr.xyz | https://dev.adogtame.vieerr.xyz/api/recommendation |
| `prod` | https://recommendation-api.adogtame.vieerr.xyz | https://adogtame.vieerr.xyz/api/recommendation |

La API limita el tráfico a 50 peticiones por segundo con ráfagas de 100 y responde 429 al exceder (RNF-23).

## Endpoints

Sin prefijo (el Router de CloudFront quita `/api/recommendation`). Todas pasan por el autorizador de sesión y exigen un **adoptante** (MIEMBRO, RESCATISTA o ADMINISTRADOR): sin sesión responde 401 y el refugio recibe 403 `SIN_PERMISO` (RN-42). Las rutas no reciben ningún identificador: solo existe el test propio (RN-41, tampoco lo ve el administrador). Los errores usan el contrato `{ codigo, mensaje, detalles? }`.

| Método y ruta | Qué hace |
|---|---|
| `GET /health` | Estado del servicio (pública). |
| `GET /test` | Respuestas guardadas del propio usuario. 404 si aún no hizo el test. |
| `PUT /test` | Guarda o reemplaza el test (204). Cuerpo: `ritmo`, `dedicacion`, `experiencia` (-1, 0, 1), `vivienda` (`departamento`, `casa_sin_patio`, `casa_con_patio`), `horasSolo` (`menos_4`, `entre_4_8`, `mas_8`), `aceptaNecesidades` (booleano) y `comentario` opcional de hasta 150 caracteres (se sanitiza). Falta una respuesta: 400 con «Responde todas las preguntas obligatorias.» |
| `DELETE /test` | Borra el test de forma definitiva (204, RN-53). |
| `GET /recommendations` | Hasta 6 perros con «Por qué encaja» y «Lo que debes saber». Sin test: 404 «Realiza el test para recibir recomendaciones.» Sin candidatos: 200 con lista vacía y `mensaje` (MSG-REC-03). Si `Dogs` no responde: 502/503 `DEPENDENCIA_NO_DISPONIBLE`. |

Respuesta de `GET /recommendations`: `{ recomendaciones: [{ perro: { idPerro, nombre, fechaNacimiento, tamano, sexo, estado, fotoPrincipal }, porQueEncaja, loQueDebesSaber }], fuente: "ia" | "respaldo", mensaje? }`. La lista no se guarda (RN-47) y nunca incluye la afinidad (RN-48).

## Cómo se calcula

1. Lee el test y pide a `Dogs` (`candidatos`, llamada interna) los perros disponibles, no propios y de publicadores activos, con las exclusiones del test.
2. **Exclusiones:** más de 8 horas solo, sin cachorros; no aceptar necesidades especiales, sin esos perros.
3. **Afinidad** (`servicio/src/recomendacion/dominio.py`, pesos ajustables en `PESOS`): `1,0·R·(edad + 0,5·tamaño) + 0,7·D·(necesidades + cuidados + pelaje)/3 + 0,5·E·(necesidades + tamaño)/2 + 0,3·espera + penalización`, con `R` ritmo, `D` dedicación y `E` experiencia. La penalización de vivienda es -1,5 (departamento) o -0,5 (casa sin patio) a los perros grandes. A igual afinidad va primero el publicado hace más tiempo. El comentario no entra en la fórmula.
4. Toma los **20 mejores** y se los envía a Gemini, que elige 6 y redacta los textos (si son 6 o menos, solo redacta).
5. **Validación:** exactamente 6 perros (o todos si eran 6 o menos), solo ids enviados, sin repetidos, textos de 1 a 200 («Por qué encaja») y 1 a 160 («Lo que debes saber») caracteres. Si no, se descarta toda la respuesta.
6. **Respaldo:** si no hay clave, se alcanzó el tope, la IA falla, tarda o responde algo inválido, se muestran los 6 primeros por afinidad con las plantillas de `adog_REC.md` §8 (`fuente: "respaldo"`). El adoptante no ve un error (RNF-11).

Los datos del perro (foto, nombre, edad, tamaño, sexo) salen de `Dogs`; la IA solo devuelve un id y dos textos.

## Servicio de IA (Gemini)

- Adaptador `servicio/src/recomendacion/ia.py`: REST con `urllib`, sin SDK, detrás de la interfaz `ServicioIA` (RNF-13). Modelo `gemini-3.5-flash-lite` (`GEMINI_MODEL` lo cambia): `gemini-2.5-flash` ya está en desuso y la API lo redirige a este modelo; tiene capa gratuita.
- **Plazo:** 20 s como máximo, recortado a lo que le quede a la Lambda menos 2 s; si quedan menos de 3 s ni se llama. Además del tiempo límite de la petición, la respuesta nunca espera más que ese plazo (RNF-02).
- **Privacidad (RNF-09):** solo viajan las respuestas del test y los atributos del perro (edad en grupo, tamaño, pelaje, necesidades sí/no, cuidados al día, días publicado, descripción y características recortadas a 300 caracteres). Nunca nombre, correo, teléfono, ids de usuario o perro (la IA ve ids cortos «1», «2»...) ni ubicación.
- **Instrucciones y datos (RNF-19):** la instrucción es fija y va como `systemInstruction`; el comentario y las descripciones viajan solo dentro de un JSON en el mensaje de usuario, con aviso de que son datos y que se ignore cualquier orden que contengan. Se pide salida JSON con esquema, temperatura 0,3 y máximo 1500 tokens.
- **Costo (RNF-18):** una llamada por consulta, unos 2.300 tokens de entrada (instrucción ~600 + 20 candidatos de ~85) y ~700 de salida: unos USD 0,0026 con precios de pago de `gemini-3.5-flash-lite` (USD 0,30 / 2,50 por millón de tokens); gratis en la capa gratuita. El tope de USD 5 al mes equivale a ~1.900 llamadas; el servicio cuenta las llamadas del mes en DynamoDB (`CUOTA#aaaa-mm`) y pasa al respaldo al llegar a `GEMINI_MAX_CALLS_MONTH` (1.500 por omisión).

### Configurar la clave

```bash
npx sst secret set GeminiApiKey <clave> --stage dev
npx sst deploy --stage dev      # los secretos se leen al desplegar
```

Sin clave (valor vacío) no se llama a la IA y siempre responde el respaldo.

## Datos y eventos

- Tabla DynamoDB `Recommendation` (bajo demanda): un elemento por persona, `PERSONA#<idPersona>` / `TEST`, con las respuestas, `idUsuario` y `actualizadoEn`. Índice global `PorUsuario` (clave `idUsuario`). El contador mensual de la IA vive en la misma tabla (`CUOTA#aaaa-mm` / `IA`).
- Función `Events` suscrita directamente al tema de Auth (SNS → Lambda, reintentos de Lambda y DLQ `EventsDlq` sin consumidor; sin colas ni costo en reposo) con el consumidor `servicio/src/recomendacion/handlers/events.py`. **`CuentaEliminada`** (tema de Auth) solo trae `idUsuario`, por eso el test guarda también `idUsuario` y se busca por `PorUsuario`; se borra definitivamente (RN-53) si se guardó hasta `fechaCambio` (un test creado después de restaurar la cuenta no se borra con un evento tardío). Es idempotente. `CuentaRestaurada` no se consume: el test no se recupera.

## Llamada a Dogs

`servicio/src/recomendacion/arranque.py` usa `ClienteInterno("dogs")` (`interno.py`) con la variable `INTERNAL_FN_DOGS` (SSM `/adogtame/<stage>/dogs/internal-fn`, leída al desplegar). Si `Dogs` aún no está desplegado el despliegue funciona y `GET /recommendations` responde `DEPENDENCIA_NO_DISPONIBLE`; despliega de nuevo este servicio después de `Dogs`. `excluirPublicador` se envía con el `idUsuario` (los publicadores son cuentas). El contrato `candidatos` ya incluye `descripcion`; junto con `caracteristicas` va a la IA como dato.

## Uso

Requiere [uv](https://docs.astral.sh/uv/) (instala Python 3.13 por su cuenta) y Node 24 (SST). El código del servicio es un espacio de trabajo de uv: la raíz tiene las herramientas de desarrollo y el miembro `servicio/` es el paquete `recomendacion`.

```bash
npm install
uv sync --all-packages     # entorno de Python (.venv)
npm test             # pytest, sin AWS ni Docker (almacén, Dogs e IA simulados)
npm run lint         # Ruff
npm run test:coverage  # falla bajo 90 % de cobertura de líneas
docker compose up -d      # DynamoDB Local, para la integración
npm run test:integration  # almacén real contra DynamoDB Local (usa .env.integration.testing)
docker compose down
npm run local        # servicio en local (ver más abajo)
npm run local:conectado
npm run dev          # sst dev en el stage dev
npm run deploy:dev
npm run deploy:prod
```

Los `npm run` llaman a `uv run`; también puedes usar `uv run pytest`, `uv run pytest -m integracion` o `uv run ruff check .` directamente.

Requiere el perfil de AWS `bier-personal` y que `adogtame-auth-ms` esté desplegado (el servicio lee el ARN del autorizador en SSM).

## Ejecución local

`local_run.py` levanta el servicio con uvicorn en `http://localhost:3004` (`PORT` lo cambia), sin AWS, con el almacén real sobre DynamoDB Local (`docker compose up -d`; crea la tabla `recommendation-local` y conserva sus datos). Solo acepta un DynamoDB local (`DYNAMODB_LOCAL`, por omisión `http://localhost:8000`).

```bash
docker compose up -d
npm run local              # aislado: perros de ejemplo (equivale a uv run python local_run.py)
npm run local:conectado    # con los otros tres servicios encendidos y la sesión real (web local)
```

- **Aislado:** la sesión se simula con la cabecera `x-demo-usuario: ana | luis | refugio`; sin ella, visitante. Los candidatos son ocho perros de ejemplo.
- **`--conectado`:** la cookie `adog_sesion` se valida en Auth (`validarSesion`) y los candidatos salen de Dogs (`candidatos`), igual que en AWS, con la llamada interna convertida en `POST /_local/interno` a los puertos de los demás servicios (Auth 3001, Dogs 3002, Requests 3003). El servidor también recibe los eventos en `POST /_local/eventos`. Con `npm run dev:local` de `adogtame-web`, el proxy de Vite envía `/api/recommendation` aquí.
- Sin `GEMINI_API_KEY` responde con las plantillas de respaldo; con ella llama a la IA real (`GEMINI_MODEL` cambia el modelo).

## CI/CD y pruebas

- **Pruebas:** convenciones en [`TESTING.md`](https://github.com/Magdala-Commitee-Corporation/adogtame-shared/blob/dev/TESTING.md). `npm run lint` y `npm test` deben pasar.
- **Lint:** `npm run lint` usa Ruff (`pyproject.toml`: reglas E, F, I, B, UP, SIM y RUF; no reformatea). En `tests/` se permiten líneas largas y algunos caracteres ambiguos.
- **CI** (`.github/workflows/ci.yml`): en cada *pull request* a `dev`, `testing` o `main`, y en cada *push* a `testing`, corre `lint`, pruebas unitarias y de integración (DynamoDB Local) con uv y Python 3.13. En los PR a `testing` o `main` y en los *push* a `testing` exige además cobertura mínima y `pip-audit` sin vulnerabilidades conocidas en las dependencias de producción. El check `CI` resume el resultado. No accede a AWS.
- **CD** (`.github/workflows/cd.yml`): en cada *push* a `dev` o `main` llama a `ci.yml` y, si pasa, despliega.
- **Despliegue a `dev`:** al unir a `dev`, `cd.yml` espera las validaciones y ejecuta `npx sst deploy --stage dev` (con uv instalado, SST empaqueta las funciones Python) con el rol de GitHub OIDC `adogtame-github-deploy-dev` (variable de repositorio `AWS_DEPLOY_ROLE_ARN`). Hay un solo despliegue a la vez por repositorio (`concurrency`).
- **Producción:** el trabajo `deploy-prod` (rama `main`) está **desactivado**: solo corre si la variable `DEPLOY_PROD` vale `true` y existe `AWS_DEPLOY_ROLE_ARN_PROD`.
