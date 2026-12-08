// Offline serialization only. Never transmit, persist or print message content.
import { createHash } from 'node:crypto';
import { convertMessages } from '../../../AbraNext/node_modules/@earendil-works/pi-coding-agent/node_modules/@earendil-works/pi-ai/dist/api/openai-completions.js';
const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const { model, messages } = JSON.parse(Buffer.concat(chunks));
const turns = [];
for (let i = 0; i < messages.length; ++i) {
  if (messages[i].role !== 'assistant') continue;
  const wire = convertMessages(model, { messages: messages.slice(0, i) }, model.compat, {});
  const images = [];
  let reasoning = 0;
  for (const item of wire) {
    if (item.role === 'assistant' && item.reasoning_content?.length) reasoning++;
    if (item.role !== 'user' || !Array.isArray(item.content)) continue;
    for (const part of item.content) {
      if (part.type !== 'image_url') continue;
      const bytes = Buffer.from(part.image_url.url.split(',')[1], 'base64');
      images.push(createHash('sha256').update(bytes).digest('hex'));
    }
  }
  turns.push({ messages_bytes: Buffer.byteLength(JSON.stringify(wire)), reasoning_content_nonempty: reasoning, image_sha256: images });
}
process.stdout.write(JSON.stringify(turns));
