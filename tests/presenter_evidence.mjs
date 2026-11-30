import assert from 'node:assert/strict';

// Start after sign-in. Exercise the original release files through the same HTTP service as the room.
export async function checkPresenterEvidence(page, enter) {
  const room = new URL('/#presentation/team', page.url()).href;
  await page.goto(room + '/evidence/spark');
  const spark = page.locator('#pr-proof-spark');
  const measurements = [
    ['spark', '111 of 128', 2],
    ['later', '353 of 1,024', 3],
    ['corpus', '5,159', 3],
    ['cases', '6 of 6', 6],
    ['readers', '19 of 1,032', 3],
    ['training', '800 of 1,260', 2]
  ];
  for (const [key, headline, rows] of measurements) {
    const result = page.locator('#pr-proof-' + key);
    await result.locator('.pr-proof-number').filter({hasText: headline}).waitFor({state: 'attached'});
    assert.equal(await result.locator('tbody tr').count(), rows);
  }
  assert.equal(await page.locator('.pr-proof').count(), measurements.length);
  assert.equal(await page.locator('.pr-proof a').count(), 1, 'One optional raw download accompanies the in-room candidate comparison.');
  await spark.locator('tbody').waitFor();
  const matrix = await spark.locator('tbody tr').evaluateAll(rows =>
    rows.map(row => Array.from(row.cells, cell => cell.textContent)));
  assert.deepEqual(matrix, [['Spam', '111', '17'], ['Ordinary', '1', '903']]);
  const cases = page.locator('#pr-proof-cases tbody');
  assert.match(await cases.textContent(), /did not appear in the recorded requests/);
  assert.match(await cases.textContent(), /Row 2549/);
  assert.match(await cases.textContent(), /Insufficient evidence, 0 citations/);
  assert.match(await cases.textContent(), /Quotation remained available. Retry succeeded/);

  const source = '**/public/spark-results.json';
  await page.route(source, route => route.fulfill({status: 503, body: ''}));
  try {
    await page.reload();
    const gate = page.getByLabel('Team password');
    const retry = spark.getByRole('button', {name: 'Retry evidence'});
    await gate.or(retry).first().waitFor();
    if (await gate.isVisible()) await enter();
    await retry.waitFor();
    await page.locator('#pr-proof-later .pr-proof-number').filter({hasText: '353 of 1,024'}).waitFor({state: 'attached'});
    assert.equal(await spark.locator('tbody').count(), 0);
  } finally {
    await page.unroute(source);
  }
  await spark.getByRole('button', {name: 'Retry evidence'}).click();
  await spark.locator('.pr-proof-number').filter({hasText: '111 of 128'}).waitFor();
  assert.equal(await spark.locator('tbody tr').count(), 2);
  assert.equal(await spark.getByRole('button', {name: 'Retry evidence'}).isVisible(), false);
  await page.goto(room);
}
