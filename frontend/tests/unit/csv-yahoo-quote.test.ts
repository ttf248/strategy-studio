import assert from "node:assert/strict";
import test from "node:test";

// Node 原生类型擦除要求显式扩展名；项目 tsc 使用 bundler 解析且不允许该写法。
// @ts-expect-error 仅用于兼容直接执行此测试文件。
import * as csvYahooQuote from "../../src/lib/csv-yahoo-quote.ts";

const {
  buildCsvMembersPayload,
  isIndexSymbol,
  mapSymbolToMarket,
  mapYahooQuoteToMembers,
  parseCsvLine,
  parseCsvText,
  parseYahooQuoteCsv,
} = csvYahooQuote;
type YahooQuoteRow = csvYahooQuote.YahooQuoteRow;

test("parseCsvLine: 基础逗号分隔与首尾空白", () => {
  assert.deepEqual(parseCsvLine("a,b,c"), ["a", "b", "c"]);
  assert.deepEqual(parseCsvLine("  03888.HK , 金山 , 港股 "), [
    "  03888.HK ",
    " 金山 ",
    " 港股 ",
  ]);
});

test("parseCsvLine: 双引号包裹字段与转义双引号", () => {
  assert.deepEqual(
    parseCsvLine('"03888.HK","金山, 软件","港股"'),
    ["03888.HK", "金山, 软件", "港股"],
  );
  assert.deepEqual(parseCsvLine('"He said ""hi""","x"'), ['He said "hi"', "x"]);
});

test("parseCsvLine: 空字段", () => {
  assert.deepEqual(parseCsvLine(",a,,"), ["", "a", "", ""]);
});

test("parseCsvText: 多行 + CRLF + BOM", () => {
  const text = '\uFEFF"代码","名称"\r\n"03888.HK","金山"\r\n"600999.SH","招商证券"';
  const records = parseCsvText(text);
  assert.equal(records.length, 3);
  assert.equal(records[0][0], "代码");
  assert.equal(records[1][0], "03888.HK");
  assert.equal(records[1][1], "金山");
  assert.equal(records[2][0], "600999.SH");
});

test("parseCsvText: 末尾无换行仍能解析最后一行", () => {
  const records = parseCsvText('"a","b"\n"c","d"');
  assert.deepEqual(records, [
    ["a", "b"],
    ["c", "d"],
  ]);
});

test("parseYahooQuoteCsv: 列顺序无关, 数据行定位", () => {
  const text = [
    '"市场","名称","代码"',
    '"港股","金山软件","03888.HK"',
    '"美股","苹果","AAPL.US"',
  ].join("\n");
  const result = parseYahooQuoteCsv(text);
  assert.equal(result.error, undefined);
  assert.equal(result.codeColumnIndex, 2);
  assert.equal(result.nameColumnIndex, 1);
  assert.equal(result.marketColumnIndex, 0);
  assert.equal(result.totalDataRows, 2);
  assert.equal(result.skippedEmptyRows, 0);
  assert.deepEqual(result.rows[0], {
    rowNumber: 2,
    symbol: "03888.HK",
    name: "金山软件",
    marketLabel: "港股",
  });
});

test("parseYahooQuoteCsv: 找不到「代码」列返回 error 而不抛异常", () => {
  const result = parseYahooQuoteCsv('"名称","市场"\n"金山","港股"');
  assert.ok(result.error);
  assert.equal(result.error?.message, "找不到「代码」列，请使用 Yahoo Finance 富报价导出。");
  assert.equal(result.rows.length, 0);
});

test("parseYahooQuoteCsv: 缺失「名称」「市场」列也能工作", () => {
  const result = parseYahooQuoteCsv('"代码"\n"03888.HK"\n"600999.SH"');
  assert.equal(result.error, undefined);
  assert.equal(result.totalDataRows, 2);
  assert.equal(result.rows[0].name, "");
  assert.equal(result.rows[0].marketLabel, "");
});

test("parseYahooQuoteCsv: 空「代码」行被跳过", () => {
  const text = '"代码","名称"\n"03888.HK","金山"\n,"空行"\n"600999.SH","招商"';
  const result = parseYahooQuoteCsv(text);
  assert.equal(result.totalDataRows, 2);
  assert.equal(result.skippedEmptyRows, 1);
});

test("parseYahooQuoteCsv: 文件为空返回友好提示", () => {
  const result = parseYahooQuoteCsv("");
  assert.ok(result.error);
  assert.match(result.error?.message ?? "", /CSV 内容为空/);
});

test("mapSymbolToMarket: 后缀映射覆盖港/A/美/北交所/韩/日", () => {
  assert.deepEqual(mapSymbolToMarket("03888.HK"), { marketCode: "HK", exchange: "HKG" });
  assert.deepEqual(mapSymbolToMarket("600999.SH"), { marketCode: "CN", exchange: "SHH" });
  assert.deepEqual(mapSymbolToMarket("000333.SZ"), { marketCode: "CN", exchange: "SHZ" });
  assert.deepEqual(mapSymbolToMarket("899050.BJ"), { marketCode: "CN", exchange: "BSE" });
  assert.deepEqual(mapSymbolToMarket("AAPL.US"), { marketCode: "US", exchange: "NMS" });
  assert.deepEqual(mapSymbolToMarket(".KOSPI.KR"), { marketCode: "KR", exchange: "KSC" });
  assert.deepEqual(mapSymbolToMarket("7203.T"), { marketCode: "", exchange: "" });
});

test("mapSymbolToMarket: 忽略大小写", () => {
  assert.deepEqual(mapSymbolToMarket("aapl.us"), { marketCode: "US", exchange: "NMS" });
});

