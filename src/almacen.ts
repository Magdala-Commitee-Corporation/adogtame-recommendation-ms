import { ConditionalCheckFailedException, DynamoDBClient } from "@aws-sdk/client-dynamodb";
import { DeleteCommand, DynamoDBDocumentClient, GetCommand, PutCommand, QueryCommand, UpdateCommand } from "@aws-sdk/lib-dynamodb";
import type { RespuestasTest } from "./dominio.js";

/** Un elemento por persona: `PERSONA#<idPersona>` / `TEST` (adog_MS.md §6.2). */
export interface TestGuardado extends RespuestasTest {
  idUsuario: string;
  actualizadoEn: string;
}

/**
 * Acceso a datos del test. La implementación real es DynamoDB (verificada con el humo contra `dev`);
 * las pruebas usan la implementación en memoria de `test/helpers.ts`.
 */
export interface AlmacenTest {
  obtener(idPersona: string): Promise<TestGuardado | undefined>;
  guardar(idPersona: string, test: TestGuardado): Promise<void>;
  /** Borrado definitivo (RN-53). Idempotente. */
  eliminar(idPersona: string): Promise<void>;
  /**
   * `CuentaEliminada` solo trae `idUsuario`: se busca por el índice `PorUsuario` y se borra el test
   * guardado hasta `fechaCambio` (uno guardado después, tras restaurar la cuenta, se conserva).
   */
  eliminarPorUsuario(idUsuario: string, fechaCambio: string): Promise<number>;
  /** Cuenta una llamada a la IA del mes; `false` si ya se alcanzó el tope (RNF-18). */
  reservarLlamadaIA(mes: string, tope: number): Promise<boolean>;
}

export const claveTest = (idPersona: string) => ({ pk: `PERSONA#${idPersona}`, sk: "TEST" });

export const crearAlmacenDynamo = (tabla: string, cliente = DynamoDBDocumentClient.from(new DynamoDBClient({}), { marshallOptions: { removeUndefinedValues: true } })): AlmacenTest => ({
  async obtener(idPersona) {
    const r = await cliente.send(new GetCommand({ TableName: tabla, Key: claveTest(idPersona), ConsistentRead: true }));
    return r.Item as TestGuardado | undefined;
  },
  async guardar(idPersona, test) {
    await cliente.send(new PutCommand({ TableName: tabla, Item: { ...claveTest(idPersona), ...test } }));
  },
  async eliminar(idPersona) {
    await cliente.send(new DeleteCommand({ TableName: tabla, Key: claveTest(idPersona) }));
  },
  async eliminarPorUsuario(idUsuario, fechaCambio) {
    const r = await cliente.send(
      new QueryCommand({
        TableName: tabla,
        IndexName: "PorUsuario",
        KeyConditionExpression: "idUsuario = :u",
        ExpressionAttributeValues: { ":u": idUsuario },
      }),
    );
    let borrados = 0;
    for (const item of r.Items ?? []) {
      if (item.sk !== "TEST" || Date.parse(item.actualizadoEn) > Date.parse(fechaCambio)) continue;
      try {
        await cliente.send(
          new DeleteCommand({
            TableName: tabla,
            Key: { pk: item.pk, sk: item.sk },
            ConditionExpression: "actualizadoEn = :a",
            ExpressionAttributeValues: { ":a": item.actualizadoEn },
          }),
        );
        borrados++;
      } catch (error) {
        if (!(error instanceof ConditionalCheckFailedException)) throw error; // lo reemplazaron entre tanto
      }
    }
    return borrados;
  },
  async reservarLlamadaIA(mes, tope) {
    try {
      await cliente.send(
        new UpdateCommand({
          TableName: tabla,
          Key: { pk: `CUOTA#${mes}`, sk: "IA" },
          UpdateExpression: "ADD llamadas :uno",
          ConditionExpression: "attribute_not_exists(llamadas) OR llamadas < :tope",
          ExpressionAttributeValues: { ":uno": 1, ":tope": tope },
        }),
      );
      return true;
    } catch (error) {
      if (error instanceof ConditionalCheckFailedException) return false;
      throw error;
    }
  },
});
