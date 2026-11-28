import test from "node:test";
import assert from "node:assert/strict";
import { initialDcaRecordView, revealDcaRecord } from "../../src/lib/dca-record-navigation";

test("从较早的交易点进入记录时解除筛选并定位倒序页，已有展开保留", () => {
  const rows = Array.from({ length: 25 }, (_, i) => ({ sequence: i + 1 }));
  const before = { ...initialDcaRecordView(), filter: "skipped", page: 1, expanded: [24] };
  const result = revealDcaRecord(rows, 2, before);
  assert.equal(result.page, 3);
  assert.equal(result.filter, "all");
  assert.deepEqual(result.expanded, [24, 2]);
  assert.equal(result.selectedSequence, 2);
  assert.equal(before.filter, "skipped");
  assert.deepEqual(revealDcaRecord(rows, 2, result).expanded, [24, 2]);
  assert.equal(revealDcaRecord(rows, 26, result), result);
});
