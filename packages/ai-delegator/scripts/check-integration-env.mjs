const required = [
  "AI_TEST_CODEX_MODEL",
  "AI_TEST_CODEX_REASONING",
  "AI_TEST_CLAUDE_MODEL",
  "AI_TEST_CLAUDE_REASONING",
  "AI_TEST_AGY_MODEL",
  "AI_TEST_AGY_REASONING",
];

for (const name of required) {
  if (!process.env[name]?.trim()) {
    console.error(
      `Missing required integration test environment variable: ${name}`,
    );
    process.exit(1);
  }
}
