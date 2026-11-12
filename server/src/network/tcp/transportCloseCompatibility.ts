"use strict";

// Python 3 removed the legacy `exceptions` module. This exact target defines
// the transport exception here; its __guid__ still contains the obsolete name.
function selectTransportCloseExceptionModule(runtimeConfig: Record<string, any> = {}) {
  return String(runtimeConfig.clientCompatibilityProfile || "").trim().toLowerCase() === "frontier" &&
    Number(runtimeConfig.clientBuild) === 3693609
    ? "carbon.common.script.net.GPSExceptions"
    : "exceptions";
}

function encodePy2Protocol2String(value) {
  const text = String(value ?? "");
  const bytes = Buffer.from(text, "utf8");
  const header = Buffer.alloc(5);
  header[0] = 0x58; // BINUNICODE
  header.writeUInt32LE(bytes.length, 1);
  return Buffer.concat([header, bytes]);
}

function encodePy2Protocol2Value(value) {
  if (value === null || value === undefined) {
    return Buffer.from("N", "ascii");
  }
  if (typeof value === "boolean") {
    return Buffer.from([value ? 0x88 : 0x89]); // NEWTRUE / NEWFALSE
  }
  if (typeof value === "number" && Number.isInteger(value)) {
    if (value >= 0 && value <= 0xff) {
      return Buffer.from([0x4b, value]); // BININT1
    }
    if (value >= 0 && value <= 0xffff) {
      const encoded = Buffer.alloc(3);
      encoded[0] = 0x4d; // BININT2
      encoded.writeUInt16LE(value, 1);
      return encoded;
    }
    const encoded = Buffer.alloc(5);
    encoded[0] = 0x4a; // BININT
    encoded.writeInt32LE(value, 1);
    return encoded;
  }
  if (typeof value === "string") {
    return encodePy2Protocol2String(value);
  }
  if (Array.isArray(value)) {
    const items = value.map((entry) => encodePy2Protocol2Value(entry));
    if (items.length === 0) {
      return Buffer.from(")", "ascii"); // EMPTY_TUPLE
    }
    if (items.length === 1) {
      return Buffer.concat([items[0], Buffer.from([0x85])]); // TUPLE1
    }
    if (items.length === 2) {
      return Buffer.concat([items[0], items[1], Buffer.from([0x86])]); // TUPLE2
    }
    if (items.length === 3) {
      return Buffer.concat([items[0], items[1], items[2], Buffer.from([0x87])]); // TUPLE3
    }
    return Buffer.concat([
      Buffer.from("(", "ascii"), // MARK
      ...items,
      Buffer.from("t", "ascii"), // TUPLE
    ]);
  }
  if (typeof value === "object") {
    const entries = Object.entries<any>(value);
    const chunks: any[] = [Buffer.from("}", "ascii")]; // EMPTY_DICT
    for (const [key, entryValue] of entries) {
      chunks.push(encodePy2Protocol2String(key));
      chunks.push(encodePy2Protocol2Value(entryValue));
      chunks.push(Buffer.from("s", "ascii")); // SETITEM
    }
    return Buffer.concat(chunks);
  }
  return encodePy2Protocol2String(String(value));
}

function buildGPSTransportClosedCPickle(
  reasonCode,
  reasonArgs: Record<string, any> = {},
  reason = reasonCode,
  runtimeConfig: Record<string, any> = {},
) {
  const argsTuple = Buffer.concat([
    encodePy2Protocol2Value(reason || "Disconnected"),
    encodePy2Protocol2Value(reasonCode || null),
    encodePy2Protocol2Value(reasonArgs || {}),
    Buffer.from([0x87]), // TUPLE3
  ]);
  return Buffer.concat([
    Buffer.from([0x80, 0x02]), // protocol 2
    Buffer.from(`c${selectTransportCloseExceptionModule(runtimeConfig)}\nGPSTransportClosed\n`, "ascii"),
    argsTuple,
    Buffer.from("R.", "ascii"), // REDUCE + STOP
  ]);
}

module.exports = { buildGPSTransportClosedCPickle, selectTransportCloseExceptionModule };
