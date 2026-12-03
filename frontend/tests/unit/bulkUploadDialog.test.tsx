// Go-live U1: the bulk upload checks a file in chunks (10 rows since
// release 2.1, under the server's validate cap of 50: production geocoding
// takes about 0.7 s an address and a check stops at 12 s), merges the
// chunks' triage with each chunk's start offset
// added back (the server numbers every chunk from 0), then commits once. The
// commit no longer geocodes, so it must carry the check's coordinates for
// every located row; an unlocated row goes without a pin.
// The matchers are installed by the vitest setup file; this import brings
// their types into the typecheck (tsc includes tests/).
import "@testing-library/jest-dom/vitest";
import { File as NodeFile } from "node:buffer";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as XLSX from "xlsx";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  post: vi.fn(),
  toast: vi.fn(),
}));

vi.mock("@/components/ui/use-toast", () => ({ useToast: () => ({ toast: mocks.toast }) }));
vi.mock("@/lib/queries", () => ({
  useSchoolKey: () => (key: string) => ["school", "s-1", key],
}));
vi.mock("@/lib/apiClient", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/apiClient")>();
  return { ...actual, api: { ...actual.api, post: mocks.post } };
});
// The map picker needs Google Maps; these tests never open it.
vi.mock("@/features/admin/components/PlacePicker", () => ({ PlacePicker: () => null }));

import { BulkUploadDialog } from "@/features/admin/components/BulkUploadDialog";
import { UNSUPPORTED_FILE_MESSAGE, tooManyRowsMessage } from "@/lib/spreadsheet";

// 0-based positions in the file (row 51, row 101 and row 120 to a reader).
const AMBIGUOUS = 50;
const DUPLICATE = 100;
const FAILED = 119;
const PROPOSED = { lat: -1.31, lng: 36.79 };

const HEADER = "name,grade,parent_name,parent_phone,parent_email,home_address,home_lat,home_lng";

/** Even rows carry their own coordinates; the rest are address-only. */
function fileCoords(i: number): { lat: number; lng: number } | null {
  if (i % 2 !== 0 || i === AMBIGUOUS || i === FAILED) return null;
  return { lat: -1.2 - i / 1000, lng: 36.7 + i / 1000 };
}

/** Where the (stubbed) check locates an address-only row. */
function geocoded(i: number): { lat: number; lng: number } {
  return { lat: -1.4 - i / 1000, lng: 36.9 + i / 1000 };
}

function csvOf(count: number): string {
  const lines = [HEADER];
  for (let i = 0; i < count; i += 1) {
    const coords = fileCoords(i);
    lines.push(
      [
        `Test Pupil ${i + 1}`, "Grade 3", `Test Parent ${i + 1}`, "+254700111222",
        `parent${i + 1}@saferide.test`, `"${i + 1} Sample Lane, Testville"`,
        coords?.lat ?? "", coords?.lng ?? "",
      ].join(","),
    );
  }
  return lines.join("\n");
}

function fileOf(name: string, content: string | ArrayBuffer): File {
  // jsdom's File has no arrayBuffer(); every browser's does, and so does Node's.
  const part = typeof content === "string" ? content : new Uint8Array(content);
  return new NodeFile([part], name) as unknown as File;
}

type Row = { name: string; home_lat: number | null; home_lng: number | null };

/** The validate endpoint as the server answers it: indexes from 0 per request. */
function triageOf(students: Row[]) {
  return students.map((row, index) => {
    const i = Number(row.name.split(" ").pop()) - 1;
    const base = {
      index, name: row.name, address: `${i + 1} Sample Lane, Testville`,
      provider: null as string | null, label: null as string | null,
      route_name: null, route_note: null,
      duplicate_of: i === DUPLICATE ? { id: "existing-101", name: row.name } : null,
    };
    if (row.home_lat != null && row.home_lng != null) {
      return { ...base, lat: row.home_lat, lng: row.home_lng, status: "resolved" };
    }
    if (i === AMBIGUOUS) {
      return { ...base, ...PROPOSED, provider: "nominatim", label: "Testville", status: "ambiguous" };
    }
    if (i === FAILED) return { ...base, lat: null, lng: null, status: "failed" };
    return { ...base, ...geocoded(i), provider: "google", status: "resolved" };
  });
}

function renderDialog() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <BulkUploadDialog open onOpenChange={() => {}} />
    </QueryClientProvider>,
  );
}

function chooseFile(file: File) {
  const input = document.querySelector('input[type="file"]');
  if (!input) throw new Error("no file input");
  fireEvent.change(input, { target: { files: [file] } });
}

const calls = (path: string) => mocks.post.mock.calls.filter(([p]) => p === path);

