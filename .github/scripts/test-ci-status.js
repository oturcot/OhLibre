const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const yaml = fs.readFileSync(path.join(__dirname, "../workflows/report-ci-status.yml"), "utf8");
const match = yaml.match(/        id: status\n        with:\n          script: \|\n((?:            .*\n|\n)+)/);
assert.ok(match, "Missing CI status script");
const script = match[1].split("\n").map(line => line.slice(12)).join("\n");
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
const report = new AsyncFunction("github", "context", "core", script);

async function main() {
  const sha = "a".repeat(40);
  const run = {
    id: 12, run_attempt: 1, run_number: 10, event: "pull_request",
    head_sha: sha, head_branch: "main",
    head_repository: { full_name: "owner/repo", owner: { login: "owner" } },
    workflow_id: 7, conclusion: "success", html_url: "https://example.test/run/12"
  };
  const pr = {
    number: 83, state: "open", user: { login: "owner" },
    head: { sha, ref: "main", repo: { full_name: "owner/repo" } }
  };
  let statuses;
  const pullList = Symbol("pulls.list");
  const workflowRuns = Symbol("actions.listWorkflowRuns");
  const github = {
    rest: {
      pulls: { list: pullList },
      actions: {
        listWorkflowRuns: workflowRuns,
        listJobsForWorkflowRunAttempt: async () => ({ data: { jobs: [
          { name: "Gated tests", conclusion: "success" }
        ] } })
      },
      repos: { createCommitStatus: async status => statuses.push(status) }
    },
    paginate: async (method, options) => {
      if (method === pullList) {
        assert.equal(options.head, "owner:main");
        assert.equal(options.state, "open");
        return [pr];
      }
      if (method === workflowRuns) return [run];
      throw new Error("Unexpected API call");
    }
  };
  const context = { repo: { owner: "owner", repo: "repo" },
    payload: { workflow_run: run, action: "completed" } };
  const core = { setOutput() {} };
  statuses = [];
  await report(github, context, core);
  assert.equal(statuses.length, 1);
  assert.equal(statuses[0].sha, sha);
  assert.equal(statuses[0].context, "CI / gated tests");
  assert.equal(statuses[0].state, "success");

  statuses = [];
  run.conclusion = "failure";
  await report(github, context, core);
  assert.equal(statuses[0].state, "failure");
  run.conclusion = "success";

  statuses = [];
  pr.head.sha = "b".repeat(40);
  await report(github, context, core);
  assert.equal(statuses.length, 0, "A stale CI run must not publish a status");
  pr.head.sha = sha;
  pr.head.repo.full_name = "other/repo";
  await report(github, context, core);
  assert.equal(statuses.length, 0, "A different head repository must not match");
  console.log("CI status reporting tests passed.");
}

module.exports = { main };
if (require.main === module) main().catch(error => { console.error(error); process.exitCode = 1; });
