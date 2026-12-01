import * as XLSX from "xlsx";

/**
 * Reading an import file (go-live U1, after hardening U15): one place both
 * import dialogs use, so the bulk student upload and the planner stops upload
 * take the same file types and the same limits.
 *
 * The guards run in order — type, then size before the file is read, then
 * the row count after parsing — and each refusal is an Error whose message
 * the dialog shows as is. Nothing here sends a request.
 *
 * Real school files are typed by Excel: a grade of 3 or a phone number is a
 * number cell, a pickup time is a fraction of a day. `cellText` and
 * `cellTime` turn any cell into the string a dialog's field expects, so one
 * odd cell can never put a number where the server expects text (its 422
 * would fail the whole chunk with a message the dialog cannot show).
 */

/** The file input's `accept` list; the type guard below allows the same two. */
export const SPREADSHEET_ACCEPT = ".xlsx,.csv";
export const MAX_SPREADSHEET_MB = 2;
export const MAX_SPREADSHEET_BYTES = MAX_SPREADSHEET_MB * 1024 * 1024;
export const MAX_SPREADSHEET_ROWS = 500;

export const UNSUPPORTED_FILE_MESSAGE = "Save the file as .xlsx or .csv first";
export const FILE_TOO_LARGE_MESSAGE =
  `The file is over the ${MAX_SPREADSHEET_MB} MB limit. ` +
  "Split it into smaller files and upload each one.";

export function tooManyRowsMessage(count: number): string {
  return (
    `The file has ${count} rows, over the limit of ${MAX_SPREADSHEET_ROWS} rows per upload. ` +
    "Split it into smaller files and upload each one."
  );
}

/** One data row keyed by the file's header cells, before any normalisation. */
export type SheetRow = Record<string, unknown>;

const MINUTES_PER_DAY = 24 * 60;

/** The time of day of an Excel serial (a date-time, or a time alone as a
 *  fraction of a day) as "HH:MM", rounded to the nearest minute. */
function timeOfDay(serial: number): string {
  const minutes = Math.round((serial - Math.floor(serial)) * MINUTES_PER_DAY) % MINUTES_PER_DAY;
  const hh = String(Math.floor(minutes / 60)).padStart(2, "0");
  const mm = String(minutes % 60).padStart(2, "0");
  return `${hh}:${mm}`;
}

/**
 * A text field's value as a trimmed string, or null when blank. A number cell
 * keeps all its digits: String() writes any integer below 1e21 without an
 * exponent, so a phone stored as 254700111222 reads "254700111222".
 */
export function cellText(value: unknown): string | null {
  if (value == null) return null;
  const text = String(value).trim();
  return text === "" ? null : text;
}

/** A numeric field's value: a finite number, or null when blank or not a number. */
export function cellNumber(value: unknown): number | null {
  const text = cellText(value);
  if (text === null) return null;
  const number = Number(text);
  return Number.isFinite(number) ? number : null;
}

const CLOCK = /^(\d{1,2}):(\d{2})$/;

/**
 * A time field's value as "HH:MM", from "H:MM" or "HH:MM" text or from an
 * Excel time stored as a fraction of a day (0 <= n < 1). A date-time cell
 * already arrives as "HH:MM" (see `readableCells`). Anything else comes back
 * as written, trimmed, for the dialog's own check to refuse; blank is null.
 */
export function cellTime(value: unknown): string | null {
  if (typeof value === "number" && value >= 0 && value < 1) return timeOfDay(value);
  const text = cellText(value);
  if (text === null) return null;
  const clock = CLOCK.exec(text);
  if (clock && Number(clock[1]) < 24 && Number(clock[2]) < 60) {
    return `${clock[1].padStart(2, "0")}:${clock[2]}`;
  }
  return text;
}

// The SheetJS number-format library is typed `any`.
const isDateFormat = (format: unknown): boolean =>
  typeof format === "string" && XLSX.SSF.is_date(format) === true;

const PADDED_DIGITS = /^\+?[\d\s-]+$/;
const significantDigits = (text: string) => text.replace(/\D/g, "").replace(/^0+/, "");

/**
 * Rewrites the .xlsx number cells whose stored number alone misleads:
 * - a cell with a date or time format and a time part (a fraction, or a
 *   date-time) becomes its time of day, "HH:MM".
 * - a date alone (Excel turns a typed "3/4" into one) becomes the text Excel
 *   shows, such as "4-Mar": recognisable, and a time check quotes it when it
 *   refuses it. Without this, sheet_to_json would build a local-time Date.
 * - a plain decimal such as 6.45 stays a number, so a time check refuses it
 *   instead of reading a wrong time.
 * - an integer shown as the same digits, padded or grouped, becomes the shown
 *   text: Excel stores a typed 0712345678 as 712345678 and a "0000000000"
 *   format shows the leading zero. Excel's General format shows a 12-digit
 *   phone as "2.547E+11"; that is not digits, so such a cell stays a number.
 */
