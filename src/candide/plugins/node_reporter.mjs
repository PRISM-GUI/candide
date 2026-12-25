// A reporter of `node --test`: one line of JSON for each test that ended, for node_tests.py.
export default async function* tell(events) {
  for await (const { type, data } of events) {
    if (type !== 'test:pass' && type !== 'test:fail') continue;
    const error = data.details?.error;
    const cause = error?.cause;
    yield JSON.stringify({
      name: data.name,
      nesting: data.nesting,
      file: data.file ?? data.name,
      line: data.line ?? 0,
      ok: type === 'test:pass',
      left_out: data.skip !== undefined || data.todo !== undefined,
      group: data.details?.type === 'suite',
      ms: data.details?.duration_ms ?? 0,
      failure: error?.failureType ?? '',
      said: error ? String(cause?.stack ?? cause?.message ?? cause ?? error.message) : '',
    }) + '\n';
  }
}
