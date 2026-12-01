// Go-live U1 (hardening U15): the one file reader both import dialogs use.
// Its guards refuse by name and size before reading a byte and by row count
// before the dialog sends anything; the parse itself must give a CSV and the
// matching .xlsx the same rows, and must never touch Object.prototype.
import { File as NodeFile } from "node:buffer";
import * as XLSX from "xlsx";
import { describe, expect, it, vi } from "vitest";
import {
  FILE_TOO_LARGE_MESSAGE,
  MAX_SPREADSHEET_BYTES,
  MAX_SPREADSHEET_ROWS,
  SPREADSHEET_ACCEPT,
  UNSUPPORTED_FILE_MESSAGE,
  cellNumber,
  cellText,
  cellTime,
  checkSpreadsheetFile,
  readSpreadsheetRows,
} from "@/lib/spreadsheet";

// jsdom's File has no arrayBuffer(); every browser's does, and so does Node's.
function fileOf(name: string, content: string | ArrayBuffer): File {
  const part = typeof content === "string" ? content : new Uint8Array(content);
  return new NodeFile([part], name) as unknown as File;
}

function csvOfRows(count: number): string {
  const lines = ["name,grade"];
  for (let i = 1; i <= count; i += 1) lines.push(`Test Pupil ${i},G${(i % 8) + 1}`);
  return lines.join("\n");
}

function xlsxOf(aoa: unknown[][], sheetName = "Sheet1"): ArrayBuffer {
  const workbook = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(workbook, XLSX.utils.aoa_to_sheet(aoa), sheetName);
  return XLSX.write(workbook, { type: "array", bookType: "xlsx" }) as ArrayBuffer;
}

describe("file type", () => {
  it("accepts .xlsx and .csv in any case, and the input offers only those", () => {
    expect(checkSpreadsheetFile({ name: "pupils.xlsx", size: 10 })).toBe("xlsx");
    expect(checkSpreadsheetFile({ name: "PUPILS.CSV", size: 10 })).toBe("csv");
    expect(SPREADSHEET_ACCEPT.split(",").sort()).toEqual([".csv", ".xlsx"]);
  });

  it("refuses .xls with the instruction to re-save, before reading it", async () => {
    const xls = { name: "pupils.xls", size: 10, arrayBuffer: vi.fn() } as unknown as File;
    await expect(readSpreadsheetRows(xls)).rejects.toThrow(
      new Error("Save the file as .xlsx or .csv first"),
    );
    expect(xls.arrayBuffer).not.toHaveBeenCalled();
    expect(UNSUPPORTED_FILE_MESSAGE).toBe("Save the file as .xlsx or .csv first");
  });

  it("refuses other types and names with no extension the same way", () => {
    for (const name of ["pupils.XLS", "pupils.ods", "pupils.numbers", "csv", "pupils"]) {
      expect(() => checkSpreadsheetFile({ name, size: 10 })).toThrow(UNSUPPORTED_FILE_MESSAGE);
    }
  });
});

describe("caps", () => {
  it("refuses a 3 MB file before parsing it, naming the cap", async () => {
    const big = {
      name: "pupils.xlsx",
      size: 3 * 1024 * 1024,
      arrayBuffer: vi.fn(),
    } as unknown as File;
    await expect(readSpreadsheetRows(big)).rejects.toThrow(FILE_TOO_LARGE_MESSAGE);
    expect(FILE_TOO_LARGE_MESSAGE).toContain("2 MB");
    expect(big.arrayBuffer).not.toHaveBeenCalled();
  });

  it("takes a file of exactly 2 MB", () => {
    expect(checkSpreadsheetFile({ name: "pupils.csv", size: MAX_SPREADSHEET_BYTES })).toBe("csv");
  });

  it("refuses a 501-row sheet with the cap in the message", async () => {
    await expect(
      readSpreadsheetRows(fileOf("pupils.csv", csvOfRows(MAX_SPREADSHEET_ROWS + 1))),
    ).rejects.toThrow(/501 rows.*limit of 500 rows/);

    const aoa: unknown[][] = [["name", "grade"]];
    for (let i = 1; i <= MAX_SPREADSHEET_ROWS + 1; i += 1) aoa.push([`Test Pupil ${i}`, "G1"]);
    await expect(readSpreadsheetRows(fileOf("pupils.xlsx", xlsxOf(aoa)))).rejects.toThrow(
      /limit of 500 rows/,
    );
  });

  it("takes 500 rows, and blank lines do not count towards the cap", async () => {
    const csv = `${csvOfRows(MAX_SPREADSHEET_ROWS)}\n,\n\n,\n`;
    const rows = await readSpreadsheetRows(fileOf("pupils.csv", csv));
    expect(rows).toHaveLength(MAX_SPREADSHEET_ROWS);
  });
});

