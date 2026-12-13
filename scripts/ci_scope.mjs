// Conservative classifier: unknown files or unavailable history run everything.
import {execFileSync} from 'node:child_process';
import {pathToFileURL} from 'node:url';
export function docsOnly(paths) {
  return paths.length > 0 && paths.every(p =>
    ['README.md', 'AGENTS.md', 'CLAUDE.md', 'LICENSE'].includes(p) ||
    /^(docs\/|\.agents\/skills\/).+\.(md|png|jpg|svg)$/.test(p));
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  let full = true;
  try {
    const base = process.env.CI_BASE;
    if (base && /^[0-9a-f]{40}$/.test(base) && !/^0+$/.test(base)) {
      const files = execFileSync('git', ['diff', '--name-only', '-z', base, 'HEAD'], {encoding: 'utf8'}).split('\0').filter(Boolean);
      full = !docsOnly(files);
    }
  } catch { /* Missing history must never skip tests. */ }
  console.log(`full=${full}`);
}
