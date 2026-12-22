/// <reference path="./.sst/platform/config.d.ts" />

const ROOT_DOMAIN = "vieerr.xyz";
const SERVICE = "recommendation";

// SST copia el miembro del espacio de trabajo sin instalarlo (`uv export --no-emit-project`), así que el paquete
// queda en /var/task/servicio/src. Este PYTHONPATH lo hace importable; /var/runtime es el valor por defecto de Lambda.
const PYTHONPATH = "/var/task/servicio/src:/var/runtime";

export default $config({
  app(input) {
    return {
      name: "adogtame-recommendation",
      removal: input?.stage === "prod" ? "retain" : "remove",
      protect: input?.stage === "prod",
      home: "aws",
      providers: {
        aws: { profile: process.env.CI ? undefined : "bier-personal", region: "us-east-1" },
      },
    };
  },
  async run() {
    const isProd = $app.stage === "prod";
    const base = isProd ? `adogtame.${ROOT_DOMAIN}` : `${$app.stage}.adogtame.${ROOT_DOMAIN}`;

    const api = new sst.aws.ApiGatewayV2("Api", {
      domain: { name: `${SERVICE}-api.${base}`, dns: sst.aws.dns() },
      transform: {
        // RNF-23: 50 requests/s with bursts of 100; API Gateway answers 429 above that.
        stage: (args) => {
          args.defaultRouteSettings = {
            ...args.defaultRouteSettings,
            throttlingRateLimit: 50,
            throttlingBurstLimit: 100,
          };
        },
      },
    });

    // One test per person: PERSONA#<idPersona> / TEST (adog_MS.md §6.2). On-demand, no provisioned capacity.
    // `PorUsuario` lets CuentaEliminada (which only carries idUsuario) find the test; the monthly AI-call
    // counter lives in the same table (CUOTA#<yyyy-mm> / IA) and has no idUsuario, so it is not indexed.
    const table = new sst.aws.Dynamo("Recommendation", {
      fields: { pk: "string", sk: "string", idUsuario: "string" },
      primaryIndex: { hashKey: "pk", rangeKey: "sk" },
      globalIndexes: { PorUsuario: { hashKey: "idUsuario" } },
    });

    // Google Gemini API key. Empty = no AI, the formula + templates fallback answers.
    // Set it with: npx sst secret set GeminiApiKey <key> --stage dev
    const geminiKey = new sst.Secret("GeminiApiKey", "");

    // Session authorizer from adogtame-auth-ms (its ARN is in SSM; deploy Auth first).
    const authorizerArn = aws.ssm.getParameterOutput({
      name: `/adogtame/${$app.stage}/auth/authorizer-arn`,
    }).value;
    const sessionAuthorizer = api.addAuthorizer({
      name: "Session",
      lambda: { function: authorizerArn, identitySources: [], ttl: "0 seconds", payload: "2.0", response: "simple" },
    });

    // Dogs internal function (candidatos). Optional: if Dogs is not deployed yet, the deploy still
    // succeeds and GET /recommendations answers DEPENDENCIA_NO_DISPONIBLE until Dogs exists.
    const dogsParams = await aws.ssm.getParametersByPath({ path: `/adogtame/${$app.stage}/dogs`, withDecryption: false });
    const dogsParam = (name: string) => dogsParams.values[dogsParams.names.indexOf(`/adogtame/${$app.stage}/dogs/${name}`)];
    const dogsFn = dogsParam("internal-fn");
    const dogsFnArn = dogsParam("internal-fn-arn");

    // One function for the whole HTTP API (FastAPI + Mangum, Python). Public functions: 30 s (adog_ARCH.md §4.4).
    // Python functions live in the uv workspace at the repo root (pyproject.toml); SST packages the member
    // `servicio/` with uv, so the handler path is `<member>/src/<package>/<module>.<function>`.
    api.route(
      "$default",
      {
        runtime: "python3.13",
        handler: "servicio/src/recomendacion/handlers/api.handler",
        timeout: "30 seconds",
        link: [table, geminiKey],
        environment: {
          PYTHONPATH,
          STAGE: $app.stage,
          RECOMMENDATION_TABLE: table.name,
          INTERNAL_FN_DOGS: dogsFn ?? "",
          GEMINI_MAX_CALLS_MONTH: "1500",
        },
        permissions: dogsFnArn ? [{ actions: ["lambda:InvokeFunction"], resources: [dogsFnArn] }] : [],
      },
      { auth: { lambda: sessionAuthorizer.id } },
    );

    // Events (adog_ARCH.md §4.2): the Lambda is subscribed directly to the SNS topic (no queue, no polling, zero
    // idle cost). Lambda retries asynchronously twice and then sends the event to a DLQ (no consumer).
    const topicArn = (publisher: string) =>
      aws.ssm.getParameterOutput({
        name: `/adogtame/${$app.stage}/topics/${publisher}-events-arn`,
      }).value;

    const { suscribirFuncionASns } = await import("@adogtame/shared/sst");
    const events = suscribirFuncionASns({
      sst,
      aws,
      nombre: "Events",
      funcion: {
        runtime: "python3.13",
        handler: "servicio/src/recomendacion/handlers/events.handler",
        timeout: "60 seconds",
        link: [table],
        environment: { PYTHONPATH, RECOMMENDATION_TABLE: table.name },
      },
      suscripciones: [{ nombre: "Auth", topicArn: topicArn("auth"), tipos: ["CuentaEliminada"] }],
    });

    return { api: api.url, table: table.name, dogs: dogsFn ?? "not deployed", eventsFunction: events.funcion.name, eventsDlq: events.dlq.url };
  },
});
