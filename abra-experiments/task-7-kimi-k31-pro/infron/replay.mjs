// Exercise the pinned Pi parser and its next HTTP body with synthetic SSE.
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
const root = resolve(process.argv[2]);
const { stream } = await import(
  pathToFileURL(
    resolve(
      root,
      'node_modules/@earendil-works/pi-coding-agent/node_modules/@earendil-works/pi-ai/dist/api/openai-completions.js'
    )
  )
);
const model = {
  id: 'test',
  name: 'test',
  provider: 'spx-llm',
  api: 'openai-completions',
  baseUrl: 'https://example.invalid/v1',
  reasoning: true,
  input: ['text'],
  maxTokens: 128,
  contextWindow: 4096,
  cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
  compat: { requiresReasoningContentOnAssistantMessages: true },
};
for (const mode of ['reasoning_content', 'reasoning', 'both', 'details', 'combined']) {
  const bodies = [];
  const fetch = async (_, init) => {
    bodies.push(JSON.parse(init.body));
    const deltas = ['one', 'two'].map((text) => {
      const delta = {};
      if (['reasoning_content', 'both', 'combined'].includes(mode)) delta.reasoning_content = text;
      if (['reasoning', 'both'].includes(mode)) delta.reasoning = text;
      if (['details', 'combined'].includes(mode))
        delta.reasoning_details = [{ type: 'reasoning.text', text, index: 0 }];
      return delta;
    });
    deltas.push({
      tool_calls: [
        { index: 0, id: 'a', type: 'function', function: { name: 'lookup', arguments: '{}' } },
      ],
    });
    const data = deltas.map(
      (delta, i) =>
        'data: ' +
        JSON.stringify({
          choices: [{ index: 0, delta, finish_reason: i === 2 ? 'tool_calls' : null }],
        })
    );
    return new Response([...data, 'data: [DONE]', ''].join('\n\n'), {
      headers: { 'content-type': 'text/event-stream' },
    });
  };
  const messages = [{ role: 'user', content: 'test', timestamp: 1 }];
  const run = () =>
    stream(model, { messages }, { apiKey: 'fixture', fetch, maxRetries: 0 }).result();
  const a = await run();
  assert.equal(a.stopReason, 'toolUse', a.errorMessage);
  messages.push(a, {
    role: 'toolResult',
    toolCallId: 'a',
    toolName: 'lookup',
    content: [{ type: 'text', text: 'ok' }],
    isError: false,
    timestamp: 2,
  });
  await run();
  const replay = bodies[1].messages.find((m) => m.role === 'assistant');
  const thinking = a.content
    .filter((x) => x.type === 'thinking')
    .map((x) => x.thinking)
    .join('');
  assert.equal(thinking, mode === 'details' ? '' : 'onetwo');
  const values = [
    replay.reasoning_content,
    replay.reasoning,
    ...(replay.reasoning_details ?? []).map((d) => d.text),
  ].filter(Boolean);
  assert.deepEqual(values, ['onetwo']);
  console.log(
    mode,
    Object.keys(replay).filter((k) => k.startsWith('reasoning')),
    'OK'
  );
}

