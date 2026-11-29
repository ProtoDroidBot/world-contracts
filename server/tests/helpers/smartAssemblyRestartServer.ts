import { fork } from "node:child_process";
import { once } from "node:events";
import type { AddressInfo } from "node:net";
import path from "node:path";

const net: typeof import("node:net") = require("node:net");
const LOOPBACK = "127.0.0.1";
const REPO_ROOT = path.resolve(__dirname, "../../..");

type WorkerResult<T> = { pid: number; data: T };
type WorkerMessage<T> = { ok: true; data: T } | { ok: false; error: string };

export type SmartAssemblyRestartScenario = {
  services: { lookup(name: string): any };
  mode: string;
  payload: unknown;
};

export function runSmartAssemblyServerWorker<T>(scenarioModulePath: string, mode: string, payload?: unknown,
  { interrupt = false } = {}): Promise<WorkerResult<T>> {
  const storeRoot = process.env.EVEJS_TEST_STORE_ROOT;
  if (!storeRoot || process.env.EVEJS_TEST_STORE_ISOLATED !== "1") {
    throw new Error("Run the Smart Assembly restart test with npm run test:isolated");
  }
  const env = {
    ...process.env,
    // Keep the game store's normal attestation guard active. Do not preload
    // isolatedGameStore in the worker so its graceful shutdown still runs.
    NODE_TEST_CONTEXT: process.env.NODE_TEST_CONTEXT || "child-v8",
    EVEJS_CONFIG_DIR: path.join(storeRoot, "config"),
    EVEJS_LOG_DIR: path.join(storeRoot, "logs"),
    EVEJS_RUNTIME_CERT_DIR: path.join(storeRoot, "certs"),
    EVEJS_CLIENT_BUILD: "3712181",
    EVEJS_CLIENT_COMPATIBILITY_PROFILE: "frontier",
    EVEJS_CLIENT_BUILD_PROFILE: "auto",
    EVEJS_GAME_SERVER_HOST: LOOPBACK,
    EVEJS_GAME_SERVER_BIND_HOST: LOOPBACK,
    EVEJS_SERVER_PORT: "0",
    EVEJS_XMPP_SERVER_BIND_HOST: LOOPBACK,
    EVEJS_XMPP_CONNECT_HOST: LOOPBACK,
    EVEJS_XMPP_SERVER_PORT: "0",
    EVEJS_IMAGE_SERVER_URL: `http://${LOOPBACK}:0/`,
    EVEJS_IMAGE_SERVER_BIND_HOST: LOOPBACK,
    EVEJS_REDSHIFT_MONITOR_HOST: LOOPBACK,
    EVEJS_CHAT_DATA_ROOT: path.join(storeRoot, "chat"),
    EVEJS_EXPRESS_PROXY_ENABLED: "false",
    EVEJS_SUI_ASSEMBLY_SYNC_ENABLED: "false",
    EVEJS_SUI_CHARACTER_PROVISIONING_ENABLED: "false",
    EVEJS_SUI_NPC_CHARACTER_PROVISIONING_ENABLED: "false",
    EVEJS_NPC_PILOT_IDENTITIES_ENABLED: "false",
    EVEJS_SKIP_NPC_STARTUP: "1",
    EVEJS_WORMHOLES_ENABLED: "false",
    EVEJS_MARKET_DAEMON_ENABLED: "false",
    EVEJS_ASTEROID_BELT_STARTUP_RESET: "false",
    EVEJS_LOG_LEVEL: "1",
  };
  return new Promise((resolve, reject) => {
    const child = fork(__filename, [path.resolve(scenarioModulePath), mode, interrupt ? "interrupt" : "shutdown"], {
      cwd: REPO_ROOT,
      env,
      execArgv: ["--enable-source-maps", "--max-old-space-size=8192"],
      serialization: "advanced",
      stdio: ["ignore", "pipe", "pipe", "ipc"],
    });
    let message: WorkerMessage<T>;
    let output = "";
    let processError: Error;
    const remember = chunk => { output = (output + chunk).slice(-12000); };
    child.stdout.on("data", remember);
    child.stderr.on("data", remember);
    child.once("message", result => {
      message = result as WorkerMessage<T>;
      if (interrupt && message.ok) child.kill("SIGKILL");
    });
    child.on("error", error => { processError = error; });
    const timeout = setTimeout(() => {
      processError = new Error(`Smart Assembly server ${mode} timed out`);
      child.kill();
    }, 90_000);
    child.once("close", (code, signal) => {
      clearTimeout(timeout);
      const expectedExit = interrupt ? signal === "SIGKILL" : code === 0;
      if (processError || !expectedExit || !message?.ok) {
        const error = processError?.message || (message?.ok === false ? message.error : `exited ${code ?? signal}`);
        reject(new Error(`Smart Assembly server ${mode} failed: ${error}\n${output}`));
      } else {
        resolve({ pid: child.pid, data: message.data });
      }
    });
    child.send({ payload }, error => { if (error) processError = error; });
  });
}

async function bootServer(): Promise<SmartAssemblyRestartScenario["services"]> {
  // The monitor treats port zero as its normal fixed port. Obtain a private
  // loopback port for it. The game, image, and chat listeners accept zero.
  const probe = net.createServer().listen(0, LOOPBACK);
  await once(probe, "listening");
  process.env.EVEJS_REDSHIFT_MONITOR_PORT = String((probe.address() as AddressInfo).port);
  await new Promise<void>((resolve, reject) => probe.close(error => error ? reject(error) : resolve()));

  const tcpPath = require.resolve("../../src/network/tcp");
  const startTcp = require(tcpPath);
  const tcpModule = require.cache[tcpPath];
  return new Promise((resolve, reject) => {
    tcpModule.exports = services => {
      const createServer = net.createServer;
      // Observe the actual game's listen event and preserve the registered
      // service manager for the in-process RPC client in the scenario.
      net.createServer = (...args: any[]) => {
        const server: import("node:net").Server = Reflect.apply(createServer, net, args);
        server.once("listening", () => resolve(services));
        server.once("error", reject);
        return server;
      };
      try {
        return startTcp(services);
      } finally {
        net.createServer = createServer;
      }
    };
    try {
      require("../../index");
    } finally {
      tcpModule.exports = startTcp;
    }
  });
}

async function runWorker(scenarioModulePath: string, mode: string, interrupt: boolean) {
  const [{ payload }] = await once(process, "message");
  let result: WorkerMessage<unknown>;
  try {
    const services = await bootServer();
    const { runSmartAssemblyRestartScenario } = require(scenarioModulePath);
    result = { ok: true, data: await runSmartAssemblyRestartScenario({ services, mode, payload }) };
  } catch (error) {
    result = { ok: false, error: error.stack || error.message };
  }
  process.send(result, error => {
    if (error) throw error;
    // The harness kills a successful interrupted worker without running any
    // shutdown flush. Failed scenarios still use the normal shutdown path.
    if (interrupt && result.ok) return;
    // On Windows, ChildProcess.kill terminates the worker without letting
    // Node run a signal handler. Trigger the same production handler locally.
    process.emit("SIGTERM", "SIGTERM");
    throw new Error("The production SIGTERM shutdown handler returned without exiting");
  });
}

if (require.main === module) {
  void runWorker(process.argv[2], process.argv[3], process.argv[4] === "interrupt");
}
