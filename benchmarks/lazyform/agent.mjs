/*
 * Runs LazyForm's own answer writer for one question, the way its background page does:
 * the connected model answers, and the offline draft is shown when nothing usable comes back.
 *
 *   LAZYFORM_DIR=/path/to/lazyform node agent.mjs <<< '[person-1] Have you built any mobile apps?'
 *
 * LAZYFORM_MODEL_URL is any OpenAI-compatible address (default http://127.0.0.1:8790/v1/).
 */
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const root = path.resolve(process.env.LAZYFORM_DIR || '.');
const url = (process.env.LAZYFORM_MODEL_URL || 'http://127.0.0.1:8790/v1/').replace(/\/*$/, '/');
const model = 'local';
// Extension files are ES modules without a package.json that says so
const load = (file) => import(pathToFileURL(path.join(root, file)));

const task = fs.readFileSync(0, 'utf8');
const [, number, question] = task.match(/^\[person-(\d+)\] (.+?)\s*$/s) || [];
const people = (await load('ml/story_cases.mjs')).default;
const person = people[number - 1];
if (!person) throw new Error(`Expected "[person-N] question", got: ${task}`);

const usage = [];
const online = globalThis.fetch;
globalThis.fetch = async (address, options) => {
  if (!options?.body) throw new Error(`Unexpected request to ${address}`);
  // Version 1.5 could only reach OpenRouter. Both versions get the same model with the same settings
  const { messages } = JSON.parse(options.body);
  const reply = await online(url + 'chat/completions', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model, messages, temperature: 0.7, max_tokens: 400 }),
  });
  const body = await reply.text();
  if (!reply.ok) throw new Error(`The model answered ${reply.status}: ${body.slice(0, 300)}`);
  const { choices: [{ message: { content }, finish_reason }], usage: used } = JSON.parse(body);
  usage.push({ model, input_tokens: used.prompt_tokens, output_tokens: used.completion_tokens });
  // Both versions ask for a streamed reply, and 1.5 reads nothing else
  const stream = `data: ${JSON.stringify({ choices: [{ delta: { content }, finish_reason }] })}\n\ndata: [DONE]\n\n`;
  // A reply the app cannot read would be replaced by its offline draft without a word
  const read = readStream(stream);
  if ((read.text ?? read) !== content) throw new Error('This version of LazyForm cannot read the reply');
  return new Response(stream, { headers: { 'Content-Type': 'text/event-stream' } });
};

const { train } = await load('extension/story/net.js');
const { draft, examples } = await load('extension/story/write.js');
const { write, readStream } = await load('extension/story/ai.js');
const story = { ...person, answers: {} };
story.net = await train(examples(story), story.items.map((i) => i.id));

const settings = { on: true, key: 'none', provider: 'custom', url, model, models: 'private' };
const [answer] = await write([{ text: question }], story, {}, settings);
const output = answer?.text || draft(question, story, {})?.text || '(left blank)';
console.log(JSON.stringify({ output, tools: usage.map(() => 'model'), usage }));
