"use strict";

if (!process.env.EVEJS_3693609_RUNTIME_MARKER || !process.send) throw new Error("Use the owned 3693609 runtime launcher");
const candidateConfig = require("../../server/src/config");
if (candidateConfig.clientBuild !== 3693609 || candidateConfig.clientBuildProfile !== "frontier-3693609") throw new Error("Wrong isolated runtime build profile");
require("../../server/index");
// IPC invokes the server's existing flush/shutdown hooks on Windows, where
// ChildProcess.kill('SIGTERM') otherwise terminates without JavaScript handlers.
process.on("message", message => {
  if (message && typeof message === "object" && (message as any).type === "evejs-3693609-stop") process.emit("SIGTERM", "SIGTERM");
});
process.on("disconnect", () => process.emit("SIGTERM", "SIGTERM"));