const { parseSessionConfig } = await import(pathToFileURL(resolve(root, 'acp/config.ts')));
for (const unified of [false, true]) {
  const extra_body = {
    provider: { service_tier: 'standard', only: ['example'], allow_fallbacks: false },
    custom: { items: [null, 0, true, { name: '样例' }] },
  };
  const entry = {
    id: model.id,
    thinkingLevelMap: { max: unified ? 'xhigh' : 'max' },
    compat: { supportsReasoningEffort: true, thinkingFormat: unified ? 'openrouter' : 'openai' },
    samplingParams: { extra_body },
  };
  const session = parseSessionConfig({
    'com.simplexfoundry/session': {
      env: {},
      config: {
        schemaVersion: 1,
        model: {
          provider: 'openai-compatible',
          id: model.id,
          baseUrl: model.baseUrl,
          apiKey: 'fixture',
        },
        harnessSettings: { models: [entry] },
      },
    },
  });
  const resolved = session.models.providers['spx-llm'].models[0];
  let body;
  const fetch = async (_, init) => {
    body = JSON.parse(init.body);
    return new Response(
      'data: {"choices":[{"index":0,"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n',
      { headers: { 'content-type': 'text/event-stream' } }
    );
  };
  const answer = await stream(
    { ...model, ...resolved },
    { messages: [{ role: 'user', content: 'test', timestamp: 1 }] },
    { apiKey: 'fixture', fetch, maxRetries: 0, reasoningEffort: 'max' }
  ).result();
  assert.equal(answer.stopReason, 'stop');
  assert.equal(body.extra_body, undefined);
  assert.deepEqual(body.provider, extra_body.provider);
  assert.deepEqual(body.custom, extra_body.custom);
  assert.equal(body.reasoning_effort, unified ? undefined : 'max');
  assert.deepEqual(body.reasoning, unified ? { effort: 'xhigh' } : undefined);
  console.log(unified ? 'unified xhigh' : 'native max', 'wire OK');
}

// Replay actual SSE through the pinned parser without issuing another provider request.
if (process.argv[3]) {
  const { readFileSync, readdirSync } = await import('node:fs');
  const { createHash } = await import('node:crypto');
  const receipts = new URL('./direct/', import.meta.url);
  let count = 0;
  for (const file of readdirSync(receipts).filter((name) => name.endsWith('.json'))) {
    const receipt = JSON.parse(readFileSync(new URL(file, receipts)));
    if (receipt.http !== 200) continue;
    const path = resolve(process.argv[3], file.slice(0, -5), 'response.json');
    const raw = JSON.parse(readFileSync(path)).text;
    const digest = (value) => createHash('sha256').update(value).digest('hex');
    assert.equal(digest(raw), receipt.response_sha256);
    const bodies = [];
    const fetch = async (_, init) => {
      bodies.push(JSON.parse(init.body));
      return new Response(raw, { headers: { 'content-type': 'text/event-stream' } });
    };
    const messages = [{ role: 'user', content: 'fixture', timestamp: 1 }];
    const run = () =>
      stream(model, { messages }, { apiKey: 'fixture', fetch, maxRetries: 0 }).result();
    const answer = await run();
    assert.equal(answer.stopReason, receipt.finish === 'tool_calls' ? 'toolUse' : receipt.finish);
    const thinking = answer.content
      .filter((b) => b.type === 'thinking')
      .map((b) => b.thinking)
      .join('');
    assert.equal(digest(thinking), receipt.fields.reasoning_content?.sha256 ?? digest(''));
    const usage = answer.usage;
    const wire = receipt.usage;
    assert.equal(usage.totalTokens, wire.total_tokens);
    assert.equal(usage.output, wire.completion_tokens);
    assert.equal(usage.cacheRead, wire.prompt_tokens_details.cached_tokens);
    assert.equal(usage.cacheWrite, wire.prompt_tokens_details.cache_write_tokens);
    assert.equal(usage.input + usage.cacheRead + usage.cacheWrite, wire.prompt_tokens);
    if (answer.stopReason === 'toolUse') {
      const tool = answer.content.find((b) => b.type === 'toolCall');
      messages.push(answer, {
        role: 'toolResult',
        toolCallId: tool.id,
        toolName: tool.name,
        content: [{ type: 'text', text: '9237' }],
        isError: false,
        timestamp: 2,
      });
      await run();
      const replay = bodies[1].messages.find((m) => m.role === 'assistant');
      assert.ok(
        replay.reasoning_content === thinking && !replay.reasoning && !replay.reasoning_details
      );
    }
    count++;
  }
  console.log(count, 'recorded streams verified');
}
