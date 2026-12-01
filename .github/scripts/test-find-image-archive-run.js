"use strict";

const assert = require("node:assert/strict");
const { findImageArchiveRun } = require("./find-image-archive-run.js");

const owner = "example";
const repo = "ohlibre";
const targetSha = "a".repeat(40);
const headSha = "b".repeat(40);
const treeSha = "c".repeat(40);
const baseBranch = "main";

function mockGithub({ conclusion = "success", artifactTree = treeSha, expired = false, runs } = {}) {
  const pull = {
    merged_at: "2026-01-01T00:00:00Z",
    base: { ref: baseBranch },
    head: { sha: headSha, ref: "feature", repo: { full_name: `${owner}/${repo}` } }
  };
  const run = {
    id: 123,
    run_number: 4,
    run_attempt: 1,
    event: "pull_request",
    head_sha: headSha,
    head_branch: "feature",
    head_repository: { full_name: `${owner}/${repo}` },
    status: "completed",
    conclusion
  };
  const methods = {
    getCommit: async () => ({ data: { commit: { tree: { sha: treeSha } } } }),
    listPullRequestsAssociatedWithCommit: async () => ({ data: [pull] }),
    listWorkflowRuns: async () => ({ data: runs || [run] }),
    listWorkflowRunArtifacts: async () => ({
      data: ["amd64", "arm64"].map(arch => ({
        name: `ohdio-linux-${arch}-${artifactTree}`,
        expired
      }))
    })
  };
  return {
    rest: {
      repos: {
        getCommit: methods.getCommit,
        listPullRequestsAssociatedWithCommit: methods.listPullRequestsAssociatedWithCommit
      },
      actions: {
        listWorkflowRuns: methods.listWorkflowRuns,
        listWorkflowRunArtifacts: methods.listWorkflowRunArtifacts
      },
      pulls: { get: async () => ({ data: pull }) }
    },
    paginate: async (method, options) => (await method(options)).data
  };
}

async function main() {
  const args = { owner, repo, targetSha, mode: "merged-pr", branch: baseBranch };
  assert.deepEqual(await findImageArchiveRun({ ...args, github: mockGithub() }), {
    runId: "123",
    treeSha
  });
  assert.deepEqual(await findImageArchiveRun({
    ...args,
    mode: "pull-request",
    pullNumber: 74,
    github: mockGithub()
  }), {
    runId: "123",
    treeSha
  });
  const successfulPush = {
    id: 124,
    run_number: 5,
    run_attempt: 1,
    event: "push",
    head_sha: targetSha,
    head_branch: baseBranch,
    status: "completed",
    conclusion: "success"
  };
  assert.deepEqual(await findImageArchiveRun({
    ...args,
    mode: "commit",
    github: mockGithub({ runs: [successfulPush] })
  }), {
    runId: "124",
    treeSha
  });
  assert.equal(
    await findImageArchiveRun({ ...args, github: mockGithub({ artifactTree: "d".repeat(40) }) }),
    null,
    "archives for a different source tree must not be reused"
  );
  assert.equal(
    await findImageArchiveRun({ ...args, github: mockGithub({ conclusion: "failure" }) }),
    null,
    "archives from a failed latest CI run must not be reused"
  );
  const previousSuccess = {
    id: 122,
    run_number: 3,
    run_attempt: 1,
    event: "pull_request",
    head_sha: headSha,
    head_branch: "feature",
    head_repository: { full_name: `${owner}/${repo}` },
    status: "completed",
    conclusion: "success"
  };
  const latestFailure = {
    ...previousSuccess,
    id: 123,
    run_number: 4,
    conclusion: "failure"
  };
  assert.equal(
    await findImageArchiveRun({
      ...args,
      github: mockGithub({ runs: [latestFailure, previousSuccess] })
    }),
    null,
    "an earlier successful run must not override a newer failure"
  );
  assert.equal(
    await findImageArchiveRun({ ...args, github: mockGithub({ expired: true }) }),
    null,
    "expired archives must not be reused"
  );
  console.log("Image archive run selection tests passed.");
}

module.exports = { main };
