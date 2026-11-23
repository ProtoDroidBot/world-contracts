"use strict";

const { marshalEncode } = require("../../../network/tcp/utils/marshal");
const { decodeSerializedActions } = require("../batching/packagedAction");
const { isDestinyPayload } = require("../protocol/payloads");
const { getPayloadPrimaryEntityID } = require("../protocol/payloadIdentity");
const { usesFrontierNativeDestinyWireProfile } = require("./frontier3693609WireProfile");

const MAX_PACKAGED_DEPTH = 32;
const MAX_NOTIFICATION_ACTIONS = 100000;

function actionName(payload) {
  if (!Array.isArray(payload)) return null;
  const name = payload[0];
  return typeof name === "string" ? name : Buffer.isBuffer(name) ? name.toString("utf8") : null;
}

function strafeComponent(value) {
  const numeric = value && typeof value === "object" && value.type === "real" ? value.value : value;
  if (typeof numeric !== "number" || !Number.isFinite(numeric)) {
    throw new TypeError("Frontier SetStrafingThrust requires three finite real components");
  }
  return { type: "real", value: numeric };
}

/**
 * Canonical Destiny actions retain their historical four-argument form for
 * authority, batching, identity extraction and tracing. Translate only the
 * copy handed to the final notification marshal encoder.
 *
 * Both targets' navigation/client/integration.py _handle_strafe_request
 * calls SetStrafingThrust(ego.id, thrust); _strafe_to_native_thrust returns a
 * tuple of three scalars. Both native APIs reject flattened XYZ args.
 */
function translateDestinyNotificationForProfile(notifyType, payloadTuple, options: Record<string, any> = {}) {
  if (notifyType !== "DoDestinyUpdate" || !usesFrontierNativeDestinyWireProfile(options)) return payloadTuple;
  if (!Array.isArray(payloadTuple) || (payloadTuple.length !== 2 && payloadTuple.length !== 3)) {
    throw new TypeError("Invalid canonical Destiny notification tuple");
  }
  const sourceList = payloadTuple[0];
  const updates = Array.isArray(sourceList) ? sourceList
    : sourceList && sourceList.type === "list" && Array.isArray(sourceList.items) ? sourceList.items : null;
  if (!updates) throw new TypeError("Invalid canonical Destiny update list");
  let visitedActions = 0;

  function translateAction(payload, depth) {
    if (++visitedActions > MAX_NOTIFICATION_ACTIONS || depth > MAX_PACKAGED_DEPTH) {
      throw new RangeError("Frontier Destiny action translation limit exceeded");
    }
    const name = actionName(payload);
    if (name === "SetStrafingThrust") {
      // Serialized canonical packages may use legacy byte-string names. Only
      // normalize this known name for validation; retain all unrelated actions.
      const canonical = [name, payload[1]];
      if (payload.length !== 2 || !isDestinyPayload(canonical)) {
        throw new TypeError("Invalid canonical SetStrafingThrust arguments");
      }
      const entityID = getPayloadPrimaryEntityID(canonical);
      if (entityID === null) throw new TypeError("Invalid SetStrafingThrust entity identity");
      return [name, [entityID, payload[1].slice(1).map(strafeComponent)]];
    }
    if (name !== "PackagedAction") return payload;
    if (payload.length !== 2 || !Buffer.isBuffer(payload[1])) {
      throw new TypeError("Invalid canonical PackagedAction arguments");
    }
    const sourceActions = decodeSerializedActions(payload[1], { compatibilityProfile: "frontier" });
    let changed = false;
    const actions = sourceActions.map(entry => {
      const translated = translateAction(entry[1], depth + 1);
      if (translated === entry[1]) return entry;
      changed = true;
      return [entry[0], translated];
    });
    return changed ? [name, marshalEncode(actions, { compatibilityProfile: "frontier" })] : payload;
  }

  let changed = false;
  const wireUpdates = updates.map(entry => {
    if (!Array.isArray(entry) || entry.length !== 2) throw new TypeError("Invalid canonical Destiny update entry");
    const translated = translateAction(entry[1], 0);
    if (translated === entry[1]) return entry;
    changed = true;
    return [entry[0], translated];
  });
  if (!changed) return payloadTuple;
  const wireList = Array.isArray(sourceList) ? wireUpdates : { ...sourceList, items: wireUpdates };
  return [wireList, ...payloadTuple.slice(1)];
}

module.exports = { translateDestinyNotificationForProfile };
