import { File as NodeFile } from "node:buffer";
import * as XLSX from "xlsx";
import { describe, expect, it } from "vitest";
import {
  PLANNER_STOPS_CAP,
  importPlannerRows,
  type PlannerCsvRow,
} from "@/features/admin/components/PlannerCsvDialog";
import { UNSUPPORTED_FILE_MESSAGE, readSpreadsheetRows } from "@/lib/spreadsheet";

const emptyStarter: PlannerCsvRow[] = [{ address: "", pickup_time: "" }];

describe("importPlannerRows", () => {
  it("maps headers case-insensitively (trims and normalises spacing)", () => {
    const result = importPlannerRows(
      [
        { Address: "Yaya Centre, Nairobi", " PICKUP_TIME ": "06:45", LAT: "", Lng: "" },
        { Address: "Sarit Centre, Westlands", " PICKUP_TIME ": "", LAT: "-1.2606", Lng: "36.8028" },
      ],
      emptyStarter,
    );
    expect(result.errors).toEqual([]);
    expect(result.added).toBe(2);
    expect(result.rows).toEqual([
      { address: "Yaya Centre, Nairobi", pickup_time: "06:45", lat: null, lng: null },
      { address: "Sarit Centre, Westlands", pickup_time: "", lat: -1.2606, lng: 36.8028 },
    ]);
  });

  it("rejects a bad pickup_time without blocking valid rows", () => {
    const result = importPlannerRows(
      [
        { address: "Stop A", pickup_time: "7.45" }, // not a time
        { address: "Stop B", pickup_time: "07:45" },
      ],
      emptyStarter,
    );
    expect(result.added).toBe(1);
    expect(result.rows).toEqual([{ address: "Stop B", pickup_time: "07:45", lat: null, lng: null }]);
    expect(result.errors).toEqual(['Row 2: pickup_time must be HH:MM (got "7.45")']);
  });

  it("reads H:MM text and Excel time values as HH:MM (go-live U1)", () => {
    const result = importPlannerRows(
      [
        { address: "Stop A", pickup_time: "7:45" },
        { address: "Stop B", pickup_time: 0.28125 }, // 06:45 as a fraction of a day
        { address: "Stop C", pickup_time: 6.45 }, // a decimal, not a time
      ],
      emptyStarter,
    );
    expect(result.rows.map((r) => r.pickup_time)).toEqual(["07:45", "06:45"]);
    expect(result.errors).toEqual(['Row 4: pickup_time must be HH:MM (got "6.45")']);
  });

  it("rejects lat without lng (and vice versa)", () => {
    const result = importPlannerRows(
      [
        { address: "Stop A", lat: "-1.28", lng: "" },
        { address: "Stop B", lat: "", lng: "36.82" },
        { address: "Stop C", lat: "not-a-number", lng: "36.82" },
      ],
      emptyStarter,
    );
    expect(result.added).toBe(0);
    expect(result.errors).toEqual([
      'Row 2: lat and lng must be provided together',
      'Row 3: lat and lng must be provided together',
      'Row 4: lat/lng must be numbers',
    ]);
    // Nothing valid: the single empty starter row is kept.
    expect(result.rows).toEqual(emptyStarter);
  });

  it("requires an address", () => {
    const result = importPlannerRows([{ address: "   ", pickup_time: "06:00" }], emptyStarter);
    expect(result.added).toBe(0);
    expect(result.errors).toEqual(["Row 2: address is required"]);
  });

  it("enforces the total planner cap with a count message", () => {
    const existing: PlannerCsvRow[] = Array.from({ length: PLANNER_STOPS_CAP - 1 }, (_, i) => ({
      address: `Existing ${i + 1}`,
      pickup_time: "",
    }));
    const incoming = [
      { address: "Fits" },
      { address: "Over 1" },
      { address: "Over 2" },
    ];
    const result = importPlannerRows(incoming, existing);
    expect(result.added).toBe(1);
    expect(result.rows).toHaveLength(PLANNER_STOPS_CAP);
    expect(result.rows[PLANNER_STOPS_CAP - 1]).toEqual({
      address: "Fits", pickup_time: "", lat: null, lng: null,
    });
    expect(result.errors).toEqual([
      `2 row(s) skipped: the planner is capped at ${PLANNER_STOPS_CAP} stops`,
    ]);
  });

  it("appends to existing non-empty rows and drops empty starter rows", () => {
    const existing: PlannerCsvRow[] = [
      { address: "Kept stop", pickup_time: "06:30", lat: -1.29, lng: 36.79 },
      { address: "", pickup_time: "" }, // empty row is dropped, not kept
    ];
    const result = importPlannerRows([{ address: "New stop" }], existing);
    expect(result.added).toBe(1);
    expect(result.rows).toEqual([
      { address: "Kept stop", pickup_time: "06:30", lat: -1.29, lng: 36.79 },
      { address: "New stop", pickup_time: "", lat: null, lng: null },
    ]);
  });

  it("replaces the single empty starter row instead of keeping it", () => {
    const result = importPlannerRows([{ address: "Only stop" }], emptyStarter);
    expect(result.rows).toEqual([{ address: "Only stop", pickup_time: "", lat: null, lng: null }]);
  });
});