function readableCells(sheet: XLSX.WorkSheet): void {
  for (const address of Object.keys(sheet)) {
    if (address.startsWith("!")) continue;
    const cell = sheet[address] as XLSX.CellObject;
    if (cell.t !== "n" || typeof cell.v !== "number" || !Number.isFinite(cell.v)) continue;
    const value = cell.v;
    if (isDateFormat(cell.z)) {
      const timePart = value >= 0 && (value < 1 || !Number.isInteger(value));
      const text = timePart ? timeOfDay(value) : (cell.w ?? String(value)).trim();
      sheet[address] = { t: "s", v: text };
      continue;
    }
    const shown = typeof cell.w === "string" ? cell.w.trim() : "";
    if (
      Number.isInteger(value) &&
      PADDED_DIGITS.test(shown) &&
      significantDigits(shown) === significantDigits(String(Math.abs(value)))
    ) {
      sheet[address] = { t: "s", v: shown };
    }
  }
}

type SpreadsheetKind = "xlsx" | "csv";

function kindOf(name: string): SpreadsheetKind | null {
  const dot = name.lastIndexOf(".");
  const ext = dot === -1 ? "" : name.slice(dot + 1).toLowerCase();
  return ext === "xlsx" || ext === "csv" ? ext : null;
}

/**
 * Refuses a file by name and size alone, before any byte is read. `.xls`
 * (and anything else that is not `.xlsx` or `.csv`) is refused with the
 * instruction to re-save it.
 */
export function checkSpreadsheetFile(file: Pick<File, "name" | "size">): SpreadsheetKind {
  const kind = kindOf(file.name);
  if (!kind) throw new Error(UNSUPPORTED_FILE_MESSAGE);
  if (file.size > MAX_SPREADSHEET_BYTES) throw new Error(FILE_TOO_LARGE_MESSAGE);
  return kind;
}

/**
 * A CSV's bytes as UTF-8 text with any BOM dropped, or null when they are not
 * valid UTF-8. Given the bytes, SheetJS reads a CSV without a BOM as Latin-1,
 * which garbles every name with a diacritic ("Wanjirũ") in the UTF-8 that
 * Google Sheets, Numbers and LibreOffice write. A file that is not valid
 * UTF-8 is most likely Excel's plain "CSV" in the Windows code page: the
 * caller reads its bytes as before, which keeps a name such as "Renée".
 */
function utf8Text(data: Uint8Array): string | null {
  try {
    // `fatal` refuses invalid UTF-8; the decoder drops a leading BOM itself.
    return new TextDecoder("utf-8", { fatal: true }).decode(data);
  } catch {
    return null;
  }
}

/**
 * Parses the first sheet into header-keyed rows (blank rows skipped, empty
 * cells as ""), or throws the refusal to show. Each dialog then applies its
 * own normalisation to the rows.
 */
export async function readSpreadsheetRows(file: File): Promise<SheetRow[]> {
  const kind = checkSpreadsheetFile(file);
  // A view, not a copy: SheetJS detects the format with `instanceof`, which
  // an ArrayBuffer from another realm (a test runner's File) would fail.
  const data = new Uint8Array(await file.arrayBuffer());
  const text = kind === "csv" ? utf8Text(data) : null;
  // A CSV is read as the literal text of each cell (`raw`). Without it the
  // parser guesses types: "06:45" becomes a fraction of a day (which the
  // planner's HH:MM check and the pickup time cannot use) and a phone number
  // loses its leading "+" or "0". The dialogs convert coordinates themselves.
  // An .xlsx is read with its number formats (`cellNF`) for readableCells.
  const workbook =
    text !== null
      ? XLSX.read(text, { type: "string", raw: true, sheets: 0 })
      : XLSX.read(data, {
          type: "array", raw: kind === "csv", cellNF: kind === "xlsx", sheets: 0,
        });
  const sheetName = workbook.SheetNames[0];
  const sheet = sheetName === undefined ? undefined : workbook.Sheets[sheetName];
  if (!sheet) throw new Error("The file has no sheet to read.");
  if (kind === "xlsx") readableCells(sheet);
  const rows = XLSX.utils.sheet_to_json<SheetRow>(sheet, { defval: "" });
  if (rows.length > MAX_SPREADSHEET_ROWS) throw new Error(tooManyRowsMessage(rows.length));
  return rows;
}