beforeEach(() => {
  mocks.post.mockImplementation(async (path: string, body: { students: Row[] }) => {
    if (path === "/api/students/bulk/validate") return { rows: triageOf(body.students) };
    if (path === "/api/students/bulk") {
      return {
        inserted: 119, updated: 0, skipped: 1, unpinned: 1, parentAssignments: 0,
        notes: [], errors: [],
      };
    }
    throw new Error(`unexpected ${path}`);
  });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("BulkUploadDialog", () => {
  it("offers only .xlsx and .csv", () => {
    renderDialog();
    expect(document.querySelector('input[type="file"]')).toHaveAttribute("accept", ".xlsx,.csv");
  });

  it("checks 120 rows in twelve chunks of 10, then commits once with every pin", async () => {
    renderDialog();
    chooseFile(fileOf("pupils.csv", csvOf(120)));

    // Triage covers all 120 rows: 118 located (the duplicate among them),
    // the proposal waiting on row 51, the address nothing could find on 120.
    expect(await screen.findByTestId("bulk-triage-summary")).toHaveTextContent(
      "118 located · 1 to confirm · 1 not located · 1 already enrolled",
    );
    const validates = calls("/api/students/bulk/validate");
    // Ten unpinned addresses fit the check's 12 s deadline at production's
    // ~0.7 s a lookup; fifty did not (17 of 50 located on 2026-12-02).
    expect(validates.map(([, body]) => body.students.length)).toEqual(Array(12).fill(10));
    expect(validates[5][1].students[0].name).toBe("Test Pupil 51");
    expect(validates[10][1].students[0].name).toBe("Test Pupil 101");
    expect(calls("/api/students/bulk")).toHaveLength(0);

    // The controls carry the file's row index, offset included.
    fireEvent.click(screen.getByTestId(`bulk-confirm-${AMBIGUOUS}`));
    fireEvent.click(screen.getByTestId(`bulk-skip-${DUPLICATE}`));
    expect(screen.getByTestId("bulk-triage-summary")).toHaveTextContent(
      "119 located · 0 to confirm · 1 not located · 1 already enrolled",
    );
    fireEvent.click(screen.getByTestId("bulk-commit"));
    await screen.findByTestId("bulk-result");

    const commits = calls("/api/students/bulk");
    expect(commits).toHaveLength(1);
    // The marker tells the server this dialog sends the check's pins (a tab
    // opened before go-live U1 sends none, and the server refuses it).
    expect(commits[0][1].located_by_check).toBe(true);
    const sent = commits[0][1].students as Array<Row & { duplicate_action?: string }>;
    expect(sent).toHaveLength(120);
    expect(sent.map((s) => s.name)).toEqual(
      Array.from({ length: 120 }, (_, i) => `Test Pupil ${i + 1}`),
    );

    // Row 51's confirmed proposal and row 101's skip reach those rows only.
    expect(sent[AMBIGUOUS]).toMatchObject({ home_lat: PROPOSED.lat, home_lng: PROPOSED.lng });
    expect(sent[DUPLICATE].duplicate_action).toBe("skip");
    expect(sent.filter((s) => s.duplicate_action)).toHaveLength(1);

    // Every located row carries the check's coordinates: its own when the
    // file had them, the geocoded ones otherwise. Row 120 goes unpinned.
    sent.forEach((s, i) => {
      if (i === FAILED) {
        expect(s).toMatchObject({ home_lat: null, home_lng: null });
      } else if (i !== AMBIGUOUS) {
        const expected = fileCoords(i) ?? geocoded(i);
        expect([i, s.home_lat, s.home_lng]).toEqual([i, expected.lat, expected.lng]);
      }
    });

    // The result says how many students came in without a pin.
    expect(screen.getByTestId("bulk-result")).toHaveTextContent(
      "1 student imported without a pin",
    );
  });

  it("shows the check's note on a row it ran out of time to locate", async () => {
    const note = "Not checked in time — place the pin by hand or import without a pin";
    mocks.post.mockImplementation(async (path: string, body: { students: Row[] }) => {
      if (path !== "/api/students/bulk/validate") throw new Error(`unexpected ${path}`);
      return {
        rows: triageOf(body.students).map((t) =>
          t.index === 1
            ? { ...t, lat: null, lng: null, provider: null, status: "failed", location_note: note }
            : t,
        ),
      };
    });
    renderDialog();
    chooseFile(fileOf("pupils.csv", csvOf(2)));

    expect(await screen.findByTestId("bulk-triage-summary")).toHaveTextContent(
      "1 located · 0 to confirm · 1 not located",
    );
    expect(screen.getByText(note)).toBeInTheDocument();
    expect(screen.queryByText(/couldn't be located/)).not.toBeInTheDocument();
  });

  it("sends Excel's typed cells with the types the server's BulkRow expects", async () => {
    // As Excel saves a school's sheet: numbers where text was typed (a grade,
    // phones, a house number), time cells, and odd coordinate cells.
    const sheet = XLSX.utils.aoa_to_sheet([
      ["Name", "Grade", "Parent Name", "Parent Phone", "Parent Email",
        "Home Address", "Home Lat", "Home Lng", "Pickup Time"],
      ["Test Pupil 1", 3, "Test Parent 1", 254700111222, "parent1@saferide.test",
        "1 Sample Lane", -1.282, 36.778, 0.28125],
      ["Test Pupil 2", 4, 2024, 712345678, "parent2@saferide.test",
        15, " ", "abc", 45000.75],
      // A stream typed as 7.1, a General 12-digit phone (shown "2.547E+11"),
      // and "3/4" typed into the time column, which Excel makes a date.
      ["Test Pupil 3", 7.1, "Test Parent 3", 254711000333, "parent3@saferide.test",
        "3 Sample Lane", -1.29, 36.8, 46085],
    ]);
    sheet.I2.z = "hh:mm"; // "06:45" typed into a cell
    sheet.D3.z = "0000000000"; // shows 0712345678
    sheet.I3.z = "yyyy-mm-dd hh:mm"; // a date-time
    sheet.I4.z = "d-mmm";
    const workbook = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(workbook, sheet, "Pupils");
    const data = XLSX.write(workbook, { type: "array", bookType: "xlsx" }) as ArrayBuffer;

    renderDialog();
    chooseFile(fileOf("pupils.xlsx", data));
    await screen.findByTestId("bulk-triage-summary");

    const [[, body]] = calls("/api/students/bulk/validate");
    expect(body.students[0]).toMatchObject({
      grade: "3", parent_phone: "254700111222", pickup_time: "06:45",
      home_lat: -1.282, home_lng: 36.778,
    });
    expect(body.students[1]).toMatchObject({
      grade: "4", parent_name: "2024", parent_phone: "0712345678",
      home_address: "15", home_lat: null, home_lng: null, pickup_time: "18:00",
    });
    expect(body.students[2]).toMatchObject({
      grade: "7.1", parent_phone: "254711000333", pickup_time: "4-Mar",
    });
    // No cell can put a number where BulkRow expects text (a 422 for the
    // whole chunk) or text where it expects a coordinate.
    const text = [
      "grade", "parent_name", "parent_phone", "parent_email", "parent2_name",
      "parent_phone2", "parent2_email", "home_address", "pickup_time", "route_name",
    ];
    for (const student of body.students) {
      expect(typeof student.name).toBe("string");
      for (const key of text) expect([null, "string"]).toContain(
        student[key] === null ? null : typeof student[key],
      );
      for (const key of ["home_lat", "home_lng"]) expect([null, "number"]).toContain(
        student[key] === null ? null : typeof student[key],
      );
    }
  });

  it("leaves out rows it can't send, saying which cell to fix and how", async () => {
    // The onboarding rehearsal's file (2026-12-03): a UK mobile and a blank grade.
    const csv = [
      HEADER,
      'Test Pupil 1,Grade 3,Test Parent 1,0712 345 678,parent1@saferide.test,"1 Sample Lane, Testville",-1.2,36.7',
      'Test Pupil 2,Grade 3,Test Parent 2,07700 900123,parent2@saferide.test,"2 Sample Lane, Testville",,',
      'Test Pupil 3,,Test Parent 3,0712 345 678,parent3@saferide.test,"3 Sample Lane, Testville",,',
    ].join("\n");
    renderDialog();
    chooseFile(fileOf("pupils.csv", csv));

    expect(await screen.findByTestId("bulk-triage-summary")).toHaveTextContent(
      "1 located · 0 to confirm · 0 not located",
    );
    expect(screen.getByText("2 row error(s):")).toBeInTheDocument();
    expect(screen.getByTestId("bulk-row-errors-hint")).toHaveTextContent(
      "These rows are left out. Fix them in the file and choose it again.",
    );
    expect(
      screen.getByText(
        'Test Pupil 2: parent 1 phone "07700 900123" is not a Kenyan mobile number (use 0712 345 678 or +254712345678)',
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Test Pupil 3: grade is missing")).toBeInTheDocument();
    const validates = calls("/api/students/bulk/validate");
    expect(validates).toHaveLength(1);
    expect(validates[0][1].students.map((s: Row) => s.name)).toEqual(["Test Pupil 1"]);
  });

  it("refuses a 501-row file before any request, naming the cap", async () => {
    renderDialog();
    chooseFile(fileOf("pupils.csv", csvOf(501)));
    await waitFor(() =>
      expect(mocks.toast).toHaveBeenCalledWith(
        expect.objectContaining({ title: "Upload failed", description: tooManyRowsMessage(501) }),
      ),
    );
    expect(mocks.post).not.toHaveBeenCalled();
  });

  it("refuses an .xls file before any request", async () => {
    renderDialog();
    chooseFile(fileOf("pupils.xls", "not read"));
    await waitFor(() =>
      expect(mocks.toast).toHaveBeenCalledWith(
        expect.objectContaining({ description: UNSUPPORTED_FILE_MESSAGE }),
      ),
    );
    expect(mocks.post).not.toHaveBeenCalled();
  });
});
