import { describe, expect, it } from "vitest";
import {
  bulkStudentRowError,
  emailError,
  isValidEmail,
  normalizeKenyanPhone,
  parentContactErrors,
  phoneError,
} from "@/lib/validation";

describe("normalizeKenyanPhone", () => {
  it("normalises valid mobiles to E.164", () => {
    expect(normalizeKenyanPhone("0712345678")).toBe("+254712345678");
    expect(normalizeKenyanPhone("0112345678")).toBe("+254112345678");
    expect(normalizeKenyanPhone("+254712345678")).toBe("+254712345678");
    expect(normalizeKenyanPhone("254 712 345 678")).toBe("+254712345678");
    expect(normalizeKenyanPhone("0712-345-678")).toBe("+254712345678");
  });

  it("rejects non-mobiles", () => {
    for (const bad of ["", "123", "0812345678", "+1234567890", "abc", "0204440000"]) {
      expect(normalizeKenyanPhone(bad)).toBeNull();
    }
  });

  it("accepts landlines only when allowed", () => {
    expect(normalizeKenyanPhone("0204440000", { allowLandline: true })).toBe("+254204440000");
  });
});

describe("phoneError", () => {
  it("is null for empty optional and valid input", () => {
    expect(phoneError("")).toBeNull();
    expect(phoneError("0712345678")).toBeNull();
  });
  it("flags required-but-empty and invalid", () => {
    expect(phoneError("", { required: true })).toBeTruthy();
    expect(phoneError("nope")).toBeTruthy();
  });
});

describe("email", () => {
  it("validates format", () => {
    expect(isValidEmail("a@b.com")).toBe(true);
    expect(isValidEmail("nope")).toBe(false);
    expect(emailError("a@b.com")).toBeNull();
    expect(emailError("nope")).toBeTruthy();
    expect(emailError("", true)).toBeTruthy();
    expect(emailError("")).toBeNull();
  });
});

// Mirrors the backend two-parent contact invariant (R9–R10): parent 1 name,
// ≥1 phone across (parent_phone, parent_phone2), ≥1 email across
// (parent_email, parent2_email).
describe("parentContactErrors", () => {
  it("passes when parent 1 carries all contacts", () => {
    expect(
      parentContactErrors({
        parent_name: "Jane",
        parent_phone: "0712345678",
        parent_email: "jane@example.com",
      }),
    ).toEqual({ parentName: null, phone: null, email: null });
  });

  it("accepts cross-slot satisfaction (parent 1 phone + parent 2 email)", () => {
    const errs = parentContactErrors({
      parent_name: "Jane",
      parent_phone: "0712345678",
      parent2_email: "peter@example.com",
    });
    expect(errs.phone).toBeNull();
    expect(errs.email).toBeNull();
  });

  it("flags a missing parent 1 name even when parent 2 is filled", () => {
    const errs = parentContactErrors({
      parent_name: "  ",
      parent_phone2: "0712345678",
      parent2_email: "peter@example.com",
    });
    expect(errs.parentName).toBe("Parent 1 name is required");
  });

  it("flags missing phone/email only when both slots are empty", () => {
    const errs = parentContactErrors({ parent_name: "Jane" });
    expect(errs.phone).toBe("At least one parent phone number is required");
    expect(errs.email).toBe("At least one parent email is required");
    const phone2Only = parentContactErrors({ parent_name: "Jane", parent_phone2: "0712345678" });
    expect(phone2Only.phone).toBeNull();
  });
});

describe("bulkStudentRowError", () => {
  const valid = {
    name: "Asha",
    grade: "Grade 3",
    parent_name: "Jane",
    parent_phone: "0712345678",
    parent_email: "jane@example.com",
  };

  it("accepts a valid row and cross-slot contacts", () => {
    expect(bulkStudentRowError(valid, 0)).toBeNull();
    expect(
      bulkStudentRowError(
        { ...valid, parent_phone: null, parent_phone2: "0712345678" },
        0,
      ),
    ).toBeNull();
    expect(
      bulkStudentRowError(
        { ...valid, parent_email: null, parent2_email: "peter@example.com" },
        0,
      ),
    ).toBeNull();
  });

  it("names exactly the blank required fields, labelled by name or row number", () => {
    expect(bulkStudentRowError({ ...valid, grade: null }, 0)).toBe("Asha: grade is missing");
    expect(bulkStudentRowError({ ...valid, parent_name: "  " }, 0)).toBe(
      "Asha: parent name is missing",
    );
    expect(bulkStudentRowError({ ...valid, grade: "", parent_name: null }, 0)).toBe(
      "Asha: grade and parent name are missing",
    );
    expect(bulkStudentRowError({ ...valid, name: "" }, 2)).toBe("row 3: name is missing");
    expect(
      bulkStudentRowError({ ...valid, name: null, grade: null, parent_name: null }, 4),
    ).toBe("row 5: name, grade and parent name are missing");
  });

  it("keeps the backend's contact-presence messages", () => {
    expect(
      bulkStudentRowError({ ...valid, parent_phone: null, parent_phone2: "" }, 0),
    ).toBe("Asha: at least one parent phone is required");
    expect(
      bulkStudentRowError({ ...valid, parent_email: null, parent2_email: null }, 0),
    ).toBe("Asha: at least one parent email is required");
  });

  it("quotes a refused phone and says it must be a Kenyan mobile", () => {
    const kenyan = "is not a Kenyan mobile number (use 0712 345 678 or +254712345678)";
    // A UK mobile looks like a Kenyan one but has a digit too many.
    expect(bulkStudentRowError({ ...valid, parent_phone: "07700 900123" }, 0)).toBe(
      `Asha: parent 1 phone "07700 900123" ${kenyan}`,
    );
    expect(bulkStudentRowError({ ...valid, parent_phone2: " nope " }, 0)).toBe(
      `Asha: parent 2 phone "nope" ${kenyan}`,
    );
    expect(
      bulkStudentRowError({ ...valid, parent_phone: "+44 7700 900123 (mobile, evenings only)" }, 0),
    ).toBe(`Asha: parent 1 phone "+44 7700 900123 (mobile, even…" ${kenyan}`);
  });

  it("accepts the Kenyan forms a spreadsheet produces", () => {
    for (const phone of ["0712 345 678", "712345678", "+254712345678", "254712345678", "0112-345-678"]) {
      expect(bulkStudentRowError({ ...valid, parent_phone: phone }, 0)).toBeNull();
    }
  });

  it("quotes a refused email", () => {
    expect(bulkStudentRowError({ ...valid, parent2_email: "not-an-email" }, 0)).toBe(
      'Asha: parent 2 email "not-an-email" is not a valid email address',
    );
    expect(bulkStudentRowError({ ...valid, parent_email: "jane@example" }, 0)).toBe(
      'Asha: parent 1 email "jane@example" is not a valid email address',
    );
  });
});
