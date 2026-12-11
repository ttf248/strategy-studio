import type { DcaTransaction } from "./api-types/dca";
import type { DcaRecordView } from "./dca-workspace";

export const DCA_RECORD_PAGE_SIZE = 10;
export function initialDcaRecordView(): DcaRecordView {
  return { filter: "all", page: 1, expanded: [], selectedSequence: null };
}

/** 图上点位可来自任意日期：解除旧筛选，定位倒序页码，展开指定计划。 */
export function revealDcaRecord(transactions: Pick<DcaTransaction, "sequence">[], sequence: number, previous: DcaRecordView): DcaRecordView {
  const index = [...transactions].reverse().findIndex((row) => row.sequence === sequence);
  if (index < 0) return previous;
  return { filter: "all", page: Math.floor(index / DCA_RECORD_PAGE_SIZE) + 1,
    expanded: [...new Set([...previous.expanded, sequence])], selectedSequence: sequence };
}