test("isIndexSymbol: 以 . 开头的代码视为指数", () => {
  assert.equal(isIndexSymbol(".SPX.US"), true);
  assert.equal(isIndexSymbol(".KOSPI.KR"), true);
  assert.equal(isIndexSymbol("AAPL.US"), false);
  assert.equal(isIndexSymbol("03888.HK"), false);
});

test("mapYahooQuoteToMembers: 名称为空回退 symbol, rank 倒序", () => {
  const rows: YahooQuoteRow[] = [
    { rowNumber: 2, symbol: "03888.HK", name: "金山软件", marketLabel: "港股" },
    { rowNumber: 3, symbol: "AAPL.US", name: "", marketLabel: "美股" },
  ];
  const mapped = mapYahooQuoteToMembers(rows);
  assert.equal(mapped[0].name, "金山软件");
  assert.equal(mapped[0].rank, 2);
  assert.equal(mapped[1].name, "AAPL.US");
  assert.equal(mapped[1].rank, 1);
  assert.equal(mapped[0].marketCode, "HK");
  assert.equal(mapped[1].marketCode, "US");
});

test("mapYahooQuoteToMembers: 重复 symbol 标记 duplicateOf", () => {
  const rows: YahooQuoteRow[] = [
    { rowNumber: 2, symbol: "AAPL.US", name: "苹果", marketLabel: "美股" },
    { rowNumber: 3, symbol: "AAPL.US", name: "苹果公司", marketLabel: "美股" },
  ];
  const mapped = mapYahooQuoteToMembers(rows);
  assert.equal(mapped[0].duplicateOf, undefined);
  assert.equal(mapped[1].duplicateOf, "AAPL.US");
});

test("mapYahooQuoteToMembers: 指数识别标记 isIndex", () => {
  const rows: YahooQuoteRow[] = [
    { rowNumber: 2, symbol: ".SPX.US", name: "标普500", marketLabel: "美股" },
    { rowNumber: 3, symbol: "AAPL.US", name: "苹果", marketLabel: "美股" },
  ];
  const mapped = mapYahooQuoteToMembers(rows);
  assert.equal(mapped[0].isIndex, true);
  assert.equal(mapped[1].isIndex, false);
});

test("buildCsvMembersPayload: 按 include 过滤并生成 snake_case 字段", () => {
  const rows: YahooQuoteRow[] = [
    { rowNumber: 2, symbol: "03888.HK", name: "金山软件", marketLabel: "港股" },
    { rowNumber: 3, symbol: ".SPX.US", name: "标普500", marketLabel: "美股" },
    { rowNumber: 4, symbol: "AAPL.US", name: "苹果", marketLabel: "美股" },
  ];
  const mapped = mapYahooQuoteToMembers(rows);
  const include = [true, false, true];
  const payload = buildCsvMembersPayload(mapped, include);
  assert.equal(payload.length, 2);
  assert.deepEqual(payload[0], {
    symbol: "03888.HK",
    source_symbol: "03888.HK",
    name: "金山软件",
    market_code: "HK",
    exchange: "HKG",
    rank: 3,
  });
  assert.deepEqual(payload[1], {
    symbol: "AAPL.US",
    source_symbol: "AAPL.US",
    name: "苹果",
    market_code: "US",
    exchange: "NMS",
    rank: 1,
  });
});

test("buildCsvMembersPayload: include 全 false 返回空数组", () => {
  const rows: YahooQuoteRow[] = [
    { rowNumber: 2, symbol: "03888.HK", name: "金山软件", marketLabel: "港股" },
  ];
  const mapped = mapYahooQuoteToMembers(rows);
  const payload = buildCsvMembersPayload(mapped, [false]);
  assert.deepEqual(payload, []);
});

test("buildCsvMembersPayload: 即使重复行被勾选也只提交第一个 symbol", () => {
  const mapped = mapYahooQuoteToMembers([
    { rowNumber: 2, symbol: "aapl.us", name: "苹果", marketLabel: "美股" },
    { rowNumber: 3, symbol: "AAPL.US", name: "苹果重复", marketLabel: "美股" },
  ]);

  const payload = buildCsvMembersPayload(mapped, [true, true]);

  assert.deepEqual(payload.map((item) => item.symbol), ["AAPL.US"]);
  assert.equal(payload[0]?.name, "苹果");
});

test("end-to-end: 解析真实 CSV 风格文本并提取成员", () => {
  const csv = [
    '"代码","名称","市场","最新价"',
    '"03888.HK","金山软件","港股","25.200"',
    '"600999.SH","招商证券","上海","18.94"',
    '".SPX.US","标普500","美股","7443.28"',
    '"SKHY.US","SK海力士","美股","151.160"',
    '""',
  ].join("\n");

  const result = parseYahooQuoteCsv(csv);
  assert.equal(result.error, undefined);
  assert.equal(result.totalDataRows, 4);
  assert.equal(result.skippedEmptyRows, 1);

  const mapped = mapYahooQuoteToMembers(result.rows);
  const include = mapped.map((row) => !(row.isIndex || !row.hasName));
  const payload = buildCsvMembersPayload(mapped, include);

  assert.equal(payload.length, 3);
  assert.equal(payload.map((item) => item.symbol).join(","), "03888.HK,600999.SH,SKHY.US");
  assert.deepEqual(
    payload.map((item) => item.market_code),
    ["HK", "CN", "US"],
  );
  assert.deepEqual(
    payload.map((item) => item.exchange),
    ["HKG", "SHH", "NMS"],
  );
});
