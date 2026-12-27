// A reporter of mocha which leaves what each of its tests did in the shape of jest's `--json`, for node_tests.py.
const fs = require('node:fs');
const { createRequire } = require('node:module');

const Spec = createRequire(process.argv[1])('mocha').reporters.Spec; // mocha's own: it prints as usual

class Json extends Spec {
  constructor(runner, options) {
    super(runner, options);
    this.said = new Map(); // by test: a hook may fail after it passed
    runner.on('pass', (test) => this.add(test, 'passed'));
    runner.on('fail', (test, err) => this.failed(test, err));
    runner.on('pending', (test) => this.add(test, 'pending'));
    runner.on('end', () => this.write(options));
  }

  failed(test, err) {
    const said = String((err && (err.stack || err.message)) || err);
    for (const one of stoppedBy(test)) this.add(one, 'failed', said);
  }

  add(test, status, said = '') {
    const names = namesOf(test);
    this.said.set(test, {
      file: test.file || '',
      ancestorTitles: names.slice(0, -1),
      title: names[names.length - 1],
      status,
      duration: typeof test.duration === 'number' ? test.duration : null,
      failureMessages: said ? [said] : [],
    });
  }

  write(options) {
    const given = (options && (options.reporterOptions || options.reporterOption)) || {};
    if (!given.output) return;
    const files = new Map();
    for (const { file, ...one } of this.said.values()) files.set(file, [...(files.get(file) || []), one]);
    const testResults = [...files].map(([name, assertionResults]) => ({ name, assertionResults }));
    fs.writeFileSync(given.output, JSON.stringify({ testResults }));
  }
}

// The tests that a failure is of: itself, or those a hook was for.
function stoppedBy(test) {
  if (test.type !== 'hook') return [test];
  const waited = test.ctx && test.ctx.currentTest; // of a `beforeEach` or an `afterEach`
  if (waited && waited.titlePath) return [waited];
  const all = [];
  if (test.parent && test.parent.eachTest) test.parent.eachTest((one) => all.push(one)); // of a `before` or an `after`
  return all.length ? all : [test]; // what a worker of `--parallel` sends is no more than its own names
}

function namesOf(test) {
  return typeof test.titlePath === 'function' ? test.titlePath() : [test.title || 'a hook'];
}

module.exports = Json;
