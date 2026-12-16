import {test, expect} from 'vitest';
import {modifyYaml} from '../../common/utils/modifyYaml';
import {join} from 'node:path';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {parse} from 'yaml';

test('test write yaml', () => {
  const dir = join(__dirname, '../../../node_modules/.cache/preload-test');
  mkdirSync(dir, {recursive: true});
  const yamlPath = join(dir, 'deploy.yaml');
  writeFileSync(yamlPath, 'Deploy:\n  Git:\n    Branch: master\n');
  modifyYaml(yamlPath, {Branch: 'dev'});
  const newYamlConfig1 = parse(readFileSync(yamlPath, 'utf8'));
  expect(newYamlConfig1.Deploy.Git.Branch).toBe('dev');
  modifyYaml(yamlPath, {Branch: 'master'});
  const newYamlConfig2 = parse(readFileSync(yamlPath, 'utf8'));
  expect(newYamlConfig2.Deploy.Git.Branch).toBe('master');
});
