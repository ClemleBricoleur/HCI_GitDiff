/**
 * Quick terminal preview without starting VS Code:
 *   npm run preview                 (uses examples/demo_graph.json)
 *   npm run preview -- other.json
 * Prints the 60x40 pin image, the braille-line text and the 300-byte hex frame.
 */
import * as path from 'path';
import { loadGraph } from '../model/graph';
import { renderGraph } from '../render/graphRenderer';
import { decodeDisplayBytes, toHex } from '../dotpad/pinCanvas';

const file = process.argv[2] ?? path.join(__dirname, '..', '..', 'examples', 'demo_graph.json');
const result = renderGraph(loadGraph(file));
const bytes = result.canvas.toDisplayBytes();

console.log(result.canvas.toAscii());
console.log(`\nBraille line: "${result.text}"`);
console.log(`Frame (${bytes.length} bytes):\n${toHex(bytes)}`);

const roundTrip = decodeDisplayBytes(bytes).toAscii() === result.canvas.toAscii();
console.log(`\nEncode/decode round trip: ${roundTrip ? 'OK' : 'MISMATCH'}`);
process.exitCode = roundTrip ? 0 : 1;
