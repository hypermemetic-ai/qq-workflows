import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const repo = fileURLToPath(new URL('..', import.meta.url));
const root = mkdtempSync(join(tmpdir(), 'skills-'));
const env = { ...process.env, HOME: root, CODEX_HOME: join(root, 'codex'), CLAUDE_CONFIG_DIR: join(root, 'claude') };
const lead = join(root, 'lead'), worker = join(root, 'delegate');
const install = (cwd, ...args) => spawnSync('python3', ['-IB', join(repo, 'scripts/install-skills.py'), ...args],
  { cwd, env, encoding: 'utf8' });
try {
  const git = (...args) => execFileSync('git', args, { cwd: root, env });
  git('init', '-q', '-b', 'main', lead);
  git('-C', lead, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'base', '--allow-empty');
  git('-C', lead, 'worktree', 'add', '-q', '--detach', worker);
  assert.notEqual(install(lead, '--check').status, 0);
  for (const result of [install(lead), install(worker), install(worker, '--check')]) {
    assert.equal(result.status, 0, result.stderr);
  }
  for (const home of [env.CODEX_HOME, env.CLAUDE_CONFIG_DIR]) {
    for (const name of ['character-modeling-architect', '3sen-animation', '3sen-effects', 't3-openspec-architect']) {
      const directory = join(home, 'skills', name);
      const skill = readFileSync(join(directory, 'SKILL.md'), 'utf8');
      assert.ok(skill.startsWith('---\nname: ' + name + '\ndescription: '));
      for (const [, path] of skill.matchAll(/\]\((references\/[^)#]+)/g)) {
        assert.ok(readFileSync(join(directory, path)).length, path);
      }
    }
    const refs = join(home, 'skills/character-modeling-architect/references');
    assert.equal(realpathSync(join(refs, 'handbook')), realpathSync(join(repo, 'docs/modeling')));
    assert.equal(realpathSync(join(refs, 'creative-review.md')), realpathSync(join(repo, 'docs/creative-review.md')));
  }
  const custom = join(root, 'custom'), conflict = join(custom, '3sen-animation');
  mkdirSync(custom);
  writeFileSync(conflict, 'unrelated');
  assert.notEqual(install(worker, custom).status, 0);
  assert.equal(readFileSync(conflict, 'utf8'), 'unrelated');
} finally {
  rmSync(root, { recursive: true, force: true });
}
