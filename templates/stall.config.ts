import chokidar from "chokidar";
import { rebuild, getDefaultBuildOptions } from "./stall.build";
import { write as write_types } from "./stall.types";

const PORT = 5160;

const buildOptions = getDefaultBuildOptions();
const isProduction = process.argv.includes("--production");

const types = () => {
  try {
    if (write_types(".")) console.log("[✓] Endpoint types updated");
  } catch (err: unknown) {
    console.error(`[x] Types error: ${err instanceof Error ? err.message : err}`);
    if (isProduction) process.exit(1);
  }
};

types();
await rebuild(buildOptions);

if (!isProduction) {
  chokidar
    .watch("src", { ignoreInitial: true })
    .on("all", (_event, path) => {
      if (path.endsWith(".json")) types();
      if (!path.endsWith(".d.ts")) rebuild(buildOptions);
    });

  console.log(
    `Serving: http://localhost:${PORT}/${buildOptions.dist}/${buildOptions.output.split("/").pop()}`,
  );

  Bun.serve({
    port: PORT,
    fetch(req) {
      const filename = buildOptions.output.split("/").pop()!;
      const pathname = `/${buildOptions.dist}/${filename}`;

      if (new URL(req.url).pathname === pathname) {
        return new Response(Bun.file(buildOptions.output), {
          headers: {
            "Content-Type": "application/javascript",
            "Access-Control-Allow-Origin": "*",
          },
        });
      }

      return new Response("Not Found", { status: 404 });
    },
  });
} else {
  console.log("[✓] Build complete!");
  process.exit(0);
}