describe("parsing", () => {
  // The same table, once as a UTF-8 CSV with a BOM (as Excel's "CSV UTF-8"
  // export writes it) and once as an .xlsx written by SheetJS.
  const header = [
    "name", "grade", "parent_name", "parent_phone", "parent_email",
    "home_address", "home_lat", "home_lng", "pickup_time",
  ];
  const body = [
    ["Pupil, Test One", "Grade 3", "Parent, Test A", "+254700111222", "a@saferide.test",
      "12 Sample Lane, Testville", "-1.2820", "36.7780", "06:45"],
    ['Test "Two" Pupil', "Grade 4", "Test Parent B", "0712345678", "b@saferide.test",
      "Flat 3, 4 Example Road", "", "", "07:00"],
  ];
  const csvCell = (cell: string) =>
    /[",\n]/.test(cell) ? `"${cell.replace(/"/g, '""')}"` : cell;
  const csv = `﻿${[header, ...body].map((row) => row.map(csvCell).join(",")).join("\r\n")}\r\n`;

  it("reads a CSV's cells as written: BOM dropped, quoted commas and quotes kept", async () => {
    const rows = await readSpreadsheetRows(fileOf("pupils.csv", csv));
    expect(rows).toEqual([
      {
        name: "Pupil, Test One", grade: "Grade 3", parent_name: "Parent, Test A",
        parent_phone: "+254700111222", parent_email: "a@saferide.test",
        home_address: "12 Sample Lane, Testville", home_lat: "-1.2820", home_lng: "36.7780",
        pickup_time: "06:45",
      },
      {
        name: 'Test "Two" Pupil', grade: "Grade 4", parent_name: "Test Parent B",
        parent_phone: "0712345678", parent_email: "b@saferide.test",
        home_address: "Flat 3, 4 Example Road", home_lat: "", home_lng: "",
        pickup_time: "07:00",
      },
    ]);
  });

  it("reads a UTF-8 CSV without a BOM as UTF-8, keeping names with diacritics", async () => {
    // Kikuyu names carry ũ and ĩ. Excel's plain "CSV" and most other tools
    // write UTF-8 without a BOM; read as bytes, SheetJS would take it for
    // Latin-1 and garble every such name.
    const text = "name,parent_name,home_address\nWanjirũ Kĩmani,Test Parent Ũ,1 Sample Lane\n";
    expect(await readSpreadsheetRows(fileOf("pupils.csv", text))).toEqual([
      { name: "Wanjirũ Kĩmani", parent_name: "Test Parent Ũ", home_address: "1 Sample Lane" },
    ]);
    // The same file with a BOM reads the same, BOM dropped from the header.
    expect(await readSpreadsheetRows(fileOf("pupils.csv", `﻿${text}`))).toEqual([
      { name: "Wanjirũ Kĩmani", parent_name: "Test Parent Ũ", home_address: "1 Sample Lane" },
    ]);
  });

  it("still reads a CSV saved in the Windows code page (not valid UTF-8)", async () => {
    // Excel's plain "CSV (Comma delimited)" on Windows writes é as the one
    // byte 0xE9, which is not UTF-8: the file is read as bytes, as before.
    const ascii = (s: string) => Array.from(s, (c) => c.charCodeAt(0));
    const bytes = new Uint8Array([...ascii("name,grade\nRen"), 0xe9, ...ascii("e Test,G1\n")]);
    expect(await readSpreadsheetRows(fileOf("pupils.csv", bytes.buffer))).toEqual([
      { name: "Renée Test", grade: "G1" },
    ]);
  });

  it("gives the CSV and the matching .xlsx the same rows", async () => {
    const fromCsv = await readSpreadsheetRows(
      fileOf("pupils.csv", csv),
    );
    const fromXlsx = await readSpreadsheetRows(fileOf("pupils.xlsx", xlsxOf([header, ...body])));
    expect(fromXlsx).toEqual(fromCsv);
  });

  it("reads only the first sheet", async () => {
    const workbook = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(workbook, XLSX.utils.aoa_to_sheet([["address"], ["First"]]), "A");
    XLSX.utils.book_append_sheet(workbook, XLSX.utils.aoa_to_sheet([["address"], ["Second"]]), "B");
    const data = XLSX.write(workbook, { type: "array", bookType: "xlsx" }) as ArrayBuffer;
    expect(await readSpreadsheetRows(fileOf("stops.xlsx", data))).toEqual([{ address: "First" }]);
  });

  it("leaves Object.prototype unchanged for __proto__ sheet and cell names", async () => {
    const before = Object.getOwnPropertyNames(Object.prototype).sort();
    const toString = Object.prototype.toString;

    const aoa = [
      ["__proto__", "constructor", "prototype", "name"],
      ["polluted", "polluted", "polluted", "Test Pupil"],
    ];
    for (const sheetName of ["__proto__", "constructor", "Sheet1"]) {
      const rows = await readSpreadsheetRows(fileOf("pupils.xlsx", xlsxOf(aoa, sheetName)));
      expect(rows).toHaveLength(1);
      expect(Object.getPrototypeOf(rows[0])).toBe(Object.prototype);
      expect(rows[0].name).toBe("Test Pupil");
    }
    const csvRows = await readSpreadsheetRows(
      fileOf("pupils.csv", "__proto__,constructor,name\npolluted,polluted,Test Pupil\n"),
    );
    expect(csvRows[0].name).toBe("Test Pupil");

    expect(Object.getOwnPropertyNames(Object.prototype).sort()).toEqual(before);
    expect(Object.prototype.toString).toBe(toString);
    expect(({} as Record<string, unknown>).polluted).toBeUndefined();
  });
});

// Real school files are typed by Excel: the cells a dialog reads must come
// out as the strings its fields expect, whatever type the cell had.
describe("cell values", () => {
  it("cellText trims text and writes a number with all its digits", () => {
    expect(cellText("  Grade 3 ")).toBe("Grade 3");
    expect(cellText(3)).toBe("3");
    expect(cellText(254700111222)).toBe("254700111222");
    expect(cellText(true)).toBe("true");
    for (const blank of [null, undefined, "", "   "]) expect(cellText(blank)).toBeNull();
  });

  it("cellTime reads H:MM text and day fractions as HH:MM, to the nearest minute", () => {
    expect(cellTime("6:45")).toBe("06:45");
    expect(cellTime(" 07:05 ")).toBe("07:05");
    expect(cellTime(0.28125)).toBe("06:45");
    expect(cellTime(0.2847222)).toBe("06:50"); // 06:49:59.98
    expect(cellTime(0)).toBe("00:00");
    expect(cellTime("")).toBeNull();
  });

  it("cellTime leaves anything else as written, for the dialog's check to refuse", () => {
    expect(cellTime("7.45")).toBe("7.45");
    expect(cellTime(6.45)).toBe("6.45");
    expect(cellTime(7)).toBe("7");
    expect(cellTime("25:00")).toBe("25:00");
    expect(cellTime("quarter to seven")).toBe("quarter to seven");
  });

  it("cellNumber gives a finite number or null", () => {
    expect(cellNumber("-1.2820")).toBe(-1.282);
    expect(cellNumber(36.778)).toBe(36.778);
    for (const bad of [null, "", " ", "abc", "1e999"]) expect(cellNumber(bad)).toBeNull();
  });

  it("reads Excel's typed cells: times as HH:MM, dates and padded phones as shown", async () => {
    const sheet = XLSX.utils.aoa_to_sheet([
      ["grade", "phone", "padded_phone", "pickup", "date_time", "date", "decimal"],
      [3, 254700111222, 712345678, 0.28125, 45000.75, 45000, 6.45],
    ]);
    sheet.C2.z = "0000000000"; // shows 0712345678
    sheet.D2.z = "hh:mm";
    sheet.E2.z = "yyyy-mm-dd hh:mm";
    sheet.F2.z = "yyyy-mm-dd";
    const workbook = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(workbook, sheet, "Sheet1");
    const data = XLSX.write(workbook, { type: "array", bookType: "xlsx" }) as ArrayBuffer;

    const [row] = await readSpreadsheetRows(fileOf("pupils.xlsx", data));
    expect(row).toEqual({
      grade: "3", // an integer shown as its own digits reads as that text
      phone: 254700111222, // shown as "2.547E+11" in General: the number stays
      padded_phone: "0712345678",
      pickup: "06:45",
      date_time: "18:00",
      date: "2023-03-15", // a date alone reads as shown, not as a time
      decimal: 6.45,
    });
    expect(cellText(row.grade)).toBe("3");
    expect(cellText(row.phone)).toBe("254700111222");
    expect(cellTime(row.date)).toBe("2023-03-15");
  });
});
