import { readFile } from 'node:fs/promises'
import { DeepSeekHarness } from '@deepseek-ai/dsh-sdk-client'

const input = JSON.parse(await readFile('/control/dsh-input.json', 'utf8'))
const model = input.model ?? 'deterministic-stub-v1'
const contextWindow = input.context_window ?? 4096
const maxTokens = input.max_output_tokens ?? 512
const requestTimeoutMs = input.request_timeout_ms ?? 30000
const streamIdleTimeoutMs = input.stream_idle_timeout_ms ?? 10000
const env = {
  PATH: process.env.PATH,
  HOME: '/workspace/home',
  DSH_HOME: '/workspace/home/.dsh',
  DSH_MODEL_BASE_URL: input.endpoint,
  DSH_MODEL_ID: model,
  DSH_MODEL_CONTEXT: String(contextWindow),
  DSH_MODEL_MAX_TOKENS: String(maxTokens),
  DSH_STREAM_IDLE_TIMEOUT_MS: String(streamIdleTimeoutMs),
  DSH_PROBE_API_KEY: 'FUZZCTL_FIXTURE_NO_AUTH',
  DSH_SESSION_ROOT: '/workspace/home/dsh-sessions',
  DSH_WORKSPACE: input.workspace,
  DSH_PERMISSION_MODE: input.permission_mode ?? 'danger-full-access',
}
const harness = new DeepSeekHarness({
  launch: {
    command: process.execPath,
    args: ['/opt/fuzzctl-dsh/node_modules/@deepseek-ai/dsh-sdk-jsonrpc-demo/lib/bin.js', '/opt/fuzzctl-dsh/local.cordis.yml'],
    cwd: '/opt/fuzzctl-dsh',
    env,
    requestTimeoutMs,
    shutdownTimeoutMs: 2000,
    disposeEofGraceMs: 500,
    disposeGraceMs: 1000,
  },
  cwd: input.workspace,
  provider: 'fuzzctl-local',
  model,
  maxTokens,
})
try {
  const result = await harness.run(input.task, { sessionId: input.session_id })
  // Never copy provider request assembly (system prompts/tool schemas) into platform trace.
  const permitted = (event) => !event.type?.startsWith('request/')
    || ['request/error', 'request/context', 'request/usage'].includes(event.type)
  for (const event of result.events.filter(permitted)) console.log(JSON.stringify({ type: 'session_event', event }))
  for (const event of result.notifications) {
    const sessionEvent = event.params?.event
    if (!sessionEvent || permitted(sessionEvent)) console.log(JSON.stringify({ type: 'notification', event }))
  }
  console.log(JSON.stringify({ type: 'run_complete', session_id: result.sessionId,
    response: result.finalResponse, node_version: process.version }))
} catch (error) {
  console.log(JSON.stringify({ type: 'driver_error', name: error.name, message: error.message }))
  process.exitCode = 2
} finally {
  await harness.close()
}