// Go-live U1: the dialog reads its file through the shared helper (the same
// type, size and row guards as the bulk upload); importPlannerRows and its
// 24-stop cap are unchanged.
describe("planner route files through the shared file reader", () => {
  // jsdom's File has no arrayBuffer(); every browser's does, and so does Node's.
  const fileOf = (name: string, content: string | ArrayBuffer) =>
    new NodeFile(
      [typeof content === "string" ? content : new Uint8Array(content)],
      name,
    ) as unknown as File;
  const table = [
    ["address", "pickup_time", "lat", "lng"],
    ["1 Sample Road, Testville", "06:45", "", ""],
    ["2 Example Avenue, Testville", "07:00", "-1.2606", "36.8028"],
  ];
  const expected: PlannerCsvRow[] = [
    { address: "1 Sample Road, Testville", pickup_time: "06:45", lat: null, lng: null },
    { address: "2 Example Avenue, Testville", pickup_time: "07:00", lat: -1.2606, lng: 36.8028 },
  ];
  const csvOf = (rows: string[][]) =>
    rows.map((r) => r.map((c) => (c.includes(",") ? `"${c}"` : c)).join(",")).join("\n");

  it("imports a .csv route file, keeping HH:MM times as written", async () => {
    const sheetRows = await readSpreadsheetRows(fileOf("stops.csv", csvOf(table)));
    const result = importPlannerRows(sheetRows, emptyStarter);
    expect(result.errors).toEqual([]);
    expect(result.rows).toEqual(expected);
  });

  it("imports the same route file saved as .xlsx", async () => {
    const workbook = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(workbook, XLSX.utils.aoa_to_sheet(table), "Stops");
    const data = XLSX.write(workbook, { type: "array", bookType: "xlsx" }) as ArrayBuffer;
    const result = importPlannerRows(
      await readSpreadsheetRows(fileOf("stops.xlsx", data)),
      emptyStarter,
    );
    expect(result.errors).toEqual([]);
    expect(result.rows).toEqual(expected);
  });

  it("imports an .xlsx whose stop times are Excel time cells", async () => {
    // What Excel saves when "06:45" is typed into a cell: the fraction of a
    // day, shown through a time format. Address cells may be numbers too.
    const sheet = XLSX.utils.aoa_to_sheet([
      ["address", "pickup_time"],
      ["1 Sample Road, Testville", 0.28125],
      [42, 0.3125],
      ["3 Sample Road, Testville", 45000.75], // a date-time: its time of day
    ]);
    sheet.B2.z = "hh:mm";
    sheet.B3.z = "h:mm AM/PM";
    sheet.B4.z = "yyyy-mm-dd hh:mm";
    const workbook = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(workbook, sheet, "Stops");
    const data = XLSX.write(workbook, { type: "array", bookType: "xlsx" }) as ArrayBuffer;
    const result = importPlannerRows(
      await readSpreadsheetRows(fileOf("stops.xlsx", data)),
      emptyStarter,
    );
    expect(result.errors).toEqual([]);
    expect(result.rows).toEqual([
      { address: "1 Sample Road, Testville", pickup_time: "06:45", lat: null, lng: null },
      { address: "42", pickup_time: "07:30", lat: null, lng: null },
      { address: "3 Sample Road, Testville", pickup_time: "18:00", lat: null, lng: null },
    ]);
  });

  it("refuses an .xls route file", async () => {
    await expect(readSpreadsheetRows(fileOf("stops.xls", "x"))).rejects.toThrow(
      new Error(UNSUPPORTED_FILE_MESSAGE),
    );
  });

  it("still caps a longer file at 24 stops", async () => {
    const rows = [["address"], ...Array.from({ length: 30 }, (_, i) => [`${i + 1} Sample Road`])];
    const result = importPlannerRows(
      await readSpreadsheetRows(fileOf("stops.csv", csvOf(rows))),
      emptyStarter,
    );
    expect(result.added).toBe(PLANNER_STOPS_CAP);
    expect(result.errors).toEqual([
      `6 row(s) skipped: the planner is capped at ${PLANNER_STOPS_CAP} stops`,
    ]);
  });
});
