import {test} from 'node:test';
import assert from 'node:assert/strict';
import {docsOnly} from '../scripts/ci_scope.mjs';
test('Only explicitly recognized documentation can skip runtime checks', () => {
  assert.equal(docsOnly(['README.md', 'docs/DEPLOYMENT.md', '.agents/skills/foo/SKILL.md']), true);
  for (const p of ['VERSION', 'scripts/install.py', 'src/test.md', '.github/workflows/release.yml',
                    '.gitea/workflows/offline-tests.yml', 'tests/test_install.py', 'Makefile', 'docs/example.py']) {
    assert.equal(docsOnly(['README.md', p]), false, p);
  }
  assert.equal(docsOnly([]), false);
});
