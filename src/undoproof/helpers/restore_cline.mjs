// Restore a Cline session checkpoint (workspace-only) through the real
// @cline/core restoreSession path used by the CLI's /undo command.
//
// Usage: node restore_cline.mjs <core_index.mjs> <sessionId> <runCount> <cwd>
import { pathToFileURL } from "node:url";

const [corePath, sessionId, runCount, cwd] = process.argv.slice(2);
process.env.DO_NOT_TRACK = "1";
process.env.CLINE_TELEMETRY_DISABLED = "true";
process.env.CLINE_TRUST_WORKSPACE = "1";

async function main() {
  const mod = await import(pathToFileURL(corePath).href);
  const { ClineCore } = mod;
  const core = await ClineCore.create({
    backendMode: "local",
    clientName: "undoproof-restore",
  });
  try {
    const res = await core.restore({
      sessionId,
      checkpointRunCount: Number(runCount),
      cwd,
      restore: { messages: false, workspace: true },
    });
    console.log(
      JSON.stringify({
        ok: true,
        checkpoint: res.checkpoint,
        sourceSnapshot: res.sourceSnapshot,
      }),
    );
  } catch (e) {
    console.log(
      JSON.stringify({
        ok: false,
        error: String((e && e.stack) || e),
      }),
    );
    process.exitCode = 1;
  } finally {
    await core.dispose("undoproof_restore");
  }
}

main().catch((e) => {
  console.log(JSON.stringify({ ok: false, error: String((e && e.stack) || e) }));
  process.exitCode = 1;
});
