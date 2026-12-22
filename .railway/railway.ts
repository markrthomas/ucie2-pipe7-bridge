import { defineRailway, github, project, service } from "railway/iac";

// Railway Infrastructure as Code for a DV repo: replaces railway.toml (Config as Code stops being read 2027-01-01).
// Apply from the repo root with the Railway CLI: `railway config plan`, review, then `railway config apply`.
// Names must match the project/service as Railway shows them: confirm with `railway config pull --json` before
// `railway config plan` (dv-swarm-kit docs/railway-iac.md).  No swarm service in this repo yet - add one from the
// kit template (templates/railway.ts) when it gets one.

const REPO = "markrthomas/ucie2-pipe7-bridge";
const GB = 1024 ** 3;

// Shared by every service: run-to-completion jobs on the prebuilt toolchain image (docker/Dockerfile.railway
// starts FROM CI's ghcr.io/.../dv-tools:tools-main), never restarted, 8 vCPU / 8 GB.
const batchDeploy = {
  restartPolicyType: "NEVER" as const,
  limitOverride: { containers: { cpu: 8, memoryBytes: 8 * GB } },
};

// Debug switches read by docker/entrypoint.sh, set as Railway variables (IaC leaves variables alone):
//   KEEP_ALIVE=1  -> run the batch, then hold the container open for `railway ssh`;
//   DEBUG_SHELL=1 -> skip the batch and hold a shell open.  Leave both unset for a normal run.

export default defineRailway(() => {
  // Batch: `make ci` + metrics, published to the metrics-data branch.  Auto-deploys on non-docs pushes to main.
  const batch = service("ucie2-pipe7-uvm", {
    source: github(REPO, { branch: "main" }),
    build: {
      builder: "DOCKERFILE",
      dockerfilePath: "docker/Dockerfile.railway",
      watchPatterns: ["**", "!**/*.md", "!docs/**", "!doc/**", "!.github/**", "!LICENSE*"],
    },
    deploy: { ...batchDeploy, startCommand: "docker/entrypoint.sh ci" },
  });

  return project("ucie2-pipe7-bridge", {
    resources: [batch],
    // Variables (tokens, WITH_CLAUDE) stay in Railway: IaC neither reads nor writes them.
    variables: { managed: false },
  });
});
