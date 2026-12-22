/**
 * Mock embedding for questions (Phase 8a, ADR-033) -- [Simulated] lexical feature hashing, NOT a language model.
 *
 * Must produce exactly the same vector as datahub_ai/rag/embedding.py, which embedded the indexed chunks; both are
 * checked against tests/fixtures/mock_embedding_vectors.json. Keep the two in step (see the Python docstring for the
 * algorithm).
 */
export const DIMENSIONS = 384;
export const MOCK_MODEL = "mock-hash-384-v1";
const WORD_WEIGHT = 1.0;
const TRIGRAM_WEIGHT = 0.3;

const STOP_WORDS = new Set(`
a about all an and any are as at be by can could do does for from give has have how i in is it its me my
of on or show tell that the their there these this to us we what when where which who why will with would you your
table tables column columns field fields data dataset datasets information info find contain contains containing
stored store kept keep located list lists get see look
`.split(/\s+/).filter(Boolean));

const encoder = new TextEncoder();

export function fnv1a32(text: string): number {
  let h = 0x811c9dc5;
  for (const byte of encoder.encode(text)) {
    h ^= byte;
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h >>> 0;
}

function fold(token: string): string {
  if (token.length > 4 && token.endsWith("ies")) return `${token.slice(0, -3)}y`;
  if (token.length > 3 && token.endsWith("s") && !token.endsWith("ss")) return token.slice(0, -1);
  return token;
}

export function tokens(text: string): string[] {
  const out: string[] = [];
  for (const raw of text.toLowerCase().match(/[a-z0-9]+/g) ?? []) {
    if (raw.length < 2 || STOP_WORDS.has(raw)) continue;
    const token = fold(raw);
    if (!STOP_WORDS.has(token)) out.push(token);
  }
  return out;
}

export function mockEmbed(text: string): number[] {
  const vec = new Array<number>(DIMENSIONS).fill(0);
  for (const token of tokens(text)) {
    const features: Array<[string, number]> = [[`w:${token}`, WORD_WEIGHT]];
    const padded = `^${token}$`;
    for (let i = 0; i < padded.length - 2; i++) features.push([`g:${padded.slice(i, i + 3)}`, TRIGRAM_WEIGHT]);
    for (const [feature, weight] of features) {
      const h = fnv1a32(feature);
      vec[h % DIMENSIONS]! += (h & 0x80000000) !== 0 ? -weight : weight;
    }
  }
  const norm = Math.sqrt(vec.reduce((sum, v) => sum + v * v, 0));
  return norm > 0 ? vec.map((v) => v / norm) : vec;
}

/** pgvector text input, bound as a parameter and cast with ::vector. */
export function toPgVector(vec: number[]): string {
  return `[${vec.join(",")}]`;
}
