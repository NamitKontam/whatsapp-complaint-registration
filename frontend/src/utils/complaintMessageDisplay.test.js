import assert from "node:assert/strict";
import test from "node:test";

import { getComplaintMessageFallback } from "./complaintMessageDisplay.js";

test("renders interactive Yes and No selections using their stored titles", () => {
  assert.equal(
    getComplaintMessageFallback({
      message_type: "OTHER",
      interactive_reply_type: "BUTTON",
      interactive_reply_id: "complaint_add_more",
      interactive_reply_title: "Yes",
    }),
    "Button selection: Yes"
  );
  assert.equal(
    getComplaintMessageFallback({
      message_type: "OTHER",
      interactive_reply_type: "BUTTON",
      interactive_reply_id: "complaint_submit",
      interactive_reply_title: "No",
    }),
    "Button selection: No"
  );
});

test("renders unsupported message metadata instead of only a timestamp", () => {
  assert.equal(
    getComplaintMessageFallback({
      message_type: "OTHER",
      raw_type: "sticker",
    }),
    "Unsupported message type: sticker"
  );
});

test("provides an explicit fallback when a record has no displayable content", () => {
  assert.equal(
    getComplaintMessageFallback({
      message_type: "TEXT",
      text_content: null,
    }),
    "Text message content unavailable"
  );
  assert.equal(
    getComplaintMessageFallback({
      message_type: "OTHER",
      text_content: null,
    }),
    "Message content unavailable (OTHER)"
  );
});

test("does not replace visible ordinary text", () => {
  assert.equal(
    getComplaintMessageFallback({
      message_type: "TEXT",
      text_content: "Water leak",
    }),
    null
  );
});
