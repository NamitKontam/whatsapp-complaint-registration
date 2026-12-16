import assert from "node:assert/strict";
import test from "node:test";
import {
  formatWhatsAppPhoneNumber,
  isWhatsAppPhoneNumber,
} from "./phoneDisplay.js";

test("Indian E.164 numbers are displayed in readable groups", () => {
  assert.equal(isWhatsAppPhoneNumber("+919834264017"), true);
  assert.equal(
    formatWhatsAppPhoneNumber("+919834264017"),
    "+91 98342 64017"
  );
  assert.equal(isWhatsAppPhoneNumber("+91 98342-64017"), true);
  assert.equal(
    formatWhatsAppPhoneNumber("+91 98342-64017"),
    "+91 98342 64017"
  );
});

test("other international phone numbers keep their original country code", () => {
  assert.equal(formatWhatsAppPhoneNumber("+14155552671"), "+14155552671");
  assert.equal(
    formatWhatsAppPhoneNumber("+1 (415) 555-2671"),
    "+1 (415) 555-2671"
  );
  assert.equal(isWhatsAppPhoneNumber("+14155552671"), true);
});

test("numbers without an explicit country code are not assigned +91", () => {
  assert.equal(formatWhatsAppPhoneNumber("9834264017"), "9834264017");
  assert.equal(isWhatsAppPhoneNumber("9834264017"), false);
});

test("missing and unexpected values are handled safely", () => {
  for (const value of [null, undefined, "", "   ", 9834264017, {}, []]) {
    assert.equal(formatWhatsAppPhoneNumber(value), "—");
  }
  assert.equal(formatWhatsAppPhoneNumber("not a phone number"), "not a phone number");
  assert.equal(isWhatsAppPhoneNumber("not a phone number"), false);
});
