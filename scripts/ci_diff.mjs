import {execFileSync} from 'node:child_process';
const base = process.env.CI_BASE;
if (base && /^[0-9a-f]{40}$/.test(base) && !/^0+$/.test(base)) {
  let exists = false;
  try { execFileSync('git', ['cat-file', '-e', base]); exists = true; } catch { /* initial history */ }
  if (exists) execFileSync('git', ['diff', '--check', base, 'HEAD'], {stdio: 'inherit'});
  else execFileSync('git', ['show', '--format=', '--check', 'HEAD'], {stdio: 'inherit'});
} else execFileSync('git', ['show', '--format=', '--check', 'HEAD'], {stdio: 'inherit'});
