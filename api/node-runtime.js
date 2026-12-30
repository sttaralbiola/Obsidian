const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

function check(command, args = ["--version"]) {
  const r = spawnSync(command, args, { encoding: "utf8", timeout: 4000 });
  return {
    status: r.status,
    error: r.error ? r.error.code || r.error.message : null,
    version: (r.stdout || r.stderr || "").trim().slice(0, 160),
  };
}

module.exports = (req, res) => {
  const names = ["python3", "python", "dotnet", "lua", "luajit"];
  const tools = {};
  for (const name of names) tools[name] = check(name);
  res.status(200).json({
    node: process.version,
    platform: process.platform,
    arch: process.arch,
    executable: process.execPath,
    tools,
    cwd: process.cwd(),
    projectRootHasPublic: fs.existsSync(path.join(process.cwd(), "public")),
  });
};
